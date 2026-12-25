"""Task K brand asset and minimal animated launch splash verification tests."""

from __future__ import annotations

import json
import re
from pathlib import Path

from PIL import Image

REPO_ROOT = Path(__file__).resolve().parents[2]
LOADING_HTML = REPO_ROOT / "desktop" / "ui" / "loading.html"
LOADING_CSS = REPO_ROOT / "desktop" / "ui" / "loading.css"
LOADING_JS = REPO_ROOT / "desktop" / "ui" / "loading.js"
TAURI_CONF = REPO_ROOT / "desktop" / "src-tauri" / "tauri.conf.json"


def test_loading_splash_is_minimal_csp_clean_and_hides_fallback_by_default() -> None:
    html = LOADING_HTML.read_text(encoding="utf-8")
    css = LOADING_CSS.read_text(encoding="utf-8")
    js = LOADING_JS.read_text(encoding="utf-8")

    # Strict CSP compliance: zero inline <script> bodies and zero <style> blocks
    assert "<style" not in html.lower()
    inline_scripts = re.findall(r"<script(?![^>]*\bsrc=)[^>]*>", html, flags=re.IGNORECASE)
    assert inline_scripts == [], f"Unexpected inline <script> tag(s): {inline_scripts}"

    # New interlocking S solenoid splash + wordmark
    assert "arc-upper" in html
    assert "arc-lower" in html
    assert '<span class="wordmark">OpenSolen</span>' in html

    # Old technical service-monitor card and port rows are gone
    assert "Starting OpenSolen services..." not in html
    assert "Launching local AI services silently in the background" not in html
    assert ":3001" not in html
    assert ":8080" not in html
    assert "Model Router" not in html

    # Diagnostic fallback is hidden by default and only revealed on error or >10s stall
    assert 'id="diagnostic-fallback"' in html
    assert "hidden" in html
    assert "SLOW_THRESHOLD_MS = 10000" in js
    assert "prefers-reduced-motion: reduce" in css


def test_all_seven_brand_icon_assets_have_exact_rgba_dimensions_and_tauri_conf_matches() -> None:
    png_expectations = {
        REPO_ROOT / "desktop" / "src-tauri" / "icons" / "32x32.png": (32, 32),
        REPO_ROOT / "desktop" / "src-tauri" / "icons" / "128x128.png": (128, 128),
        REPO_ROOT / "desktop" / "src-tauri" / "icons" / "128x128@2x.png": (256, 256),
        REPO_ROOT / "desktop" / "src-tauri" / "icons" / "icon.png": (512, 512),
        REPO_ROOT / "frontend" / "public" / "icons" / "icon-192.png": (192, 192),
        REPO_ROOT / "frontend" / "public" / "icons" / "icon-512.png": (512, 512),
    }

    for path, expected_size in png_expectations.items():
        assert path.exists(), f"Missing icon asset: {path}"
        with Image.open(path) as img:
            assert img.mode == "RGBA", f"{path.name} must be RGBA, got {img.mode}"
            assert img.size == expected_size, f"{path.name} must be {expected_size}, got {img.size}"

    ico_path = REPO_ROOT / "desktop" / "src-tauri" / "icons" / "icon.ico"
    assert ico_path.exists(), f"Missing ICO asset: {ico_path}"
    with Image.open(ico_path) as ico:
        expected_ico_sizes = [(s, s) for s in (16, 24, 32, 48, 64, 128, 256)]
        actual_ico_sizes = sorted(ico.ico.sizes())
        assert actual_ico_sizes == expected_ico_sizes, (
            f"icon.ico must contain all 7 frames {expected_ico_sizes}, got {actual_ico_sizes}"
        )

    conf = json.loads(TAURI_CONF.read_text(encoding="utf-8"))
    conf_icons = conf["bundle"]["icon"]
    for rel_icon in conf_icons:
        resolved = REPO_ROOT / "desktop" / "src-tauri" / rel_icon
        assert resolved.exists(), f"tauri.conf.json icon path missing on disk: {resolved}"

    # Verify desktop/src-tauri/build.rs watches icon changes for Cargo incremental builds
    build_rs = (REPO_ROOT / "desktop" / "src-tauri" / "build.rs").read_text(encoding="utf-8")
    assert 'cargo:rerun-if-changed=icons' in build_rs
    assert 'cargo:rerun-if-changed=icons/icon.ico' in build_rs
    assert 'cargo:rerun-if-changed=icons/icon.png' in build_rs

    # Verify SVG and splash CSS use Atelier Clay Terracotta Orange (and preserve Emerald Pine)
    icon_svg = (REPO_ROOT / "frontend" / "public" / "icons" / "icon.svg").read_text(encoding="utf-8")
    assert "#C86446" in icon_svg
    assert "#E88D6B" in icon_svg
    assert "#FDE4C8" in icon_svg
    css = LOADING_CSS.read_text(encoding="utf-8")
    assert "#C86446" in css
    assert "#E88D6B" in css
    assert "#10B981" in css
