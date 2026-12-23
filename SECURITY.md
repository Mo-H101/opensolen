# Security Policy

## Supported Versions

| Version | Supported |
| --- | --- |
| `v2.x` (current release line) | Yes |
| `< v2.0` | No |

## Reporting a Vulnerability

Please **do not** open public GitHub issues for suspected security vulnerabilities.

Report security issues privately via **GitHub Private Vulnerability Reporting** under this repository's **Security -> Advisories -> Report a vulnerability** tab (`https://github.com/Mo-H101/opensolen/security/advisories/new`).

Please include:
- A clear description of the vulnerability and its security impact.
- Exact steps to reproduce (or a minimal proof-of-concept).
- The affected OpenSolen version, OS build, and configuration (installed vs. portable mode).

You can expect an initial acknowledgement within **72 hours** and a remediation timeline once the report is triaged.

## Security Architecture Summary

OpenSolen is engineered around defense-in-depth for local AI workspaces:

- **Zero-Loopback-Trust IPC:** Every request between the Tauri desktop shell and the local FastAPI backend requires a per-session cryptographically random secret header (`X-OpenSolen-IPC-Token`), and startup liveness is verified via `X-OpenSolen-Health-Proof`. Loopback binding (`127.0.0.1`) is never trusted on its own.
- **Windows DPAPI Secret Vault:** API keys and sensitive tokens are encrypted at rest using Windows Data Protection API (`CryptProtectData`) scoped to the current user, and runtime logs pass through a dedicated secret redactor.
- **MCP Tool Schema Pinning:** Connected Model Context Protocol (MCP) servers have their tool definitions hashed and pinned so silent rug-pull schema mutations are detected and blocked before execution.
- **Playwright SSRF Proxy & Browser Isolation:** Optional browser automation routes through an SSRF-filtering proxy that blocks private/link-local/metadata IP ranges (`127.0.0.0/8`, `10.0.0.0/8`, `169.254.169.254`, `::1`, etc.) and restricts navigation protocols.
- **EchoLeak & Prompt-Injection Defense:** Strict Content Security Policy (`default-src 'self'`, `img-src 'self' blob: data:`, `object-src 'none'`, `frame-ancestors 'none'`) prevents untrusted markdown or model output from exfiltrating conversation data via external image/resource fetches.
- **Defensive SQLite Backup & Restore:** Database restores validate integrity (`PRAGMA integrity_check`), reject symlink/path-traversal archives, and operate atomically before swapping the active database.
- **Strict Build & Supply-Chain Hygiene:** All Python wheels, Node production packages, and Rust crates pass automated zero-copyleft license gates, secret scanning (`gitleaks`), and CycloneDX 1.6 SBOM generation.

## Threat Scope: Local AI, MCP & Terminal Sandbox

- **In Scope:** IPC authentication bypass, DPAPI secret leakage, path traversal outside the configured workspace, SSRF bypass in the Playwright proxy, CSP/XSS/EchoLeak exfiltration in the desktop WebView, MCP schema pinning bypass, and installer/updater signature verification flaws.
- **User Responsibility / Out of Scope:** Commands or MCP tools explicitly approved by the user for execution on their own machine, third-party cloud LLM provider outages or data-retention practices, and compromised local Windows user accounts with existing administrative privileges.
