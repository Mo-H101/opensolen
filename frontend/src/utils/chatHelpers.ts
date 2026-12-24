/**
 * M3.3 Chat UX Helpers:
 * - Gap-free pre-streaming loading shimmer predicate (`shouldShowLoadingShimmer`)
 * - Date-grouping helper (`Today`, `Previous 7 days`, `Older`)
 * - Safe universal composer auto-focus guard (`canAutoFocusComposer`)
 * - Persistent unsent drafts & sticky composer preferences
 */

export type ChatStreamStatus = 'idle' | 'submitted' | 'streaming' | 'error';

export interface LoadingShimmerInput {
  status: ChatStreamStatus;
  latestAssistantContent?: string | null;
  latestAssistantReasoning?: string | null;
}

/**
 * Keeps the loading shimmer visible whenever a turn is `submitted` OR `streaming`
 * with zero non-empty text and zero non-empty reasoning content — eliminating
 * the blank gap between HTTP SSE headers and the first token.
 */
export function shouldShowLoadingShimmer({
  status,
  latestAssistantContent,
  latestAssistantReasoning,
}: LoadingShimmerInput): boolean {
  if (status === 'submitted') return true;
  if (status !== 'streaming') return false;
  const hasText = Boolean(latestAssistantContent && latestAssistantContent.trim().length > 0);
  const hasReasoning = Boolean(
    latestAssistantReasoning && latestAssistantReasoning.trim().length > 0
  );
  return !hasText && !hasReasoning;
}

export type DateBucketLabel = 'Today' | 'Yesterday' | 'Previous 7 days' | 'Older';

export function classifyConversationDateBucket(
  iso?: string | null,
  now: Date = new Date()
): DateBucketLabel {
  if (!iso) return 'Today';
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return 'Today';
  const startOfToday = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  if (date >= startOfToday) return 'Today';
  const startOfYesterday = new Date(startOfToday.getTime() - 24 * 60 * 60 * 1000);
  if (date >= startOfYesterday) return 'Yesterday';
  const sevenDaysAgo = new Date(startOfToday.getTime() - 7 * 24 * 60 * 60 * 1000);
  if (date >= sevenDaysAgo) return 'Previous 7 days';
  return 'Older';
}

function getRecencyTimestamp(item: { updatedAtIso?: string | null }): number {
  if (!item.updatedAtIso) return 0;
  const ts = Date.parse(item.updatedAtIso);
  return Number.isNaN(ts) ? 0 : ts;
}

export function sortConversationsByRecency<
  T extends { updatedAtIso?: string | null },
>(items: T[]): T[] {
  return [...items].sort((a, b) => getRecencyTimestamp(b) - getRecencyTimestamp(a));
}

export function groupConversationsByDate<
  T extends { updatedAtIso?: string | null; group?: string },
>(items: T[], now: Date = new Date()): Record<DateBucketLabel, T[]> {
  const buckets: Record<DateBucketLabel, T[]> = {
    Today: [],
    Yesterday: [],
    'Previous 7 days': [],
    Older: [],
  };

  const sorted = sortConversationsByRecency(items);

  for (const item of sorted) {
    let bucket: DateBucketLabel;
    if (item.updatedAtIso) {
      bucket = classifyConversationDateBucket(item.updatedAtIso, now);
    } else if (item.group === 'Yesterday') {
      bucket = 'Yesterday';
    } else if (item.group === 'Previous 7 Days' || item.group === 'Previous 7 days') {
      bucket = 'Previous 7 days';
    } else if (item.group === 'Older') {
      bucket = 'Older';
    } else {
      bucket = 'Today';
    }
    buckets[bucket].push(item);
  }

  return buckets;
}

export interface AutoFocusGuardOptions {
  hasOpenOverlay: boolean;
  hasPendingApproval: boolean;
  activeElement?: Element | null;
  composerElement?: HTMLElement | null;
}

/**
 * Safe universal composer auto-focus guard:
 * NEVER steals focus when a modal/drawer/popover is open, when a ToolApprovalCard
 * is pending or active, or when focus is already inside an open dialog/approval card.
 */
export function canAutoFocusComposer({
  hasOpenOverlay,
  hasPendingApproval,
  activeElement,
  composerElement,
}: AutoFocusGuardOptions): boolean {
  if (hasOpenOverlay || hasPendingApproval) {
    return false;
  }

  if (typeof document !== 'undefined') {
    if (
      document.querySelector('[role="dialog"][aria-modal="true"]') ||
      document.querySelector('[role="alertdialog"]') ||
      document.querySelector('[data-testid="tool-approval-card"]')
    ) {
      return false;
    }
  }

  const focused =
    activeElement !== undefined
      ? activeElement
      : typeof document !== 'undefined'
      ? document.activeElement
      : null;

  if (focused && focused !== composerElement) {
    if (
      focused.closest?.('[role="dialog"]') ||
      focused.closest?.('[aria-modal="true"]') ||
      focused.closest?.('[data-testid="tool-approval-card"]')
    ) {
      return false;
    }
  }

  return true;
}

// ============================================================================
// Persistent Unsent Drafts per Conversation ID (+ New Chat)
// ============================================================================

export const NEW_CHAT_DRAFT_KEY = '__new_chat__';
const DRAFTS_STORAGE_KEY = 'opensolen.composer.drafts.v1';
const MAX_STORED_DRAFTS = 40;

export function draftKeyForConversation(convId: string | null | undefined): string {
  return convId && !convId.startsWith('temp-') ? convId : NEW_CHAT_DRAFT_KEY;
}

export function loadDraftMap(): Record<string, string> {
  try {
    const raw = window.localStorage.getItem(DRAFTS_STORAGE_KEY);
    if (!raw) return {};
    const parsed = JSON.parse(raw);
    if (!parsed || typeof parsed !== 'object') return {};
    return parsed as Record<string, string>;
  } catch {
    return {};
  }
}

export function saveDraftForConversation(convId: string | null | undefined, text: string): void {
  const key = draftKeyForConversation(convId);
  try {
    const current = loadDraftMap();
    if (!text) {
      delete current[key];
    } else {
      current[key] = text;
      const keys = Object.keys(current);
      if (keys.length > MAX_STORED_DRAFTS) {
        delete current[keys[0]];
      }
    }
    window.localStorage.setItem(DRAFTS_STORAGE_KEY, JSON.stringify(current));
  } catch {
    // Ignore storage errors
  }
}

export function getDraftForConversation(convId: string | null | undefined): string {
  const key = draftKeyForConversation(convId);
  const map = loadDraftMap();
  return map[key] || '';
}

export function clearDraftForConversation(convId: string | null | undefined): void {
  saveDraftForConversation(convId, '');
}

// ============================================================================
// Sticky Composer Preferences (Model + Web Search / Deep Research toggle)
// ============================================================================

const COMPOSER_PREFS_KEY = 'opensolen.composer.prefs.v1';

export interface StickyComposerPrefs {
  selectedModelId?: string;
  webSearch?: boolean;
}

export function loadStickyComposerPrefs(): StickyComposerPrefs {
  try {
    const raw = window.localStorage.getItem(COMPOSER_PREFS_KEY);
    if (!raw) return {};
    const parsed = JSON.parse(raw);
    if (!parsed || typeof parsed !== 'object') return {};
    return {
      selectedModelId:
        typeof parsed.selectedModelId === 'string' ? parsed.selectedModelId : undefined,
      webSearch: typeof parsed.webSearch === 'boolean' ? parsed.webSearch : undefined,
    };
  } catch {
    return {};
  }
}

export function saveStickyComposerPrefs(patch: StickyComposerPrefs): void {
  try {
    const prev = loadStickyComposerPrefs();
    const next: StickyComposerPrefs = { ...prev, ...patch };
    window.localStorage.setItem(COMPOSER_PREFS_KEY, JSON.stringify(next));
  } catch {
    // Ignore storage errors
  }
}
