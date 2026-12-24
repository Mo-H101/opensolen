import { useEffect } from 'react';

export interface GlobalShortcutsOptions {
  enabled?: boolean;
  hasOpenPopoverOrMenu?: () => boolean;
  hasOpenModalOrDrawer: boolean;
  hasOpenArtifact: boolean;
  isGenerating: boolean;
  onToggleCommandPalette: () => void;
  onOpenSettings: () => void;
  onToggleShortcutsModal: () => void;
  onNewChat: () => void;
  onFocusComposer: () => void;
  onCloseTopModalOrDrawer: () => void;
  onCloseArtifact: () => void;
  onStopGenerating: () => void;
}

/**
 * Jumps keyboard focus to the latest assistant reply <article>, if present.
 */
export function focusLatestAssistantReply(): boolean {
  const articles = document.querySelectorAll<HTMLElement>(
    'article[data-latest-assistant="true"]'
  );
  const target = articles.length > 0 ? articles[articles.length - 1] : null;
  if (!target) return false;
  target.focus();
  return true;
}

/**
 * Jumps keyboard focus to the oldest pending ToolApprovalCard heading or Deny
 * button (NEVER the Approve button).
 */
export function focusOldestPendingApproval(): boolean {
  const card = document.querySelector<HTMLElement>('[data-tool-approval-card="true"]');
  if (!card) return false;
  const heading = card.querySelector<HTMLElement>('[data-tool-approval-heading="true"]');
  if (heading) {
    heading.focus();
    return true;
  }
  const denyBtn = card.querySelector<HTMLElement>('[data-tool-approval-deny="true"]');
  if (denyBtn) {
    denyBtn.focus();
    return true;
  }
  return false;
}

/**
 * Global desktop keyboard map (SPEC_03 §4 / M3.4):
 * - Ctrl+K: Command Palette
 * - Ctrl+,: Settings
 * - Ctrl+/: Keyboard Shortcuts Modal
 * - Ctrl+N / Ctrl+Shift+O: New Chat
 * - Alt+L: Jump focus to latest assistant reply
 * - Alt+A: Jump focus to oldest pending ToolApprovalCard heading/Deny (never Approve)
 * - Alt+C: Focus Composer textarea
 * - Layered Esc: Popover/Menu -> Modal/Drawer -> ArtifactPreviewPane -> Abort SSE stream
 */
export function useGlobalShortcuts(options: GlobalShortcutsOptions): void {
  const {
    enabled = true,
    hasOpenPopoverOrMenu,
    hasOpenModalOrDrawer,
    hasOpenArtifact,
    isGenerating,
    onToggleCommandPalette,
    onOpenSettings,
    onToggleShortcutsModal,
    onNewChat,
    onFocusComposer,
    onCloseTopModalOrDrawer,
    onCloseArtifact,
    onStopGenerating,
  } = options;

  useEffect(() => {
    if (!enabled) return;

    const handleKeyDown = (e: KeyboardEvent) => {
      const mod = e.ctrlKey || e.metaKey;
      const key = e.key.toLowerCase();

      // Ctrl/Cmd + K -> Command Palette
      if (mod && !e.altKey && !e.shiftKey && key === 'k') {
        e.preventDefault();
        onToggleCommandPalette();
        return;
      }

      // Ctrl/Cmd + , -> Settings
      if (mod && !e.altKey && !e.shiftKey && e.key === ',') {
        e.preventDefault();
        onOpenSettings();
        return;
      }

      // Ctrl/Cmd + / -> Keyboard Shortcuts Modal
      if (mod && !e.altKey && !e.shiftKey && (e.key === '/' || e.code === 'Slash')) {
        e.preventDefault();
        onToggleShortcutsModal();
        return;
      }

      // Ctrl/Cmd + N -> New Chat (even inside composer textarea, unless a modal/drawer is open)
      if (mod && !e.shiftKey && !e.altKey && key === 'n') {
        if (!hasOpenModalOrDrawer) {
          e.preventDefault();
          e.stopPropagation();
          onNewChat();
        }
        return;
      }

      // Ctrl/Cmd + Shift + O -> New Chat
      if (mod && e.shiftKey && !e.altKey && key === 'o') {
        e.preventDefault();
        onNewChat();
        return;
      }

      // Alt + L -> Latest assistant reply
      if (e.altKey && !mod && !e.shiftKey && key === 'l') {
        e.preventDefault();
        focusLatestAssistantReply();
        return;
      }

      // Alt + A -> Oldest pending ToolApprovalCard heading/Deny (NEVER Approve)
      if (e.altKey && !mod && !e.shiftKey && key === 'a') {
        e.preventDefault();
        focusOldestPendingApproval();
        return;
      }

      // Alt + C -> Focus Composer textarea
      if (e.altKey && !mod && !e.shiftKey && key === 'c') {
        e.preventDefault();
        onFocusComposer();
        return;
      }

      // Layered Escape: Popover/Menu -> Modal/Drawer -> ArtifactPreviewPane -> Abort SSE stream
      if (e.key === 'Escape' && !e.defaultPrevented) {
        const popoverOpen = hasOpenPopoverOrMenu
          ? hasOpenPopoverOrMenu()
          : Boolean(
              document.querySelector(
                '[role="menu"][data-open], [role="listbox"][data-open], [data-base-ui-popover][data-open]'
              )
            );
        if (popoverOpen) {
          return;
        }
        if (hasOpenModalOrDrawer) {
          e.preventDefault();
          onCloseTopModalOrDrawer();
          return;
        }
        if (hasOpenArtifact) {
          e.preventDefault();
          onCloseArtifact();
          return;
        }
        if (isGenerating) {
          e.preventDefault();
          onStopGenerating();
        }
      }
    };

    window.addEventListener('keydown', handleKeyDown, { capture: true });
    return () => window.removeEventListener('keydown', handleKeyDown, { capture: true });
  }, [
    enabled,
    hasOpenPopoverOrMenu,
    hasOpenModalOrDrawer,
    hasOpenArtifact,
    isGenerating,
    onToggleCommandPalette,
    onOpenSettings,
    onToggleShortcutsModal,
    onNewChat,
    onFocusComposer,
    onCloseTopModalOrDrawer,
    onCloseArtifact,
    onStopGenerating,
  ]);
}
