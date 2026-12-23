from typing import Any


def build_context(chunks: list[dict[str, Any]]) -> str:
    """
    Build a readable document context block from retrieved chunks,
    including each chunk's source filename and page number.
    """
    if not chunks:
        return ""

    parts: list[str] = []
    for chunk in chunks:
        metadata = chunk.get("metadata") or {}
        source_name = metadata.get("source_name", "Unknown Source")
        page = metadata.get("page", "?")
        parts.append(
            f"[Source: {source_name} | Page {page}]\n"
            f"{chunk.get('text', '').strip()}"
        )

    return "\n\n---\n\n".join(parts)
