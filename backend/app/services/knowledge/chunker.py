from typing import Any

TARGET_CHUNK_SIZE = 800
CHUNK_OVERLAP = 150


def _split_long_paragraph(paragraph: str, max_len: int) -> list[str]:
    """Split an unusually long single paragraph on whitespace boundaries."""
    if len(paragraph) <= max_len:
        return [paragraph]

    pieces: list[str] = []
    start = 0
    length = len(paragraph)
    while start < length:
        end = min(start + max_len, length)
        if end < length:
            split_at = paragraph.rfind(" ", start, end)
            if split_at > start + max_len // 2:
                end = split_at
        piece = paragraph[start:end].strip()
        if piece:
            pieces.append(piece)
        if end >= length:
            break
        start = max(end - CHUNK_OVERLAP, start + 1)
    return pieces


def chunk_text(pages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """
    Split extracted pages into semantic chunks while preserving page numbers
    and adding overlap for retrieval continuity.
    """
    chunks: list[dict[str, Any]] = []
    chunk_index = 0

    for page in pages:
        page_number = int(page["page"])
        raw_paragraphs = [
            paragraph.strip()
            for paragraph in str(page.get("text") or "").split("\n\n")
            if paragraph.strip()
        ]

        paragraphs: list[str] = []
        for para in raw_paragraphs:
            if len(para) > TARGET_CHUNK_SIZE * 2:
                paragraphs.extend(_split_long_paragraph(para, TARGET_CHUNK_SIZE))
            else:
                paragraphs.append(para)

        current = ""
        for paragraph in paragraphs:
            if len(current) + len(paragraph) + 2 <= TARGET_CHUNK_SIZE:
                current = f"{current}\n\n{paragraph}" if current else paragraph
                continue

            if current:
                chunks.append(
                    {
                        "index": chunk_index,
                        "page": page_number,
                        "text": current,
                    }
                )
                chunk_index += 1
                overlap = current[-CHUNK_OVERLAP:].strip()
                current = f"{overlap}\n\n{paragraph}" if overlap else paragraph
            else:
                current = paragraph

        if current:
            chunks.append(
                {
                    "index": chunk_index,
                    "page": page_number,
                    "text": current,
                }
            )
            chunk_index += 1

    return chunks
