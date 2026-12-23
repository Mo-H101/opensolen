import asyncio
from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.services.knowledge.exceptions import DuplicateDocumentError, KnowledgeError
from app.services.research import save_research_report_to_notebook

router = APIRouter(prefix="/api/research", tags=["research"])


class SaveResearchToNotebookRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)
    content: str = Field(..., min_length=1, max_length=500_000)
    notebook_id: Optional[int] = None
    new_notebook_name: Optional[str] = Field(default=None, max_length=120)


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
