import type React from 'react';
import { isTauriDesktopRuntime, openDesktopExternalUrl } from '../api/desktopIpc';

/**
 * Validate and normalize an external URL strictly to `http://` or `https://`.
 */
export function validateSafeExternalUrl(rawUrl: string): string | null {
  if (!rawUrl || typeof rawUrl !== 'string') return null;
  const trimmed = rawUrl.trim();
  if (!trimmed) return null;
  try {
    const parsed = new URL(trimmed);
    const proto = parsed.protocol.toLowerCase();
    if (proto === 'http:' || proto === 'https:') {
      return parsed.href;
    }
  } catch {
    return null;
  }
  return null;
}

/**
 * Open an external `http://` or `https://` URL in the user's default system browser
 * when running inside Tauri WebView2, or in a new tab with `noopener,noreferrer`
 * in web/mobile browsers.
 */
export async function openExternalUrl(rawUrl: string): Promise<boolean> {
  const safeUrl = validateSafeExternalUrl(rawUrl);
  if (!safeUrl) {
    return false;
  }
  if (isTauriDesktopRuntime()) {
    const handled = await openDesktopExternalUrl(safeUrl);
    if (handled) {
      return true;
    }
  }
  if (typeof window !== 'undefined' && typeof window.open === 'function') {
    window.open(safeUrl, '_blank', 'noopener,noreferrer');
    return true;
  }
  return false;
}

/**
 * React click handler for external `<a>` elements so Tauri desktop opens them
 * in the real default browser instead of silently blocking `target="_blank"`.
 */
export function handleExternalLinkClick(
  e: React.MouseEvent<HTMLAnchorElement>,
  rawUrl?: string
): void {
  const safeUrl = validateSafeExternalUrl(rawUrl || '');
  if (!safeUrl) return;
  if (isTauriDesktopRuntime()) {
    e.preventDefault();
    void openExternalUrl(safeUrl);
  }
}
