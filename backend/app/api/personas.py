"""
Authenticated Starter Personas & Custom System-Prompt Profiles REST API (Milestone 4.1).

Routes:
- GET    /api/personas
- GET    /api/personas/{persona_id}
- POST   /api/personas
- PUT    /api/personas/{persona_id}
- DELETE /api/personas/{persona_id}
- POST   /api/personas/{persona_id}/reset
"""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.services.personas import persona_store

router = APIRouter(prefix="/api/personas", tags=["personas"])


class CreatePersonaRequest(BaseModel):
    name: str
    system_prompt: str
    description: str = ""
    model: str = "auto"
    temperature: float = 0.4
    icon: str = "user"
    tags: list[str] = []
    id: Optional[str] = None


class UpdatePersonaRequest(BaseModel):
    name: Optional[str] = None
    system_prompt: Optional[str] = None
    description: Optional[str] = None
    model: Optional[str] = None
    temperature: Optional[float] = None
    icon: Optional[str] = None
    tags: Optional[list[str]] = None


@router.get("")
@router.get("/")
async def list_personas():
    """List all 7 built-in editable starter personas plus any custom user personas."""
    return {"personas": persona_store.list_personas()}


@router.get("/{persona_id}")
async def get_persona(persona_id: str):
    persona = persona_store.get_persona(persona_id)
    if persona is None:
        raise HTTPException(status_code=404, detail="Persona not found.")
    return persona


@router.post("", status_code=201)
@router.post("/", status_code=201)
async def create_persona(body: CreatePersonaRequest):
    try:
        return persona_store.create_persona(
            name=body.name,
            system_prompt=body.system_prompt,
            description=body.description,
            model=body.model,
            temperature=body.temperature,
            icon=body.icon,
            tags=body.tags,
            persona_id=body.id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.put("/{persona_id}")
async def update_persona(persona_id: str, body: UpdatePersonaRequest):
    try:
        return persona_store.update_persona(persona_id, body.model_dump(exclude_none=True))
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.delete("/{persona_id}")
async def delete_persona(persona_id: str):
    try:
        deleted = persona_store.delete_persona(persona_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not deleted:
        raise HTTPException(status_code=404, detail="Persona not found.")
    return {"deleted": True, "id": persona_id}


@router.post("/{persona_id}/reset")
async def reset_persona(persona_id: str):
    try:
        return persona_store.reset_builtin_persona(persona_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
