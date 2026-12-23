from app.services.generation.generation_manager import cancel_generation


def stop_generation(conversation_id: str) -> dict[str, object]:
    stopped = cancel_generation(conversation_id)
    return {
        "stopped": stopped,
        "message": "Generation stopped." if stopped else "No active generation.",
    }
