/**
 * Reliable clipboard copy utility for both HTTPS/localhost (navigator.clipboard)
 * and plain HTTP LAN phone access (hidden readonly textarea + execCommand fallback).
 * Never throws; returns true only if the copy actually succeeded.
 */
export async function copyTextToClipboard(text: string): Promise<boolean> {
  if (typeof navigator !== 'undefined' && typeof window !== 'undefined') {
    if (window.isSecureContext && navigator.clipboard?.writeText) {
      try {
        await navigator.clipboard.writeText(text);
        return true;
      } catch {
        // Fall through to legacy execCommand fallback
      }
    }
  }

  if (typeof document === 'undefined' || !document.body) {
    return false;
  }

  let textarea: HTMLTextAreaElement | null = null;
  try {
    textarea = document.createElement('textarea');
    textarea.value = text;
    textarea.setAttribute('readonly', '');
    textarea.style.position = 'fixed';
    textarea.style.top = '-9999px';
    textarea.style.left = '-9999px';
    textarea.style.opacity = '0';
    // Prevent iOS Safari auto-zoom when focusing the off-screen textarea
    textarea.style.fontSize = '16px';

    document.body.appendChild(textarea);
    textarea.focus();
    textarea.select();
    textarea.setSelectionRange(0, text.length);

    if (typeof document.execCommand !== 'function') {
      return false;
    }
    return Boolean(document.execCommand('copy'));
  } catch {
    return false;
  } finally {
    if (textarea && textarea.parentNode) {
      textarea.parentNode.removeChild(textarea);
    }
  }
}
