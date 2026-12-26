from __future__ import annotations

import asyncio
import logging

from fastapi import APIRouter, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field

from app.core.config import settings
from app.services.redaction import redact_text
from app.services.tts import (
    EmptyTTSTextError,
    InvalidTTSVoiceError,
    TTSModelMissingError,
    TTSPackNotInstalledError,
    TTSSynthesisError,
    get_active_provider,
    get_tts_catalog,
    synthesize_speech,
)

logger = logging.getLogger("opensolen.tts")
router = APIRouter(prefix="/api/tts", tags=["tts"])


class SpeakRequest(BaseModel):
    text: str = Field(..., description="Markdown or plain text to synthesize")
    voice: str | None = Field(default="auto", description="Neural voice ID or 'auto'")
    rate: float = Field(default=1.0, description="Playback speed multiplier (0.5..2.0)")


@router.get("/voices")
async def list_tts_voices():
    return get_tts_catalog()


@router.post("/speak")
async def speak_text(req: SpeakRequest):
    provider = get_active_provider()
    if provider == "browser":
        raise HTTPException(
            status_code=503,
            detail="Neural TTS is disabled by configuration; use local browser speech.",
        )

    try:
        result = await synthesize_speech(
            text=req.text,
            voice=req.voice,
            rate=req.rate,
        )
    except EmptyTTSTextError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except InvalidTTSVoiceError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except TTSPackNotInstalledError as exc:
        logger.info("Optional TTS pack not installed: %s", redact_text(str(exc)))
        raise HTTPException(
            status_code=503,
            detail=str(exc),
            headers={"X-OpenSolen-TTS-Status": "pack_not_installed"},
        ) from exc
    except TTSModelMissingError as exc:
        logger.info("Local TTS weights missing: %s", redact_text(str(exc)))
        raise HTTPException(
            status_code=503,
            detail=str(exc),
            headers={"X-OpenSolen-TTS-Status": "model_missing"},
        ) from exc
    except asyncio.TimeoutError as exc:
        logger.warning("Neural TTS timed out after %ss.", settings.tts_timeout_seconds)
        raise HTTPException(
            status_code=503,
            detail="Neural TTS timed out; falling back to local browser speech.",
        ) from exc
    except (TTSSynthesisError, Exception) as exc:
        safe_err = redact_text(str(exc)).strip()
        logger.warning("Neural TTS synthesis failed: %s", safe_err)
        detail_msg = (
            f"Neural TTS synthesis failed: {safe_err[:240]}"
            if safe_err
            else "Neural TTS is temporarily unavailable; falling back to local browser speech."
        )
        raise HTTPException(
            status_code=503,
            detail=detail_msg,
            headers={"X-OpenSolen-TTS-Status": "synthesis_error"},
        ) from exc

    return Response(
        content=result.audio_bytes,
        media_type=result.media_type,
        headers={
            "X-Content-Type-Options": "nosniff",
            "X-TTS-Voice": result.voice,
            "X-OpenSolen-TTS-Engine": result.engine,
            "Cache-Control": "private, max-age=3600",
        },
    )
