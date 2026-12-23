import asyncio
from typing import Optional

from fastapi import APIRouter, File, HTTPException, Query, UploadFile
from pydantic import BaseModel, Field

from app.services.files.exceptions import (
    FileTooLargeError,
    FileValidationError,
    InvalidExtensionError,
    InvalidMimeTypeError,
    UnsafeFilenameError,
)
from app.services.files.service import save_file
from app.services.knowledge.exceptions import (
    DuplicateDocumentError,
    KnowledgeError,
    UnsupportedDocumentError,
)
from app.services.knowledge.ingestion import ingest_document
from app.services.notebooks import (
    create_notebook,
    delete_notebook,
    get_notebook,
    get_notebook_detail,
    link_source_to_notebook,
    list_notebooks,
    move_conversation_to_notebook,
    update_notebook,
)

router = APIRouter(prefix="/api/notebooks", tags=["notebooks"])


class CreateNotebookRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    description: str = Field(default="", max_length=500)
    instructions: str = Field(default="", max_length=8000)


class UpdateNotebookRequest(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=120)
    description: Optional[str] = Field(default=None, max_length=500)
    instructions: Optional[str] = Field(default=None, max_length=8000)


def _upload_notebook_document(
    notebook_id: int,
    filename: str | None,
    data: bytes,
    content_type: str | None,
):
    nb = get_notebook(notebook_id)
    if nb is None:
        raise KeyError("Notebook not found.")
    stored = save_file(filename=filename, data=data, mime_type=content_type)
    return ingest_document(
        stored,
        notebook_id=notebook_id,
        retention_policy="permanent",
    )


@router.get("")
@router.get("/")
async def list_notebooks_endpoint():
    notebooks = await asyncio.to_thread(list_notebooks)
    return {"notebooks": notebooks}


@router.post("", status_code=201)
@router.post("/", status_code=201)
async def create_notebook_endpoint(body: CreateNotebookRequest):
    try:
        notebook = await asyncio.to_thread(
            create_notebook,
            name=body.name,
            description=body.description,
            instructions=body.instructions,
        )
        return notebook
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/{notebook_id}")
async def get_notebook_endpoint(notebook_id: int):
    detail = await asyncio.to_thread(get_notebook_detail, notebook_id)
    if detail is None:
        raise HTTPException(status_code=404, detail="Notebook not found.")
    return detail


@router.patch("/{notebook_id}")
async def update_notebook_endpoint(notebook_id: int, body: UpdateNotebookRequest):
    try:
        updated = await asyncio.to_thread(
            update_notebook,
            notebook_id,
            name=body.name,
            description=body.description,
            instructions=body.instructions,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if updated is None:
        raise HTTPException(status_code=404, detail="Notebook not found.")
    return updated


@router.delete("/{notebook_id}")
async def delete_notebook_endpoint(
    notebook_id: int,
    delete_conversations: bool = Query(
        default=False,
        description="If true, delete chats in this Notebook; default false detaches them to standalone.",
    ),
):
    deleted = await asyncio.to_thread(
        delete_notebook,
        notebook_id,
        delete_conversations=delete_conversations,
    )
    if not deleted:
        raise HTTPException(status_code=404, detail="Notebook not found.")
    return {
        "deleted": True,
        "id": notebook_id,
        "conversations_deleted": delete_conversations,
    }


@router.post("/{notebook_id}/conversations/{conversation_id}")
async def assign_conversation_to_notebook_endpoint(
    notebook_id: str,
    conversation_id: str,
):
    """
    Move an existing conversation into `notebook_id`, or detach it to standalone
    when `notebook_id` is `"null"` or `"none"`.
    """
    raw = notebook_id.strip().lower()
    target_id: Optional[int]
    if raw in ("null", "none", "standalone"):
        target_id = None
    else:
        try:
            target_id = int(raw)
        except ValueError:
            raise HTTPException(
                status_code=400,
                detail="notebook_id must be an integer or 'null'.",
            )

    try:
        conv = await asyncio.to_thread(
            move_conversation_to_notebook,
            conversation_id,
            target_id,
        )
        return {"conversation": conv}
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/{notebook_id}/knowledge/upload")
async def upload_notebook_knowledge_endpoint(
    notebook_id: int,
    file: UploadFile = File(...),
):
    """Upload and index a permanent knowledge file scoped to a Notebook."""
    try:
        data = await file.read()
        return await asyncio.to_thread(
            _upload_notebook_document,
            notebook_id,
            file.filename,
            data,
            file.content_type,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except DuplicateDocumentError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except (InvalidExtensionError, InvalidMimeTypeError, UnsupportedDocumentError) as exc:
        raise HTTPException(status_code=415, detail=str(exc))
    except FileTooLargeError as exc:
        raise HTTPException(status_code=413, detail=str(exc))
    except (UnsafeFilenameError, FileValidationError, KnowledgeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/{notebook_id}/knowledge/{source_id}")
async def link_notebook_knowledge_endpoint(
    notebook_id: int,
    source_id: str,
):
    """Link an existing Library or chat knowledge source into a Notebook as permanent."""
    try:
        source = await asyncio.to_thread(link_source_to_notebook, notebook_id, source_id)
        return {"source": source}
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.get("/{notebook_id}/export")
async def export_notebook_endpoint(
    notebook_id: int,
    format: str = Query(default="md", pattern="^(md|markdown|html|pdf)$"),
):
    """Export a Notebook (instructions, attached files, and all chats) as Markdown or print-ready HTML."""
    from fastapi.responses import Response
    from app.services.chat.conversation import get_messages
    from app.services.export import (
        render_notebook_markdown,
        render_notebook_print_html,
        sanitize_export_filename,
    )

    detail = await asyncio.to_thread(get_notebook_detail, notebook_id)
    if detail is None:
        raise HTTPException(status_code=404, detail="Notebook not found.")

    conversations = detail.get("conversations") or []
    chats_with_messages = [
        (conv, await asyncio.to_thread(get_messages, conv["id"]))
        for conv in conversations
    ]

    fmt = format.lower()
    if fmt in ("html", "pdf"):
        pdf_mode = fmt == "pdf"
        html_doc = await asyncio.to_thread(
            render_notebook_print_html,
            detail,
            chats_with_messages,
            pdf_mode=pdf_mode,
        )
        filename = sanitize_export_filename(detail.get("name"), "html", fallback="opensolen-notebook")
        pdf_filename = sanitize_export_filename(detail.get("name"), "pdf", fallback="opensolen-notebook")
        return Response(
            content=html_doc.encode("utf-8"),
            media_type="text/html; charset=utf-8",
            headers={
                "Content-Disposition": f'attachment; filename="{filename}"',
                "X-OpenSolen-Export-Bridge": "print-html-m5-webview2",
                "X-OpenSolen-Export-Filename": pdf_filename,
            },
        )

    md_text = await asyncio.to_thread(render_notebook_markdown, detail, chats_with_messages)
    filename = sanitize_export_filename(detail.get("name"), "md", fallback="opensolen-notebook")
    return Response(
        content=md_text.encode("utf-8"),
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
