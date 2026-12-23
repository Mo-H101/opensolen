"""
OpenAI-compatible tool schemas and dispatcher for the 4 native memory agent tools (SPEC_06):
  1. memory_search(query, notebook=None, tags=None, limit=6)
  2. memory_read(identifier, section=None)
  3. memory_write(title, content, mode="overwrite"|"append"|"replace_section", section=None, notebook="", tags=None, permalink=None)
  4. memory_list_links(identifier, depth=1|2)
"""

from __future__ import annotations

from typing import Any

from app.services.memory_engine.service import memory_engine

MEMORY_SEARCH_TOOL = "memory_search"
MEMORY_READ_TOOL = "memory_read"
MEMORY_WRITE_TOOL = "memory_write"
MEMORY_LIST_LINKS_TOOL = "memory_list_links"

NATIVE_MEMORY_TOOL_NAMES: frozenset[str] = frozenset(
    {
        MEMORY_SEARCH_TOOL,
        MEMORY_READ_TOOL,
        MEMORY_WRITE_TOOL,
        MEMORY_LIST_LINKS_TOOL,
    }
)

NATIVE_MEMORY_TOOL_SCHEMAS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": MEMORY_SEARCH_TOOL,
            "description": "Search the user's personal Markdown memory vault using hybrid full-text, semantic, and wikilink graph ranking.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "Search query (supports English and Persian/Arabic).",
                    },
                    "notebook": {
                        "type": "string",
                        "description": "Optional notebook slug to scope the search.",
                    },
                    "tags": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Optional list of tags that matching notes must include.",
                    },
                    "limit": {
                        "type": "integer",
                        "description": "Maximum number of results to return (default 6).",
                        "default": 6,
                    },
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": MEMORY_READ_TOOL,
            "description": "Read a personal memory note by title, permalink, path, ID, or alias, optionally extracting a single Markdown section.",
            "parameters": {
                "type": "object",
                "properties": {
                    "identifier": {
                        "type": "string",
                        "description": "Note title, permalink, relative path, ID, or alias.",
                    },
                    "section": {
                        "type": "string",
                        "description": "Optional Markdown heading title to read only that section.",
                    },
                },
                "required": ["identifier"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": MEMORY_WRITE_TOOL,
            "description": "Create or update a personal Markdown memory note with YAML frontmatter. Preserves existing custom user frontmatter properties.",
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {
                        "type": "string",
                        "description": "Human-readable note title.",
                    },
                    "content": {
                        "type": "string",
                        "description": "Markdown body content to write, append, or place under the target section.",
                    },
                    "mode": {
                        "type": "string",
                        "enum": ["overwrite", "append", "replace_section"],
                        "description": "Write mode: overwrite (default), append, or replace_section.",
                        "default": "overwrite",
                    },
                    "section": {
                        "type": "string",
                        "description": "Markdown heading name (required when mode is replace_section).",
                    },
                    "notebook": {
                        "type": "string",
                        "description": "Optional notebook slug (empty string for global memory).",
                        "default": "",
                    },
                    "tags": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Optional list of tags for the note.",
                    },
                    "permalink": {
                        "type": "string",
                        "description": "Optional stable permalink slug.",
                    },
                },
                "required": ["title", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": MEMORY_LIST_LINKS_TOOL,
            "description": "Inspect incoming and outgoing [[wikilinks]] and typed relations for a memory note up to 1 or 2 hops.",
            "parameters": {
                "type": "object",
                "properties": {
                    "identifier": {
                        "type": "string",
                        "description": "Note title, permalink, relative path, ID, or alias.",
                    },
                    "depth": {
                        "type": "integer",
                        "enum": [1, 2],
                        "description": "Graph traversal depth: 1 (direct links) or 2 (2-hop neighbors).",
                        "default": 1,
                    },
                },
                "required": ["identifier"],
            },
        },
    },
]


def resolve_native_memory_tool_name(tool_name: str) -> str | None:
    """Return canonical native memory tool name if `tool_name` matches one of the 4 tools."""
    raw = (tool_name or "").strip()
    if raw in NATIVE_MEMORY_TOOL_NAMES:
        return raw
    if "__" in raw:
        tail = raw.rsplit("__", 1)[-1]
        if tail in NATIVE_MEMORY_TOOL_NAMES:
            return tail
    return None


async def execute_native_memory_tool(tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """Execute one of the 4 native memory tools and return a JSON-serializable dict."""
    canonical = resolve_native_memory_tool_name(tool_name)
    args = arguments if isinstance(arguments, dict) else {}

    if canonical == MEMORY_SEARCH_TOOL:
        query = str(args.get("query") or "").strip()
        notebook = args.get("notebook")
        tags = args.get("tags") if isinstance(args.get("tags"), list) else None
        limit = int(args.get("limit") or 6)
        return await memory_engine.memory_search(
            query,
            notebook=str(notebook).strip() if notebook else None,
            tags=[str(t) for t in tags] if tags else None,
            limit=limit,
        )

    if canonical == MEMORY_READ_TOOL:
        identifier = str(args.get("identifier") or "").strip()
        section = args.get("section")
        return await memory_engine.memory_read(
            identifier,
            section=str(section).strip() if section else None,
        )

    if canonical == MEMORY_WRITE_TOOL:
        title = str(args.get("title") or "").strip()
        content = str(args.get("content") or "")
        mode = str(args.get("mode") or "overwrite").strip()
        section = args.get("section")
        notebook = str(args.get("notebook") or "").strip()
        tags = args.get("tags") if isinstance(args.get("tags"), list) else None
        permalink = args.get("permalink")
        return await memory_engine.memory_write(
            title=title,
            content=content,
            mode=mode,
            section=str(section).strip() if section else None,
            notebook=notebook,
            tags=[str(t) for t in tags] if tags else None,
            permalink=str(permalink).strip() if permalink else None,
        )

    if canonical == MEMORY_LIST_LINKS_TOOL:
        identifier = str(args.get("identifier") or "").strip()
        depth = int(args.get("depth") or 1)
        return await memory_engine.memory_list_links(identifier, depth=depth)

    raise ValueError(f"Unknown native memory tool: {tool_name}")
