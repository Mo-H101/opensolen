"""
Canonical 122-platform provider directory manifest for OpenSolen v2.1.1.

Sourced from FreeLLMAPI v0.16.86 `shared/types.ts` `Platform` union (123 entries)
minus `'sambanova'` (omitted by `addKeySchema` in `routes/keys.ts`), leaving
exactly 122 valid platforms categorized for OpenSolen's unified Providers UI.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class PlatformCatalogEntry:
    id: str
    display_name: str
    category: str  # chat | keyless | search | media | embeddings | local
    description: str
    requires_key: bool = True
    key_url: str = ""
    popular: bool = False


# Exact 122 valid platforms (shared/types.ts Platform union minus 'sambanova')
PLATFORM_IDS_122: tuple[str, ...] = (
    "google",
    "groq",
    "cerebras",
    "sail",
    "aclide",
    "speka",
    "kenari",
    "kiosapi",
    "beatapi",
    "apinex",
    "onomeo",
    "iteracompute",
    "typhoon",
    "plugsky",
    "inferbase",
    "simplellm",
    "llmtr",
    "gizmo",
    "blockrun",
    "moondream",
    "jamai",
    "nabh",
    "zro",
    "novai",
    "apify",
    "hfspaces",
    "varosity",
    "speechflow",
    "cloudinary",
    "nyckel",
    "apiverve",
    "sttai",
    "meldport",
    "numes",
    "pinecone",
    "mixlayer",
    "gonkabroker",
    "nagaai",
    "60db",
    "rime",
    "typecast",
    "cartesia",
    "silvr",
    "freetts",
    "replicavox",
    "freeinference",
    "meganova",
    "voidai",
    "munito",
    "kado",
    "freemodel",
    "electronhub",
    "experiential",
    "router9",
    "septor",
    "clod",
    "speechify",
    "freeai",
    "roboflow",
    "blaze",
    "lucidity",
    "airforce",
    "dreamprompting",
    "waterfall",
    "bai",
    "anyapi",
    "powertokens",
    "cheapllm",
    "llmkiwi",
    "tokenreply",
    "puter",
    "radeon",
    "nvidia",
    "mistral",
    "openrouter",
    "cohere",
    "tavily",
    "exa",
    "firecrawl",
    "linkup",
    "parallel",
    "serpsearch",
    "keenable",
    "halx",
    "aisense",
    "classifierdev",
    "tanod",
    "nutrient",
    "brave",
    "outcrawl",
    "tinyfish",
    "serpapi",
    "cloudflare",
    "zhipu",
    "ollama",
    "kilo",
    "pollinations",
    "llm7",
    "huggingface",
    "opencode",
    "ovh",
    "agnes",
    "reka",
    "siliconflow",
    "routeway",
    "bazaarlink",
    "ainative",
    "aion",
    "requesty",
    "navy",
    "nara",
    "sealion",
    "orcarouter",
    "unorouter",
    "xkiro",
    "modelscope",
    "qianfan",
    "volcengine",
    "longcat",
    "xfyun",
    "aihorde",
    "custom",
)

SEARCH_PLATFORM_IDS: frozenset[str] = frozenset(
    {
        "tavily",
        "exa",
        "firecrawl",
        "linkup",
        "parallel",
        "serpsearch",
        "keenable",
        "brave",
        "outcrawl",
        "tinyfish",
        "serpapi",
    }
)

KEYLESS_PLATFORM_IDS: frozenset[str] = frozenset(
    {
        "kilo",
        "ovh",
        "pollinations",
        "llm7",
        "aihorde",
        "beatapi",
        "halx",
        "aisense",
        "classifierdev",
        "tanod",
        "nutrient",
        "apiverve",
    }
)

MEDIA_PLATFORM_IDS: frozenset[str] = frozenset(
    {
        "moondream",
        "novai",
        "speechflow",
        "cloudinary",
        "nyckel",
        "sttai",
        "60db",
        "rime",
        "typecast",
        "cartesia",
        "freetts",
        "replicavox",
        "speechify",
        "roboflow",
        "siliconflow",
        "hfspaces",
        "freeai",
    }
)

EMBEDDING_PLATFORM_IDS: frozenset[str] = frozenset(
    {
        "pinecone",
        "speka",
        "freeinference",
        "cohere",
    }
)

LOCAL_PLATFORM_IDS: frozenset[str] = frozenset({"ollama", "custom"})

POPULAR_PLATFORM_IDS: frozenset[str] = frozenset(
    {
        "groq",
        "google",
        "nvidia",
        "openrouter",
        "cerebras",
        "mistral",
        "cohere",
        "huggingface",
        "cloudflare",
        "zhipu",
        "ollama",
        "custom",
        "tavily",
        "brave",
        "exa",
        "kilo",
        "ovh",
    }
)

_DISPLAY_NAMES: dict[str, str] = {
    "google": "Gemini",
    "gemini": "Gemini",
    "groq": "Groq",
    "cerebras": "Cerebras",
    "nvidia": "NVIDIA NIM",
    "openrouter": "OpenRouter",
    "mistral": "Mistral",
    "cohere": "Cohere",
    "huggingface": "Hugging Face",
    "cloudflare": "Cloudflare Workers AI",
    "zhipu": "Zhipu",
    "ollama": "Ollama",
    "lmstudio": "LM Studio",
    "custom": "Custom Endpoint",
    "openai": "OpenAI",
    "anthropic": "Anthropic",
    "deepseek": "DeepSeek",
    "kilo": "Kilo",
    "pollinations": "Pollinations",
    "llm7": "LLM7",
    "opencode": "OpenCode Zen",
    "ovh": "OVHcloud AI",
    "agnes": "Agnes AI",
    "reka": "Reka",
    "siliconflow": "SiliconFlow",
    "routeway": "Routeway",
    "bazaarlink": "BazaarLink",
    "ainative": "AINative Studio",
    "aion": "Aion Labs",
    "requesty": "Requesty",
    "navy": "NavyAI",
    "nara": "NaraRouter",
    "sealion": "SEA-LION",
    "orcarouter": "OrcaRouter",
    "unorouter": "UnoRouter",
    "xkiro": "xKiro",
    "modelscope": "ModelScope",
    "qianfan": "Baidu Qianfan",
    "volcengine": "Volcengine Ark",
    "longcat": "LongCat",
    "xfyun": "iFlytek Spark",
    "aihorde": "AI Horde",
    "tavily": "Tavily",
    "exa": "Exa",
    "firecrawl": "Firecrawl",
    "linkup": "Linkup",
    "parallel": "Parallel",
    "serpsearch": "SerpSearch",
    "keenable": "Keenable",
    "brave": "Brave Search",
    "outcrawl": "Outcrawl",
    "tinyfish": "TinyFish",
    "serpapi": "SerpAPI",
    "sail": "Sail Research",
    "aclide": "ACLIDE",
    "speka": "Speka",
    "kenari": "Kenari",
    "kiosapi": "KiosAPI",
    "beatapi": "BeatAPI",
    "apinex": "Apinex",
    "onomeo": "Onomeo",
    "iteracompute": "IteraCompute",
    "typhoon": "Typhoon",
    "plugsky": "PlugSky",
    "inferbase": "InferBase",
    "simplellm": "SimpleLLM",
    "llmtr": "LLMTR",
    "gizmo": "Gizmo",
    "blockrun": "BlockRun",
    "moondream": "Moondream",
    "jamai": "JamAI",
    "nabh": "Nabh",
    "zro": "Zro",
    "novai": "NovAI",
    "apify": "Apify",
    "hfspaces": "Hugging Face Spaces",
    "varosity": "Varosity",
    "speechflow": "SpeechFlow",
    "cloudinary": "Cloudinary",
    "nyckel": "Nyckel",
    "apiverve": "APIVerve",
    "sttai": "STT AI",
    "meldport": "Meldport",
    "numes": "Numes",
    "pinecone": "Pinecone",
    "mixlayer": "Mixlayer",
    "gonkabroker": "GonkaBroker",
    "nagaai": "NagaAI",
    "60db": "60dB",
    "rime": "Rime",
    "typecast": "Typecast",
    "cartesia": "Cartesia",
    "silvr": "Silvr",
    "freetts": "FreeTTS",
    "replicavox": "ReplicaVox",
    "freeinference": "FreeInference",
    "meganova": "MegaNova",
    "voidai": "VoidAI",
    "munito": "Munito",
    "kado": "Kado",
    "freemodel": "FreeModel",
    "electronhub": "ElectronHub",
    "experiential": "Experiential",
    "router9": "Router9",
    "septor": "Septor",
    "clod": "Clod",
    "speechify": "Speechify",
    "freeai": "FreeAI",
    "roboflow": "Roboflow",
    "blaze": "Blaze",
    "lucidity": "Lucidity",
    "airforce": "Airforce",
    "dreamprompting": "DreamPrompting",
    "waterfall": "Waterfall",
    "bai": "B.AI",
    "anyapi": "AnyAPI",
    "powertokens": "PowerTokens",
    "cheapllm": "CheapLLM",
    "llmkiwi": "LLM.kiwi",
    "tokenreply": "TokenReply",
    "puter": "Puter",
    "radeon": "AMD Radeon Cloud",
    "halx": "HalX",
    "aisense": "AISense",
    "classifierdev": "Classifier.dev",
    "tanod": "Tanod",
    "nutrient": "Nutrient",
    "auto": "Auto Router",
}

_KEY_URLS: dict[str, str] = {
    "groq": "https://console.groq.com/keys",
    "google": "https://aistudio.google.com/apikey",
    "nvidia": "https://build.nvidia.com",
    "openrouter": "https://openrouter.ai/keys",
    "cerebras": "https://cloud.cerebras.ai",
    "mistral": "https://console.mistral.ai/api-keys",
    "cohere": "https://dashboard.cohere.com/api-keys",
    "huggingface": "https://huggingface.co/settings/tokens",
    "cloudflare": "https://dash.cloudflare.com/profile/api-tokens",
    "zhipu": "https://open.bigmodel.cn/usercenter/apikeys",
    "tavily": "https://app.tavily.com/home",
    "brave": "https://api.search.brave.com/app/keys",
    "exa": "https://dashboard.exa.ai/api-keys",
    "firecrawl": "https://www.firecrawl.dev/app/api-keys",
}

_DESCRIPTIONS: dict[str, str] = {
    "groq": "Ultra-fast Llama, Qwen & Gemma inference with free tier.",
    "google": "Google AI Studio Gemini 2.5 Flash & Pro models.",
    "nvidia": "DeepSeek, Llama & Nemotron hosted on NVIDIA NIM.",
    "openrouter": "Unified gateway to free and paid models across providers.",
    "cerebras": "High-speed wafer-scale inference for Llama & Qwen.",
    "mistral": "Mistral, Codestral & Pixtral models with free tier.",
    "cohere": "Command chat and enterprise embedding models.",
    "huggingface": "Hugging Face Inference Providers meta-router.",
    "cloudflare": "Cloudflare Workers AI serverless inference.",
    "zhipu": "GLM-4 Flash & Vision models from Zhipu AI.",
    "ollama": "Local private models running via Ollama on your PC.",
    "custom": "Any OpenAI-compatible local or private endpoint URL.",
    "tavily": "AI-optimized web search API.",
    "brave": "Independent privacy-focused web search API.",
    "exa": "Neural semantic web search API.",
    "kilo": "Keyless anonymous chat gateway.",
    "ovh": "OVHcloud AI Endpoints keyless anonymous tier.",
    "pollinations": "Keyless community chat and media generation.",
    "aihorde": "Community-powered volunteer inference network.",
}


def format_provider_label(platform: str | None) -> str:
    """Return a clean human-readable OpenSolen provider label (never raw upstream jargon)."""
    raw = str(platform or "").strip()
    if not raw:
        return "Auto Router"
    low = raw.lower()
    if low in ("freellmapi", "model router", "router", "auto"):
        return "Auto Router"
    if low in _DISPLAY_NAMES:
        return _DISPLAY_NAMES[low]
    if low.endswith("-local"):
        base = low[: -len("-local")]
        return f"{_DISPLAY_NAMES.get(base, base.title())} (Local)"
    return raw.replace("-", " ").replace("_", " ").title()


def _category_for_platform(pid: str) -> str:
    if pid in LOCAL_PLATFORM_IDS:
        return "local"
    if pid in SEARCH_PLATFORM_IDS:
        return "search"
    if pid in MEDIA_PLATFORM_IDS:
        return "media"
    if pid in EMBEDDING_PLATFORM_IDS:
        return "embeddings"
    if pid in KEYLESS_PLATFORM_IDS:
        return "keyless"
    return "chat"


def _default_description(pid: str, category: str) -> str:
    if pid in _DESCRIPTIONS:
        return _DESCRIPTIONS[pid]
    if category == "search":
        return "Web search engine provider for grounded research and agent lookups."
    if category == "keyless":
        return "Keyless or decision-routing provider available with minimal setup."
    if category == "media":
        return "Image, vision, video, speech, or audio generation provider."
    if category == "embeddings":
        return "Vector embeddings and retrieval model provider."
    if category == "local":
        return "Local or self-hosted OpenAI-compatible model endpoint."
    return "Free-tier and BYOK chat/LLM inference provider."


def build_static_platform_directory() -> list[dict[str, Any]]:
    """Return the complete 122-platform directory manifest (excluding retired 'sambanova')."""
    entries: list[dict[str, Any]] = []
    for pid in PLATFORM_IDS_122:
        cat = _category_for_platform(pid)
        entries.append(
            {
                "id": pid,
                "display_name": format_provider_label(pid),
                "category": cat,
                "description": _default_description(pid, cat),
                "requires_key": pid not in KEYLESS_PLATFORM_IDS and pid != "ollama",
                "key_url": _KEY_URLS.get(pid, ""),
                "popular": pid in POPULAR_PLATFORM_IDS,
                "model_count": 0,
                "configured_key_count": 0,
                "keyless_available": pid in KEYLESS_PLATFORM_IDS,
                "search_engines_count": 0,
                "decision_models_count": 0,
            }
        )
    # Sort popular platforms first, then alphabetically by display_name
    entries.sort(key=lambda item: (0 if item["popular"] else 1, item["display_name"].lower()))
    return entries


VALID_PLATFORM_IDS: frozenset[str] = frozenset(PLATFORM_IDS_122)
