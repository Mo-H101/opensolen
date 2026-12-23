# Privacy Policy

Free code signing provided by SignPath.io, certificate by SignPath Foundation.

## 1. Zero-Telemetry and Zero-Unsolicited-Network-Transfer Pledge

OpenSolen is a local-first desktop AI workbench licensed under the Apache License, Version 2.0. By design:

- **Telemetry: Disabled.** OpenSolen collects no analytics, usage metrics, crash reports, device identifiers, or behavioral telemetry. There is no telemetry endpoint and no background reporting toggle to opt out of.
- **Zero Unsolicited Background Network Transfers:** `CATALOG_SYNC_DISABLED=1` is enforced by default so the bundled FreeLLMAPI router makes zero unsolicited background requests on startup or idle. Model catalog refresh occurs only if you explicitly opt in under **Settings -> About & Licenses**.
- **100% Offline UI Assets:** All UI typefaces (`@fontsource-variable/inter`, `@fontsource-variable/jetbrains-mono`, `@fontsource-variable/vazirmatn`) and rendering assets are bundled locally. The desktop UI makes zero external CDN or font requests.
- **Local-Only Secrets:** Provider API keys and credentials are encrypted at rest using Windows DPAPI (`CryptProtectData`) bound to your local Windows user account and are never transmitted anywhere except directly to the provider endpoint you configured.

## 2. On-Device vs. Outbound Data Flow

| Data Category | Stored / Processed On-Device | Sent Off-Device (Outbound) | User Control |
| --- | --- | --- | --- |
| Chat history, threads & folders | SQLite database in local AppData (`%LOCALAPPDATA%\OpenSolen\`) | **Never**, except conversation context included in prompts you send to a cloud LLM provider | Fully local; exportable and deletable anytime |
| Workspace files & local notes | Local disk (`OpenSolen Workspace`) | **Never**, unless you explicitly attach a file or invoke a tool that sends excerpted content to a cloud LLM | Local-only by default; use Ollama/LM Studio for 100% offline use |
| Provider API keys & secrets | Local DPAPI-encrypted vault | Sent only as `Authorization` headers to the matching provider API you configured | Editable or revocable anytime in Settings |
| Local Ollama / local TTS & STT | 100% on-device (`127.0.0.1`) | **Never** | No internet required after optional pack download |
| Cloud LLM prompts & responses (BYOK) | Cached in local SQLite | Sent directly to your chosen cloud provider (e.g., OpenAI, Anthropic, Google, Groq, OpenRouter) | Only triggered when you send a prompt to a cloud model |
| Optional Model Pack downloads | Saved to local AppData | Outbound download only when you explicitly click Download in Settings | Strictly opt-in; verified by SHA-256 |
| Model catalog sync | Local router cache | **Disabled by default** (`CATALOG_SYNC_DISABLED=1`) | Opt-in switch in Settings -> About & Licenses |
| Experimental web search | Processed locally | Outbound search query only when web search tool is explicitly invoked | Optional tool; can be disabled in Settings |
| Telemetry / crash analytics | None collected | **Never** (`Telemetry: Disabled`) | Permanently disabled |

## 3. Third-Party Cloud Providers & Free-Tier Training Warnings

When you configure your own API key (BYOK) for a third-party cloud LLM provider, your prompts and attached context are governed by that provider's privacy policy and terms of service.

**Important Warning for Free-Tier Providers:**
- **Groq (Free Tier):** Free-tier requests may be logged, retained, or used for service improvement or model evaluation depending on your Groq account settings.
- **Google AI Studio (Free Tier):** Free-tier API usage may be logged and reviewed by human reviewers and used to improve Google products and machine-learning models. Do not submit confidential, regulated, or sensitive personal data on free-tier keys.
- **OpenRouter (`:free` models):** Free-routed models on OpenRouter frequently route to upstream providers that log prompts and completions for training or evaluation. Check provider data-retention policies in OpenRouter before sending sensitive information.

For strict confidentiality, use a paid zero-data-retention (ZDR) API tier or run local models via Ollama or LM Studio.

## 4. Experimental Web Search Disclosure (DuckDuckGo)

If you enable and invoke the optional web search tool, OpenSolen may query DuckDuckGo search endpoints as an experimental fallback when no dedicated search API key is configured. Search queries you explicitly initiate are sent to the selected search provider; no background queries are ever issued automatically.

## 5. Code Signing & Related Policies

- [Code Signing Policy](./CODE_SIGNING_POLICY.md)
- [Security Policy](./SECURITY.md)
- [Disclaimer](./DISCLAIMER.md)
