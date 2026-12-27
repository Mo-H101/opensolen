---
name: opensolen-qa-bilingual-rtl-wcag
description: "QA-06: Verify OpenSolen v2.0.0 bilingual EN/FA RTL layout, CSS logical properties & Persian letter-spacing audit, DOM ZWNJ (U+200C) & Arabic ك/ي FTS5 recall, WCAG 2.2 AA axe-core across light/dark x en/fa, Base UI focus traps & >=24x24px targets, and Mermaid/KaTeX dual-palette gate."
compatibility: "Windows 10/11, PowerShell 5.1+, Node 20+, Vitest, axe-core, Python 3.11+"
allowed-tools: "Read Write Bash Grep Glob"
metadata:
  qa-id: "QA-06"
  check-count: 5
  target-version: "2.0.0"
---

# QA-06 — Bilingual EN/FA RTL, Typography & WCAG 2.2 AA Verification

Run all 5 checks across `D:\Projects\OpenSolen\frontend` and FTS5 backend tests, then emit `qa/evidence/<run_id>/QA-06.evidence.json`.

## Checks & Strict Thresholds

### QA-06.1 — CSS Logical Properties & Persian `letter-spacing` Audit (`P1`)
- Audit `frontend/src` stylesheets and components to confirm RTL-safe logical properties (`margin-inline`, `padding-inline`, `inset-inline`, `text-align: start/end`) are used where directional alignment matters, and Persian/RTL text (`[dir="rtl"]` / `lang="fa"`) never applies positive `letter-spacing` that breaks cursive glyph joining.
- Command (PowerShell 5.1):
  ```powershell
  Set-Location D:\Projects\OpenSolen\frontend; npm test
  ```
- **Pass:** `0` broken cursive Persian joins from positive `letter-spacing` in `[dir="rtl"]`; logical properties validated across EN/FA layouts.

### QA-06.2 — DOM ZWNJ (`U+200C`) & Arabic `ك`/`ي` FTS5 Recall (`P0`)
- Confirm Zero-Width Non-Joiner (`U+200C`, e.g., `می‌خواهم`) is preserved verbatim in DOM rendering and SQLite storage, and FTS5 search normalizes Arabic `ك`/`ي` to Persian `ک`/`ی` so cross-script queries return exact matches.
- Command:
  ```powershell
  Set-Location D:\Projects\OpenSolen\backend; .\.venv\Scripts\pytest tests/test_memory_engine.py tests/test_sqlite_tuning.py -v
  ```
- **Pass:** `100%` ZWNJ preservation in stored/rendered Persian strings and `100%` FTS5 recall across `ك`/`ک` and `ي`/`ی` variants.

### QA-06.3 — WCAG 2.2 AA (`@axe-core` / `vitest-axe`) Across `light/dark × en/fa` (`P0`)
- Run accessibility linting and `vitest-axe` / `axe-core` WCAG 2.2 AA checks across all 4 matrix states (`light+en`, `dark+en`, `light+fa`, `dark+fa`).
- Command:
  ```powershell
  Set-Location D:\Projects\OpenSolen\frontend; npm run lint:a11y; npm test
  ```
- **Pass:** `0` critical or serious WCAG 2.2 AA violations across all 4 theme/locale combinations.

### QA-06.4 — Base UI Dialog Keyboard Focus Traps & `>= 24x24px` Targets (`P1`)
- Verify `@base-ui/react` dialogs trap `Tab`/`Shift+Tab` inside the active modal, close on `Escape` restoring focus to the trigger, and all interactive controls meet WCAG 2.2 Target Size Minimum (`>= 24x24px` CSS pixels).
- Command:
  ```powershell
  Set-Location D:\Projects\OpenSolen\frontend; npm test
  ```
- **Pass:** `100%` keyboard focus-trap & focus-restore pass rate; `0` primary interactive targets smaller than `24x24px`.

### QA-06.5 — Mermaid & KaTeX Dual-Palette Gate (`P1`)
- Verify Mermaid diagrams and KaTeX math formulas render cleanly in both light and dark palettes (zero unreadable dark-on-dark or light-on-light text, zero raw LaTeX/Mermaid syntax fallback on valid inputs, and clean RTL isolation `dir="ltr"` for math blocks).
- Command:
  ```powershell
  Set-Location D:\Projects\OpenSolen\frontend; npm run build; npm test
  ```
- **Pass:** Mermaid & KaTeX render cleanly in both light/dark themes with readable contrast (`>= 4.5:1` text, `>= 3:1` graphical elements).

## Evidence Output
Write `qa/evidence/<run_id>/QA-06.evidence.json` conforming to the OpenSolen QA Evidence v1.0.0 schema (`skill_id: "QA-06"`, `skill_name: "opensolen-qa-bilingual-rtl-wcag"`, 5 check entries `QA-06.1`..`QA-06.5`).
