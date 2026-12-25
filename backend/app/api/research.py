import asyncio
from datetime import datetime, timezone
import json
import logging
from typing import Any, AsyncIterator, Literal, Optional

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, Field

from app.api.chat import SSE_RESPONSE_HEADERS, _safe_is_disconnected, _sse
from app.services.auth import active_remote_streams
from app.services.chat.agent_loop import AgentLoopOutcome
from app.services.chat.conversation import (
    add_message,
    create_conversation,
    get_conversation,
    get_message,
    get_messages,
    update_message,
)
from app.services.chat.stream_buffer import active_stream_registry
from app.services.export import sanitize_export_filename
from app.services.chat.stop_generation_service import stop_generation
from app.services.generation.generation_manager import (
    finish_generation,
    register_generation_task,
    start_generation,
)
from app.services.knowledge.exceptions import DuplicateDocumentError, KnowledgeError
from app.services.notebooks import get_notebook
from app.services.redaction import redact_text
from app.services.research import (
    estimate_research_budget,
    execute_research_plan_stream,
    generate_research_plan,
    render_research_report_markdown,
    render_research_report_print_html,
    render_research_report_txt,
    save_research_report_to_notebook,
)

logger = logging.getLogger("opensolen.api.research")
router = APIRouter(prefix="/api/research", tags=["research"])


class SaveResearchToNotebookRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)
    content: str = Field(..., min_length=1, max_length=500_000)
    notebook_id: Optional[int] = None
    new_notebook_name: Optional[str] = Field(default=None, max_length=120)


class ResearchPlanRequest(BaseModel):
    topic: str = Field(..., min_length=1, max_length=50_000)
    conversation_id: Optional[str] = Field(default=None, max_length=128)
    notebook_id: Optional[int] = None
    assistant: str = Field(default="research", max_length=40)
    model: Optional[str] = Field(default=None, max_length=120)
    escalate: bool = False
    depth_tier: Optional[Literal["focused", "comprehensive", "exhaustive"]] = None


class ResearchStepInput(BaseModel):
    id: str = Field(default="step-1", max_length=64)
    title: str = Field(..., min_length=1, max_length=200)
    queries: list[str] = Field(default_factory=list, max_length=10)


class ExecuteResearchRequest(BaseModel):
    conversation_id: str = Field(..., min_length=1, max_length=128)
    plan_id: str = Field(..., min_length=1, max_length=128)
    message_id: Optional[int] = None
    steps: Optional[list[ResearchStepInput]] = Field(default=None, max_length=12)
    additional_instructions: Optional[str] = Field(default=None, max_length=4000)
    depth_tier: Optional[Literal["focused", "comprehensive", "exhaustive"]] = None
    model: Optional[str] = Field(default=None, max_length=120)
    escalate: bool = False


class ExportResearchReportRequest(BaseModel):
    title: Optional[str] = Field(default="Deep Research Report", max_length=500)
    markdown: Optional[str] = Field(default="", max_length=2_000_000)
    used_sources: Optional[Any] = Field(default_factory=list)
    browsed_sources: Optional[Any] = Field(default_factory=list)
    completed_at: Optional[str] = None
    budget: Optional[Any] = None
    format: Literal["md", "txt", "html"] = "md"
    pdf_mode: bool = True


def _build_report_export_response(
    report: dict[str, Any],
    fmt: Literal["md", "txt", "html"],
    *,
    pdf_mode: bool = True,
) -> Response:
    safe_report = report if isinstance(report, dict) else {}
    title = str(safe_report.get("title") or "Deep Research Report").strip() or "Deep Research Report"
    if fmt == "html":
        html_doc = render_research_report_print_html(safe_report, pdf_mode=pdf_mode)
        html_filename = sanitize_export_filename(title, "html", fallback="opensolen-research-report")
        pdf_filename = sanitize_export_filename(title, "pdf", fallback="opensolen-research-report")
        return Response(
            content=html_doc.encode("utf-8"),
            media_type="text/html; charset=utf-8",
            headers={
                "Content-Disposition": f'attachment; filename="{html_filename}"',
                "X-OpenSolen-Export-Bridge": "print-html-m5-webview2",
                "X-OpenSolen-Export-Filename": pdf_filename,
            },
        )
    if fmt == "txt":
        txt_doc = render_research_report_txt(safe_report)
        txt_filename = sanitize_export_filename(title, "txt", fallback="opensolen-research-report")
        return Response(
            content=txt_doc.encode("utf-8"),
            media_type="text/plain; charset=utf-8",
            headers={
                "Content-Disposition": f'attachment; filename="{txt_filename}"',
                "X-OpenSolen-Export-Filename": txt_filename,
            },
        )
    md_doc = render_research_report_markdown(safe_report)
    md_filename = sanitize_export_filename(title, "md", fallback="opensolen-research-report")
    return Response(
        content=md_doc.encode("utf-8"),
        media_type="text/markdown; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{md_filename}"',
            "X-OpenSolen-Export-Filename": md_filename,
        },
    )


def _find_plan_message(
    conversation_id: str,
    plan_id: str,
    message_id: Optional[int] = None,
) -> tuple[Optional[dict[str, Any]], Optional[dict[str, Any]]]:
    if message_id is not None:
        msg = get_message(int(message_id))
        if msg and msg.get("conversation_id") == conversation_id:
            meta = msg.get("metadata") if isinstance(msg.get("metadata"), dict) else {}
            plan = meta.get("research_plan") if isinstance(meta.get("research_plan"), dict) else None
            if plan:
                return msg, plan

    msgs = get_messages(conversation_id)
    for msg in reversed(msgs):
        meta = msg.get("metadata") if isinstance(msg.get("metadata"), dict) else {}
        plan = meta.get("research_plan") if isinstance(meta.get("research_plan"), dict) else None
        if plan and str(plan.get("plan_id") or "") == plan_id:
            return msg, plan
    return None, None


@router.get("/budget")
async def get_research_budget_endpoint(
    depth_tier: Optional[Literal["focused", "comprehensive", "exhaustive"]] = None,
):
    """Inspect current live resource & token budget tier for Deep Research."""
    return await asyncio.to_thread(estimate_research_budget, None, depth_override=depth_tier)


@router.post("/plan", status_code=201)
async def create_research_plan_endpoint(body: ResearchPlanRequest):
    """
    Phase 1 of Deep Research: generate and persist an editable research plan
    card (`status: awaiting_approval`) so page reloads preserve the pending plan.
    """
    conv = get_conversation(body.conversation_id) if body.conversation_id else None
    if conv is None:
        conv = create_conversation(
            assistant=body.assistant or "research",
            title=body.topic.strip()[:60] or "Deep Research",
            conversation_id=body.conversation_id,
            notebook_id=body.notebook_id,
        )
    conv_id = conv["id"]

    user_msg_id = add_message(
        conv_id,
        body.assistant or "research",
        "user",
        body.topic.strip(),
    )

    plan = await generate_research_plan(
        body.topic.strip(),
        conversation_id=conv_id,
        model=body.model,
        escalate=body.escalate,
        depth_override=body.depth_tier,
    )

    plan_msg_id = add_message(
        conv_id,
        body.assistant or "research",
        "assistant",
        plan["overview"],
        metadata={
            "research_plan": plan,
            "status": "awaiting_approval",
        },
    )

    return {
        "conversation_id": conv_id,
        "user_message_id": user_msg_id,
        "message_id": plan_msg_id,
        "plan": plan,
    }


@router.post("/execute")
async def execute_research_plan_endpoint(body: ExecuteResearchRequest, request: Request):
    """
    Phase 2 of Deep Research: execute an approved (and optionally edited) plan
    inside `ActiveStreamRegistry` as a refresh-proof background asyncio.Task.
    """
    conv = get_conversation(body.conversation_id)
    if conv is None:
        raise HTTPException(status_code=404, detail="Conversation not found.")

    plan_msg, plan = _find_plan_message(body.conversation_id, body.plan_id, body.message_id)
    if plan is None:
        raise HTTPException(status_code=404, detail="Research plan not found in conversation.")

    edited_steps = (
        [s.model_dump() for s in body.steps]
        if body.steps is not None
        else list(plan.get("steps") or [])
    )
    updated_plan = {
        **plan,
        "steps": edited_steps,
        "status": "running",
    }
    if body.depth_tier:
        updated_plan["budget"] = estimate_research_budget(None, depth_override=body.depth_tier)

    target_msg_id = int(plan_msg["id"]) if plan_msg else None
    if target_msg_id is not None:
        update_message(
            target_msg_id,
            str(plan_msg.get("content") or updated_plan.get("overview") or "Running deep research…"),
            metadata={
                "research_plan": updated_plan,
                "status": "running",
            },
        )

    notebook = get_notebook(int(conv["notebook_id"])) if conv.get("notebook_id") is not None else None
    conv_id = body.conversation_id
    cancel_event = start_generation(conv_id)
    active_stream_registry.start_stream(conv_id)

    async def _run_background_research() -> None:
        stream_reg_id, _ = active_remote_streams.register(
            cancel_event=cancel_event,
            on_cancel=lambda cid=conv_id: stop_generation(cid),
        )
        outcome = AgentLoopOutcome()
        final_report: Optional[dict[str, Any]] = None

        def _publish(event_name: str, payload: dict[str, Any]) -> None:
            active_stream_registry.publish(conv_id, event_name, payload)

        try:
            async for event_name, event_data in execute_research_plan_stream(
                plan=updated_plan,
                steps=edited_steps,
                additional_instructions=body.additional_instructions,
                depth_tier=body.depth_tier,
                model=body.model,
                escalate=body.escalate,
                notebook=notebook,
                cancel_event=cancel_event,
                outcome=outcome,
            ):
                if event_name == "research_report":
                    final_report = event_data
                _publish(event_name, event_data)
        except asyncio.CancelledError:
            outcome.stopped = True
        except Exception as exc:
            logger.exception("Deep Research execution failed for %s: %s", conv_id, redact_text(str(exc)))
            err_msg = redact_text(str(exc)) or "Deep Research execution failed."
            outcome.error = err_msg
            _publish("error", {"error": err_msg})
        finally:
            active_remote_streams.unregister(stream_reg_id)
            finish_generation(conv_id)

            saved_msg_id = target_msg_id
            if final_report is not None and get_conversation(conv_id) is not None:
                completed_plan = {
                    **updated_plan,
                    "status": "completed",
                    "completed_at": final_report.get("completed_at") or datetime.now(timezone.utc).isoformat(),
                }
                meta_payload = {
                    "research_plan": completed_plan,
                    "research_report": final_report,
                    "web_sources": final_report.get("used_sources") or [],
                    "sources": final_report.get("used_sources") or [],
                    "report_ready": True,
                    "status": "completed",
                }
                summary_text = str(final_report.get("summary") or outcome.final_text or "Research complete.")
                if target_msg_id is not None:
                    update_message(
                        target_msg_id,
                        summary_text,
                        routed_via=outcome.routed_via,
                        metadata=meta_payload,
                    )
                else:
                    saved_msg_id = add_message(
                        conv_id,
                        conv.get("assistant") or "research",
                        "assistant",
                        summary_text,
                        routed_via=outcome.routed_via,
                        metadata=meta_payload,
                    )
            elif target_msg_id is not None and (outcome.stopped or outcome.error):
                # Restore plan to awaiting_approval so user can retry cleanly
                revert_plan = {**updated_plan, "status": "awaiting_approval"}
                update_message(
                    target_msg_id,
                    str(updated_plan.get("overview") or "Research plan ready."),
                    metadata={
                        "research_plan": revert_plan,
                        "status": "awaiting_approval",
                    },
                )

            _publish(
                "done",
                {
                    "conversation_id": conv_id,
                    "message_id": saved_msg_id,
                    "routed_via": outcome.routed_via,
                    "mode": "research",
                    "stopped": outcome.stopped,
                    "report_ready": final_report is not None,
                },
            )
            active_stream_registry.finish_stream(conv_id, cancelled=outcome.stopped)

    bg_task = asyncio.create_task(_run_background_research())
    active_stream_registry.set_task(conv_id, bg_task)
    register_generation_task(conv_id, bg_task)

    async def subscriber_stream() -> AsyncIterator[str]:
        async for seq, event_name, event_data in active_stream_registry.subscribe(
            conv_id,
            after_seq=0,
        ):
            if await _safe_is_disconnected(request):
                break
            yield f"id: {seq}\n{_sse(event_name, event_data)}"

    return StreamingResponse(
        subscriber_stream(),
        media_type="text/event-stream",
        headers=SSE_RESPONSE_HEADERS,
    )


@router.post("/export")
async def export_research_report_endpoint(body: ExportResearchReportRequest):
    """Export a Deep Research report directly as `.md`, `.txt`, or print-ready `.html` (PDF)."""
    report_dict = {
        "title": body.title,
        "markdown": body.markdown,
        "used_sources": body.used_sources,
        "browsed_sources": body.browsed_sources,
        "completed_at": body.completed_at,
        "budget": body.budget,
    }
    return await asyncio.to_thread(
        _build_report_export_response,
        report_dict,
        body.format,
        pdf_mode=body.pdf_mode,
    )


@router.get("/conversations/{conversation_id}/messages/{message_id}/report-export")
async def export_saved_research_report_endpoint(
    conversation_id: str,
    message_id: int,
    format: Literal["md", "txt", "html"] = Query(default="md"),
    pdf_mode: bool = Query(default=True),
):
    """Export a persisted Deep Research report stored on a conversation message."""
    msg = get_message(message_id)
    if msg is None or msg.get("conversation_id") != conversation_id:
        raise HTTPException(status_code=404, detail="Message not found in conversation.")
    meta = msg.get("metadata") if isinstance(msg.get("metadata"), dict) else {}
    report = meta.get("research_report") if isinstance(meta.get("research_report"), dict) else None
    if not report:
        raise HTTPException(status_code=404, detail="No research report attached to this message.")
    return await asyncio.to_thread(
        _build_report_export_response,
        report,
        format,
        pdf_mode=pdf_mode,
    )


@router.post("/save-to-notebook", status_code=201)
async def save_research_to_notebook_endpoint(body: SaveResearchToNotebookRequest):
    """
    Phase 10: Permanently save a completed Deep Research Markdown report into
    an existing Notebook or a newly created Notebook as a RAG knowledge source.
    """
    try:
        return await asyncio.to_thread(
            save_research_report_to_notebook,
            title=body.title,
            content=body.content,
            notebook_id=body.notebook_id,
            new_notebook_name=body.new_notebook_name,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except DuplicateDocumentError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except (ValueError, KnowledgeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc))
