# Disclaimer

## 1. AI Output Accuracy and No Professional Advice

OpenSolen connects to local and third-party large language models (LLMs). AI-generated outputs can be inaccurate, incomplete, outdated, or fabricated ("hallucinated"). Outputs are provided **as-is** for informational and productivity purposes only and do **not** constitute legal, medical, financial, tax, engineering, or safety-critical advice. Always independently verify important facts, code, calculations, and decisions before acting on them.

## 2. Local Command Execution & Playwright MCP Risks

OpenSolen provides optional tools that can read/write files in your configured workspace, execute local terminal commands, connect to third-party Model Context Protocol (MCP) servers, and automate web browsing via Playwright MCP:

- You are solely responsible for reviewing and approving any shell command, file modification, MCP server connection, or browser automation action.
- Running shell commands or connecting untrusted third-party MCP servers carries inherent risk of unintended file modification, data loss, or system changes. Keep regular backups of important data and only connect MCP servers you trust.

## 3. Bring-Your-Own-Key (BYOK) & Provider Terms of Service

OpenSolen is a local client application; it does not resell, proxy, or pool commercial LLM API access.

- You must supply your own personal API keys directly from each provider (one personal key per provider, governed by your own account and billing relationship).
- You are solely responsible for complying with each provider's Terms of Service, acceptable use policies, rate limits, and billing rules.
- OpenSolen explicitly prohibits and does not support consumer OAuth session token extraction, account pooling, or unauthorized web scraping of consumer chat interfaces.

## 4. Optional Persian Piper Voice Pack Dataset Provenance Notice

The optional Persian (`fa_IR`) Piper neural text-to-speech voice pack is **not** bundled in the core installer and is downloaded only if you explicitly choose to install it from Settings. Users should note that upstream community-trained Piper voice models may carry distinct model-card terms and upstream audio dataset provenance considerations; review the model card displayed in **Settings -> About & Licenses** before using optional voice packs in commercial or redistributed media.

## 5. Limitation of Liability

This software is provided under the **Apache License, Version 2.0**, on an **"AS IS" BASIS, WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND**, either express or implied. See [LICENSE](./LICENSE) for full terms.
