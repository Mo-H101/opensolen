---
name: opensolen-qa-deep-research-export
description: "QA-04: Verify OpenSolen v2.0.0 Deep Research zero third-party favicon/image leaks, verified citation grounding, EN/FA TOC anchor scroll accuracy, .md/.txt export schemas, and native PrintToPdf multi-page export with zero tauri.localhost footers."
compatibility: "Windows 10/11, PowerShell 5.1+, Python 3.11+, Tauri v2 WebView2 PrintToPdf"
allowed-tools: "Read Write Bash Grep Glob"
metadata:
  qa-id: "QA-04"
  check-count: 5
  target-version: "2.0.0"
---

# QA-04 — Deep Research, Citation Grounding & Native Export Verification

Run all 5 checks against Deep Research reports and export pipelines (`.md`, `.txt`, and WebView2 `PrintToPdf`), then emit `qa/evidence/<run_id>/QA-04.evidence.json`.

## Checks & Strict Thresholds

### QA-04.1 — Zero Third-Party Favicon / Image Network Leaks (`P0`)
- Verify Deep Research source cards and exported HTML/PDF never issue third-party network requests for favicons (e.g., `google.com/s2/favicons`) or remote images; `pdf_export.rs` blocks all subresources outside `https://export.local/`.
- Command (PowerShell 5.1):
  ```powershell
  Set-Location D:\Projects\OpenSolen\desktop\src-tauri; cargo test --lib pdf_export -- --nocapture
  Set-Location D:\Projects\OpenSolen\backend; .\.venv\Scripts\pytest tests/test_task_h_deep_research.py -v
  ```
- **Pass:** `0` external favicon/image requests observed; `export_local_uri_allowlist_filters_subresources_and_navigations` passes.

### QA-04.2 — Verified Citation Grounding (`P0`)
- Confirm every inline citation badge `[n]` in Deep Research reports maps to a real retrieved source URL/title in the sources array with zero dangling/out-of-bounds indices.
- Command:
  ```powershell
  Set-Location D:\Projects\OpenSolen\backend; .\.venv\Scripts\pytest tests/test_task_h_deep_research.py tests/test_phase10_branching_research_terminal.py -v
  ```
- **Pass:** `100%` of inline citation indices resolve to retrieved sources; `0` fabricated or broken citation IDs.

### QA-04.3 — EN / FA TOC Anchor Scroll Accuracy (`P1`)
- Verify Table of Contents (TOC) links in both English (LTR) and Persian (RTL) research reports generate stable Unicode/slug anchors and scroll the target heading cleanly into view without header overlap.
- Command:
  ```powershell
  Set-Location D:\Projects\OpenSolen\frontend; npm test
  ```
- **Pass:** Clicking any EN or FA TOC entry scrolls its matching heading into the viewport (`top >= 0` and within visible scroll container).

### QA-04.4 — `.md` and `.txt` Export Schemas (`P1`)
- Verify Markdown (`.md`) and plain-text (`.txt`) exports preserve UTF-8 (including Persian text & ZWNJ `U+200C`), headings, citations, and metadata without HTML tag leakage or corrupted characters.
- Command:
  ```powershell
  Set-Location D:\Projects\OpenSolen\backend; .\.venv\Scripts\pytest tests/test_phase8_search_routing_export.py tests/test_pdf_and_tts_v2.py -v
  ```
- **Pass:** Exported `.md` and `.txt` files decode cleanly as UTF-8, retain all sections/citations, and contain zero raw HTML escape artifacts.

### QA-04.5 — `PrintToPdf` Multi-Page Layout & Zero `tauri.localhost` Footer Leak (`P0`)
- Confirm `desktop/src-tauri/src/pdf_export.rs` sets `SetShouldPrintBackgrounds(true)` and `SetShouldPrintHeaderAndFooter(false)`, generates valid `%PDF-1.` multi-page output offline via `export.local`, and contains `0` occurrences of `tauri.localhost` or `export.local` in extracted PDF text.
- Command:
  ```powershell
  Select-String -Path "D:\Projects\OpenSolen\desktop\src-tauri\src\pdf_export.rs" -Pattern "SetShouldPrintBackgrounds\(true\)|SetShouldPrintHeaderAndFooter\(false\)"
  Set-Location D:\Projects\OpenSolen\desktop\src-tauri; cargo test --lib pdf_export -- --nocapture
  ```
- **Pass:** Both print settings verified in Rust, PDF starts with `%PDF-`, renders multi-page content with embedded offline fonts, and extracted text has `0` `tauri.localhost` footer leaks.

## Evidence Output
Write `qa/evidence/<run_id>/QA-04.evidence.json` conforming to the OpenSolen QA Evidence v1.0.0 schema (`skill_id: "QA-04"`, `skill_name: "opensolen-qa-deep-research-export"`, 5 check entries `QA-04.1`..`QA-04.5`).
