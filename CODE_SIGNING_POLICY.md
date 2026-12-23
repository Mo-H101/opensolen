# Code Signing Policy

**OpenSolen** (`https://github.com/Mo-H101/opensolen`) is open-source software licensed exclusively under the **Apache License, Version 2.0** (see [LICENSE](./LICENSE)).

## 1. Free Code Signing Attribution

Free code signing provided by SignPath.io, certificate by SignPath Foundation.

## 2. Privacy Policy

This code signing policy incorporates and links directly to our [Privacy Policy](./PRIVACY.md). The signed application contains zero telemetry (`Telemetry: Disabled`), makes zero unsolicited network transfers on startup (`CATALOG_SYNC_DISABLED=1` by default), and bundles all UI fonts offline.

## 3. Team Roles and Access Control

OpenSolen is maintained by a sole maintainer who holds the following SignPath roles under strict hardware/TOTP multi-factor authentication:

- **Author:** Sole project maintainer (commits source code and initiates signed release builds via signed Git tags on branch-protected `main`).
- **Reviewer:** Sole project maintainer (reviews CI build logs, CycloneDX SBOM, SHA-256 checksums, and draft release artifacts prior to signing approval).
- **Approver:** Sole project maintainer (approves SignPath Foundation signing requests after verifying build provenance).

### Required Security Controls
- **Multi-Factor Authentication (MFA):** Enforced on both the GitHub maintainer account and the SignPath account.
- **Branch Protection:** The `main` branch is protected against force pushes and unverified history rewrites.
- **Public Reproducible Builds:** All signed binaries are built exclusively in public GitHub Actions workflows (`.github/workflows/release.yml`) from tagged commits on `main` — never on local developer workstations.
- **Draft Release Verification:** Every release is published first to a **Draft** GitHub Release (`draft: true`) for clean-VM verification before public publication.

## 4. Exact Scope of Signed Artifacts

Only first-party executables compiled from this repository are submitted to SignPath Foundation for Authenticode signing. Artifact names are driven by `brand.json` (`OpenSolen` v2.0.0):

1. **Application Executable (Signing Gate 1):** `OpenSolen.exe` — compiled from `desktop/src-tauri` by Tauri in Job 1 (`stage-and-build`) and signed in Job 2 (`sign-app-exe`). This signed `OpenSolen.exe` is also packaged inside `OpenSolen-v<version>-Portable.zip`.
2. **Windows Installer (Signing Gate 2):** `OpenSolen-Setup.exe` — NSIS installer packaged in Job 3 (`package-artifacts`) containing the already-signed `OpenSolen.exe`, signed in Job 4 (`sign-installer`).

Post-Authenticode Tauri updater signatures (`.sig`) are generated **after** Authenticode signing completes so updater verification covers the final signed installer bytes.

## 5. Explicit Prohibition on Signing Third-Party Binaries

Our SignPath Foundation Authenticode certificate **MUST NEVER** be used to sign any bundled third-party runtime, library, or binary. Specifically, the following bundled components are distributed strictly **unmodified** and **unsigned by our certificate** (retaining their original upstream vendor signatures where present):

- `python.exe` and all Astral `python-build-standalone` runtime binaries and DLLs
- `node.exe` (Portable Node.js v24 LTS)
- All third-party Python native extension wheels (`.pyd` and `.dll` files)
- All native Node.js addons (`.node` binaries)
- Microsoft Visual C++ Redistributable runtime DLLs (`msvcp140.dll`, `msvcp140_1.dll`, `vcruntime140.dll`, `vcruntime140_1.dll`, `concrt140.dll`, `vcomp140.dll`)

## 6. Incident Response and Certificate Revocation

If a private key, GitHub token, SignPath credential, or signed release artifact is ever suspected of compromise:

1. Immediately revoke affected GitHub Actions secrets and SignPath API tokens.
2. Notify SignPath Foundation immediately to revoke the affected signing certificate if compromise of signing infrastructure is suspected.
3. Pull any affected GitHub Release and publish a security advisory via [SECURITY.md](./SECURITY.md).
