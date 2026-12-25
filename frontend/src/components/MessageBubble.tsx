import React, { useEffect, useId, useState } from 'react';
import { BRAND } from '../config/brand';
import {
  BookMarked,
  Brain,
  Check,
  ChevronLeft,
  ChevronRight,
  Copy,
  FileText,
  Flame,
  ImageOff,
  Loader2,
  Pencil,
  Plus,
  RotateCcw,
  Route,
  Sparkles,
  ThumbsDown,
  ThumbsUp,
  Volume2,
  VolumeX,
  X,
} from 'lucide-react';
import {
  ImageAttachment,
  NotebookSummary,
  ResearchPlanStep,
  ResearchReport,
  ToolApprovalRequest,
  resolveApiUrl,
} from '../api/opensolen';
import {
  DialogBackdrop,
  DialogClose,
  DialogPopup,
  DialogPortal,
  DialogRoot,
} from './ui/Dialog';
import {
  PopoverPopup,
  PopoverPortal,
  PopoverPositioner,
  PopoverRoot,
  PopoverTrigger,
} from './ui/Popover';
import { MODE_LABELS, UIMessage } from '../types/chat';
import { shouldShowLoadingShimmer, type ChatStreamStatus } from '../utils/chatHelpers';
import { AgentPlanCard } from './AgentPlanCard';
import type { ArtifactPayload } from './ArtifactPreviewPane';
import { MarkdownMessage } from './MarkdownMessage';
import { ReasoningBlock } from './ReasoningBlock';
import { ResearchPlanCard } from './ResearchPlanCard';
import { ResearchProgressCard } from './ResearchProgressCard';
import { SourceCitationsPills } from './SourceCitationsPills';
import { ToolActivityPills } from './ToolActivityPills';
import { ToolApprovalCard } from './ToolApprovalCard';
import { OpenSolenLogo } from './OpenSolenLogo';

interface MessageBubbleProps {
  msg: UIMessage;
  idx: number;
  isDark: boolean;
  isGenerating: boolean;
  isLastStreaming: boolean;
  isLatestAssistant?: boolean;
  streamStatus?: ChatStreamStatus;
  agentMode: boolean;
  deepThink: boolean;
  pendingApproval: ToolApprovalRequest | null;
  copiedMsgId: string | null;
  editingMsgId: string | null;
  editingMsgDraft: string;
  onEditingDraftChange: (val: string) => void;
  onStartEdit: (msg: UIMessage) => void;
  onCancelEdit: () => void;
  onSubmitEdit: (idx: number) => void;
  onCopy: (msgId: string, content: string) => void;
  onRegenerate: (idx: number) => void;
  onContinue?: (msg: UIMessage) => void;
  onFeedback: (msgId: string, type: 'up' | 'down') => void;
  onApprovalDecision: (approvalId: string, approved: boolean) => Promise<void>;
  onPreviewArtifact?: (artifact: ArtifactPayload) => void;
  onStartResearch?: (payload: {
    planId: string;
    messageId?: number;
    steps: ResearchPlanStep[];
    additionalInstructions: string;
    depthTier: 'focused' | 'comprehensive' | 'exhaustive';
  }) => void;
  onOpenResearchReport?: (report: ResearchReport) => void;
  onOpenInSideBrowser?: (url: string, title?: string) => void;
  isSpeaking?: boolean;
  isLoadingSpeech?: boolean;
  ttsSupported?: boolean;
  onToggleSpeak?: (msgId: string, content: string) => void;
  onSwitchBranch?: (messageId: number) => void;
  notebooks?: NotebookSummary[];
  onSaveResearchToNotebook?: (payload: {
    title: string;
    content: string;
    notebook_id?: number | null;
    new_notebook_name?: string | null;
  }) => Promise<void>;
  onForgetMemory?: (id: string, kind: 'fact' | 'directive') => Promise<void> | void;
  onSuppressMemory?: (id: string) => Promise<void> | void;
  onApproveDirective?: (id: string) => Promise<void> | void;
  onDismissDirective?: (id: string) => Promise<void> | void;
}

export const MessageBubble: React.FC<MessageBubbleProps> = ({
  msg,
  idx,
  isDark,
  isGenerating,
  isLastStreaming,
  isLatestAssistant = false,
  streamStatus,
  agentMode,
  deepThink,
  pendingApproval,
  copiedMsgId,
  editingMsgId,
  editingMsgDraft,
  onEditingDraftChange,
  onStartEdit,
  onCancelEdit,
  onSubmitEdit,
  onCopy,
  onRegenerate,
  onContinue,
  onFeedback,
  onApprovalDecision,
  onPreviewArtifact,
  onStartResearch,
  onOpenResearchReport,
  onOpenInSideBrowser,
  isSpeaking = false,
  isLoadingSpeech = false,
  ttsSupported = false,
  onToggleSpeak,
  onSwitchBranch,
  notebooks = [],
  onSaveResearchToNotebook,
  onForgetMemory,
  onSuppressMemory,
  onApproveDirective,
  onDismissDirective,
}) => {
  const isUser = msg.role === 'user';
  const headingId = useId();
  const [lightboxImage, setLightboxImage] = useState<ImageAttachment | null>(null);
  const [failedImageIds, setFailedImageIds] = useState<Record<string, boolean>>({});

  const closeLightbox = () => {
    setLightboxImage(null);
    if (typeof document !== 'undefined') {
      document.body.classList.remove('overflow-hidden', 'backdrop-blur-sm');
    }
  };

  useEffect(() => {
    if (!lightboxImage) return;
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.preventDefault();
        closeLightbox();
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [lightboxImage]);
  const [showSaveNbPicker, setShowSaveNbPicker] = useState(false);
  const [newNotebookName, setNewNotebookName] = useState('');
  const [savingToNotebook, setSavingToNotebook] = useState(false);
  const [elapsedSeconds, setElapsedSeconds] = useState(0);

  useEffect(() => {
    if (!isLastStreaming) {
      setElapsedSeconds(0);
      return;
    }
    const startedAt = Date.now();
    setElapsedSeconds(0);
    const timerId = window.setInterval(() => {
      setElapsedSeconds(Math.max(1, Math.floor((Date.now() - startedAt) / 1000)));
    }, 1000);
    return () => window.clearInterval(timerId);
  }, [isLastStreaming, msg.id]);

  const branchCount = msg.branchCount ?? 1;
  const branchIndex = msg.branchIndex ?? 1;
  const siblingIds = msg.siblingIds ?? [];
  const showBranchSwitcher = branchCount > 1 && siblingIds.length === branchCount && Boolean(onSwitchBranch);

  const handleStepBranch = (delta: -1 | 1) => {
    if (!onSwitchBranch || isGenerating) return;
    const nextIdx = branchIndex - 1 + delta;
    if (nextIdx < 0 || nextIdx >= siblingIds.length) return;
    onSwitchBranch(siblingIds[nextIdx]);
  };

  const renderBranchSwitcher = () => {
    if (!showBranchSwitcher) return null;
    return (
      <div
        role="group"
        aria-label="Message versions"
        className={`inline-flex items-center gap-0.5 px-1.5 py-0.5 rounded-lg border text-[11px] font-mono select-none ${
          isDark
            ? 'bg-white/[0.04] border-white/[0.09] text-zinc-300'
            : 'bg-slate-100 border-slate-200 text-slate-700'
        }`}
      >
        <button
          type="button"
          disabled={isGenerating || branchIndex <= 1}
          onClick={() => handleStepBranch(-1)}
          className="p-0.5 rounded hover:bg-white/10 disabled:opacity-35 transition-opacity"
          title="Previous branch"
          aria-label="Previous branch"
        >
          <ChevronLeft className="w-3 h-3 rtl:-scale-x-100" />
        </button>
        <span
          aria-live="polite"
          aria-label={`${branchIndex} of ${branchCount}`}
          className="px-1 text-[10px] tabular-nums"
        >
          {branchIndex} / {branchCount}
        </span>
        <button
          type="button"
          disabled={isGenerating || branchIndex >= branchCount}
          onClick={() => handleStepBranch(1)}
          className="p-0.5 rounded hover:bg-white/10 disabled:opacity-35 transition-opacity"
          title="Next branch"
          aria-label="Next branch"
        >
          <ChevronRight className="w-3 h-3 rtl:-scale-x-100" />
        </button>
      </div>
    );
  };

  const extractReportTitle = (markdown: string): string => {
    const match = markdown.match(/^#\s+(.+)$/m);
    return (match ? match[1] : 'Deep Research Report').trim().slice(0, 120);
  };

  const handleSaveResearch = async (notebookId?: number | null) => {
    if (!onSaveResearchToNotebook || savingToNotebook) return;
    const trimmedNewName = newNotebookName.trim();
    if (notebookId == null && !trimmedNewName) return;
    setSavingToNotebook(true);
    try {
      await onSaveResearchToNotebook({
        title: extractReportTitle(msg.content),
        content: msg.content,
        notebook_id: notebookId ?? null,
        new_notebook_name: notebookId == null ? trimmedNewName : null,
      });
      setShowSaveNbPicker(false);
      setNewNotebookName('');
    } finally {
      setSavingToNotebook(false);
    }
  };



  return (
    <article
      aria-labelledby={headingId}
      aria-busy={isLastStreaming ? true : undefined}
      tabIndex={isLatestAssistant ? -1 : undefined}
      data-latest-assistant={isLatestAssistant ? 'true' : undefined}
      className={`group opensolen-message-enter flex outline-none focus-visible:ring-2 focus-visible:ring-[var(--focus-ring)] rounded-2xl ${
        isUser ? 'justify-end' : 'justify-start'
      }`}
    >
      {isUser ? (
        <div
          className={
            editingMsgId === msg.id
              ? 'w-full max-w-[min(640px,85%)] ms-auto flex flex-col items-end'
              : 'ms-auto max-w-[82%] flex flex-col items-end'
          }
        >
          <h2 id={headingId} className="sr-only">
            You
          </h2>
          {editingMsgId === msg.id ? (
            <div
              data-testid="edit-message-container"
              className={`w-full max-w-[min(640px,85%)] ms-auto rounded-2xl border p-3 space-y-2.5 ${
                isDark
                  ? 'bg-[#16161D] border-indigo-500/40'
                  : 'bg-white border-indigo-300 shadow-sm'
              }`}
            >
              <textarea
                dir="auto"
                aria-label="Edit message"
                rows={4}
                value={editingMsgDraft}
                onChange={(e) => onEditingDraftChange(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) {
                    e.preventDefault();
                    onSubmitEdit(idx);
                  }
                  if (e.key === 'Escape') {
                    onCancelEdit();
                  }
                }}
                className={`min-h-[96px] w-full resize-y bg-transparent text-[14px] leading-relaxed outline-none ${
                  isDark ? 'text-zinc-100' : 'text-slate-900'
                }`}
              />
              <div className="flex items-center justify-end gap-2">
                <button
                  type="button"
                  onClick={onCancelEdit}
                  className={`px-3 py-1 rounded-lg text-xs font-medium transition-colors ${
                    isDark
                      ? 'text-zinc-400 hover:text-white hover:bg-white/[0.06]'
                      : 'text-slate-600 hover:text-slate-900 hover:bg-slate-100'
                  }`}
                >
                  Cancel
                </button>
                <button
                  type="button"
                  disabled={!editingMsgDraft.trim() || isGenerating}
                  onClick={() => onSubmitEdit(idx)}
                  className="px-3 py-1 rounded-lg text-xs font-medium bg-gradient-to-tr from-blue-600 via-indigo-500 to-purple-500 text-white hover:brightness-110 disabled:opacity-50"
                >
                  Save &amp; Resend
                </button>
              </div>
            </div>
          ) : (
            <>
              {msg.images && msg.images.length > 0 && (
                <div className="flex flex-wrap justify-end gap-2 mb-2">
                  {msg.images.map((img) => {
                    const src = img.previewUrl || resolveApiUrl(img.url);
                    const failed = Boolean(failedImageIds[img.file_id]);
                    if (failed) {
                      return (
                        <div
                          key={img.file_id}
                          className={`inline-flex items-center gap-1.5 px-3 py-2 rounded-xl border text-xs ${
                            isDark
                              ? 'bg-[#14141A] border-white/[0.1] text-zinc-400'
                              : 'bg-slate-100 border-slate-200 text-slate-500'
                          }`}
                          title={`${img.filename} is expired or unavailable`}
                        >
                          <ImageOff className="w-3.5 h-3.5 opacity-70 shrink-0" />
                          <span>Image expired or unavailable</span>
                        </div>
                      );
                    }
                    return (
                      <button
                        key={img.file_id}
                        type="button"
                        onClick={() => setLightboxImage(img)}
                        className={`group/img relative overflow-hidden rounded-xl border transition-transform hover:scale-[1.02] focus:outline-none focus:ring-2 focus:ring-indigo-400 ${
                          isDark
                            ? 'border-white/[0.12] bg-[#14141A]'
                            : 'border-slate-200 bg-white shadow-sm'
                        }`}
                        title={`Click to expand ${img.filename}`}
                      >
                        <img
                          src={src}
                          alt={img.filename}
                          className="max-h-40 max-w-[200px] object-cover block"
                          loading="lazy"
                          onError={() =>
                            setFailedImageIds((prev) => ({
                              ...prev,
                              [img.file_id]: true,
                            }))
                          }
                        />
                      </button>
                    );
                  })}
                </div>
              )}
              {msg.attachedFiles && msg.attachedFiles.length > 0 && (
                <div className="flex flex-wrap justify-end gap-1.5 mb-2">
                  {msg.attachedFiles.map((file) => (
                    <div
                      key={file.source_id || file.file_id || file.filename}
                      data-testid="user-attached-file-card"
                      className={`inline-flex items-center gap-2 px-3 py-2 rounded-xl border text-xs ${
                        isDark
                          ? 'bg-[#18181F] border-white/[0.12] text-zinc-100'
                          : 'bg-white border-slate-200/90 text-slate-800 shadow-sm'
                      }`}
                      title={file.filename}
                    >
                      <FileText className="w-4 h-4 text-[var(--accent-text)] shrink-0" />
                      <span className="font-medium max-w-[240px] truncate">
                        {file.filename}
                      </span>
                    </div>
                  ))}
                </div>
              )}
              {msg.content && (
                <div
                  dir="auto"
                  className="px-4 py-2.5 rounded-2xl text-[var(--prose-font-size,15px)] leading-[1.6] whitespace-pre-wrap border border-[var(--user-bubble-border)] bg-[var(--user-bubble-bg)] text-[var(--text-primary)]"
                >
                  {msg.content}
                </div>
              )}
              {msg.capturedMemories && (msg.capturedMemories.captured_facts.length > 0 || msg.capturedMemories.pending_directives.length > 0) && (
                <div
                  data-testid="memory-captured-pill"
                  className="flex flex-wrap items-center justify-end gap-1.5 mt-1.5"
                >
                  {msg.capturedMemories.captured_facts.map((fact) => (
                    <span
                      key={fact.id}
                      className={`inline-flex items-center gap-1.5 px-2 py-0.5 rounded-full text-[11px] border ${
                        isDark
                          ? 'bg-indigo-500/10 border-indigo-500/25 text-indigo-300'
                          : 'bg-indigo-50 border-indigo-200 text-indigo-700'
                      }`}
                    >
                      <Brain className="w-3 h-3" />
                      <span>Memory +1</span>
                      {onForgetMemory && (
                        <button
                          type="button"
                          onClick={() => void onForgetMemory(fact.id, 'fact')}
                          className="underline hover:opacity-80 font-medium"
                        >
                          Undo
                        </button>
                      )}
                    </span>
                  ))}
                  {msg.capturedMemories.pending_directives.map((dir) => (
                    <span
                      key={dir.id}
                      className={`inline-flex items-center gap-1.5 px-2 py-0.5 rounded-full text-[11px] border ${
                        isDark
                          ? 'bg-amber-500/10 border-amber-500/25 text-amber-300'
                          : 'bg-amber-50 border-amber-200 text-amber-800'
                      }`}
                    >
                      <Sparkles className="w-3 h-3" />
                      <span>Style suggestion +1</span>
                      {onApproveDirective && (
                        <button
                          type="button"
                          onClick={() => void onApproveDirective(dir.id)}
                          className="underline hover:opacity-80 font-medium text-emerald-400"
                        >
                          Approve
                        </button>
                      )}
                      {onDismissDirective && (
                        <button
                          type="button"
                          onClick={() => void onDismissDirective(dir.id)}
                          className="underline hover:opacity-80"
                        >
                          Dismiss
                        </button>
                      )}
                    </span>
                  ))}
                </div>
              )}
              <div className="flex items-center justify-end gap-1.5 mt-1">
                {renderBranchSwitcher()}
                <div className="flex items-center gap-0.5 opacity-100 md:opacity-0 md:group-hover:opacity-100 md:focus-within:opacity-100 transition-opacity">
                  <button
                    type="button"
                    onClick={() => onCopy(msg.id, msg.content)}
                    className={`p-1.5 rounded-md transition-colors ${
                      isDark
                        ? 'text-zinc-500 hover:text-white hover:bg-white/[0.06]'
                        : 'text-slate-400 hover:text-slate-900 hover:bg-slate-200/70'
                    }`}
                    aria-label="Copy message"
                    title="Copy message"
                  >
                    {copiedMsgId === msg.id ? (
                      <Check className="w-3 h-3 text-emerald-400" />
                    ) : (
                      <Copy className="w-3 h-3" />
                    )}
                  </button>
                  {!isGenerating && msg.dbId != null && (
                    <button
                      type="button"
                      onClick={() => onStartEdit(msg)}
                      className={`p-1.5 rounded-md transition-colors ${
                        isDark
                          ? 'text-zinc-500 hover:text-white hover:bg-white/[0.06]'
                          : 'text-slate-400 hover:text-slate-900 hover:bg-slate-200/70'
                      }`}
                      aria-label="Edit and resend"
                      title="Edit & resend"
                    >
                      <Pencil className="w-3 h-3" />
                    </button>
                  )}
                </div>
                <span
                  className={`text-[11px] ${
                    isDark ? 'text-zinc-500' : 'text-slate-400'
                  }`}
                >
                  {msg.timestamp}
                </span>
              </div>
            </>
          )}
        </div>
      ) : (
        <div className="flex items-start gap-3.5 w-full">
          <div className="mt-0.5 w-7 h-7 rounded-xl flex items-center justify-center shrink-0 border border-[var(--border-subtle)] bg-[var(--bg-l1)]">
            <OpenSolenLogo
              size={18}
              variant="color"
              isThinking={isLastStreaming}
              idPrefix={`msg-${msg.id}`}
            />
          </div>

          <div className="flex-1 min-w-0">
            <div className="flex items-center flex-wrap gap-2 mb-1.5">
              <h2 id={headingId} className="text-xs font-semibold tracking-tight">{BRAND.display_name}</h2>
              {msg.mode && (
                <span
                  className={`inline-flex items-center gap-1 text-[10px] font-medium px-2 py-0.5 rounded-full border ${
                    isDark
                      ? 'bg-sky-500/10 border-sky-500/20 text-sky-300'
                      : 'bg-sky-50 border-sky-200 text-sky-700'
                  }`}
                  title={
                    msg.autoMode
                      ? `Auto-adapted to ${MODE_LABELS[msg.mode] || msg.mode}`
                      : `Pinned mode: ${MODE_LABELS[msg.mode] || msg.mode}`
                  }
                >
                  <Sparkles className="w-2.5 h-2.5" />
                  <span>
                    {msg.autoMode ? 'Auto · ' : ''}
                    {MODE_LABELS[msg.mode] || msg.mode}
                  </span>
                </span>
              )}
              {msg.escalated && (
                <span
                  className={`inline-flex items-center gap-1 text-[10px] font-medium px-2 py-0.5 rounded-full border ${
                    isDark
                      ? 'bg-amber-500/10 border-amber-500/25 text-amber-300'
                      : 'bg-amber-50 border-amber-200 text-amber-700'
                  }`}
                  title="Escalated to Heavy model tier"
                >
                  <Flame className="w-2.5 h-2.5" />
                  <span>Heavy</span>
                </span>
              )}
              {msg.routedVia && (
                <span
                  className={`inline-flex items-center gap-1 text-[10px] font-mono px-2 py-0.5 rounded-full border ${
                    isDark
                      ? 'bg-indigo-500/10 border-indigo-500/20 text-indigo-300'
                      : 'bg-indigo-50 border-indigo-200 text-indigo-700'
                  }`}
                  title={`Routed via ${msg.routedVia}`}
                >
                  <Route className="w-2.5 h-2.5" />
                  <span className="max-w-[240px] truncate">{msg.routedVia}</span>
                </span>
              )}
              <span
                className={`text-[11px] ${
                  isDark ? 'text-zinc-500' : 'text-slate-400'
                }`}
              >
                {msg.timestamp}
              </span>
            </div>

            {!msg.researchPlan && !msg.researchReport && (
              <ResearchProgressCard progress={msg.researchProgress} isDark={isDark} />
            )}

            {msg.researchPlan && !msg.researchReport && onStartResearch && (
              <ResearchPlanCard
                plan={msg.researchPlan}
                messageDbId={msg.dbId}
                progress={msg.researchProgress}
                isGenerating={isGenerating}
                onStartResearch={onStartResearch}
              />
            )}

            <AgentPlanCard steps={msg.planSteps} isDark={isDark} />

            <ToolActivityPills activities={msg.toolActivities} isDark={isDark} />

            {isLastStreaming && pendingApproval && (
              <ToolApprovalCard
                approval={pendingApproval}
                isDark={isDark}
                onDecision={onApprovalDecision}
              />
            )}

            <ReasoningBlock
              reasoning={msg.reasoning}
              isDark={isDark}
              isStreaming={isLastStreaming}
              hasFinalAnswer={Boolean(msg.content && msg.content.trim().length > 0)}
            />

            {msg.autoWebSearched && (
              <div
                data-testid="auto-web-search-chip"
                className="mb-2 inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-[11px] font-medium border border-[var(--border-subtle)] bg-[var(--bg-l1)] text-[var(--text-secondary)]"
              >
                <Sparkles className="w-3 h-3 text-[var(--accent-text)] shrink-0" />
                <span>Searched the web</span>
              </div>
            )}

            {msg.researchReport ? (
              <div className="space-y-3">
                <p className="text-[var(--text-primary)] text-[var(--prose-font-size,15px)] leading-[1.68]">
                  {msg.researchReport.summary ||
                    msg.content ||
                    "I've completed your research. Feel free to ask follow-up questions or request changes."}
                </p>
                <div
                  data-testid="research-report-card"
                  className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-l2)] px-4 py-3.5 flex items-center justify-between gap-3 hover:border-[var(--border-interactive)] transition-colors"
                >
                  <div className="flex items-center gap-3 min-w-0">
                    <div className="w-10 h-10 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-l1)] flex items-center justify-center shrink-0">
                      <FileText className="w-5 h-5 text-[var(--accent-text)]" />
                    </div>
                    <div className="min-w-0 text-start">
                      <div className="text-sm font-semibold text-[var(--text-primary)] truncate">
                        {msg.researchReport.title}
                      </div>
                      <div className="text-xs text-[var(--text-secondary)] mt-0.5">
                        {msg.timestamp} · {msg.researchReport.used_sources?.length ?? 0} sources used
                        {(msg.researchReport.total_scanned ?? 0) > (msg.researchReport.used_sources?.length ?? 0) && (
                          <> · {msg.researchReport.total_scanned} scanned</>
                        )}
                      </div>
                    </div>
                  </div>
                  {onOpenResearchReport && (
                    <button
                      type="button"
                      data-testid="open-research-report-btn"
                      onClick={() => onOpenResearchReport(msg.researchReport!)}
                      className="px-4 py-1.5 rounded-full text-xs font-semibold bg-[var(--accent-fill)] text-[var(--accent-fill-text)] hover:brightness-110 transition-all shrink-0"
                    >
                      Open
                    </button>
                  )}
                </div>
                <SourceCitationsPills
                  sources={msg.sources}
                  webSources={msg.webSources || msg.researchReport.used_sources}
                  isDark={isDark}
                  onOpenInSideBrowser={onOpenInSideBrowser}
                />
              </div>
            ) : msg.researchPlan ? null : shouldShowLoadingShimmer({
              status: streamStatus ?? (isLastStreaming ? 'streaming' : 'idle'),
              latestAssistantContent: msg.content,
              latestAssistantReasoning: msg.reasoning,
            }) ? (
              <div
                data-testid="loading-shimmer"
                className="pt-1 flex items-center gap-2 text-xs font-medium text-[var(--accent-text)]"
              >
                <Loader2
                  data-testid="turn-activity-spinner"
                  aria-hidden="true"
                  className="w-3.5 h-3.5 animate-spin text-[var(--accent-text)] shrink-0"
                />
                <span className="opensolen-shimmer-text">
                  {pendingApproval
                    ? 'Waiting for your approval…'
                    : msg.statusLabel
                    ? msg.statusLabel
                    : msg.toolActivities?.some((t) => t.status === 'running')
                    ? 'Running tool…'
                    : msg.planSteps?.some((s) => s.status === 'in_progress')
                    ? 'Executing plan…'
                    : agentMode
                    ? 'Planning…'
                    : deepThink
                    ? 'Reasoning deeply…'
                    : 'Thinking…'}
                </span>
                <span
                  data-testid="turn-elapsed-timer"
                  className="text-[11px] font-mono tabular-nums text-[var(--text-muted)]"
                >
                  {elapsedSeconds}s
                </span>
              </div>
            ) : (
              <div className="text-[var(--text-primary)] text-[var(--prose-font-size,15px)] leading-[1.68]">
                {msg.content && (
                  <MarkdownMessage
                    content={msg.content}
                    isDark={isDark}
                    isStreaming={isLastStreaming}
                    onPreviewArtifact={onPreviewArtifact}
                    hasAttachedImages={Boolean(msg.images && msg.images.length > 0)}
                  />
                )}
                {isLastStreaming && (
                  <div
                    data-testid="streaming-activity-indicator"
                    className="mt-2 flex items-center gap-2 text-xs font-medium text-[var(--accent-text)]"
                  >
                    <Loader2
                      data-testid="turn-activity-spinner"
                      aria-hidden="true"
                      className="w-3.5 h-3.5 animate-spin text-[var(--accent-text)] shrink-0"
                    />
                    <span>{msg.statusLabel || 'Generating…'}</span>
                    <span
                      data-testid="turn-elapsed-timer"
                      className="text-[11px] font-mono tabular-nums text-[var(--text-muted)]"
                    >
                      {elapsedSeconds}s
                    </span>
                  </div>
                )}
                {msg.modelSwitched && !isLastStreaming && (
                  <div
                    data-testid="model-switch-note"
                    className="mt-2 inline-flex items-center gap-1.5 text-[11px] text-[var(--text-muted)]"
                  >
                    <Route className="w-3 h-3 text-[var(--accent-text)] shrink-0" />
                    <span>Switched model to continue</span>
                  </div>
                )}
                {!isLastStreaming && msg.incomplete && (
                  <div
                    data-testid="incomplete-recovery-banner"
                    className="mt-3 flex flex-wrap items-center justify-between gap-2.5 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-l1)] px-3.5 py-2.5 text-xs"
                  >
                    <span className="text-[var(--text-secondary)]">
                      {msg.incompleteReason === 'rate_limit'
                        ? 'Paused — model rate limit reached. Your progress above was saved.'
                        : 'Paused before completion. Your progress above was saved.'}
                    </span>
                    {onContinue && (
                      <button
                        type="button"
                        disabled={isGenerating}
                        onClick={() => onContinue(msg)}
                        data-testid="continue-generation-btn"
                        className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold bg-[var(--accent-fill)] text-[var(--accent-fill-text)] hover:brightness-110 transition-all disabled:opacity-50"
                      >
                        <span>Continue</span>
                      </button>
                    )}
                  </div>
                )}
                {msg.memoryUpdates && msg.memoryUpdates.length > 0 && (
                  <div
                    data-testid="memory-updated-strip"
                    className="mt-2.5 flex flex-wrap items-center gap-1.5"
                  >
                    {msg.memoryUpdates.map((mem, memIdx) => (
                      <span
                        key={`${mem.title}-${memIdx}`}
                        className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-l1)] text-[11px] text-[var(--text-secondary)]"
                        title={mem.summary}
                      >
                        <Sparkles className="w-3 h-3 text-[var(--accent-text)] shrink-0" />
                        <span>Remembered: {mem.title}</span>
                      </span>
                    ))}
                  </div>
                )}
                {msg.images && msg.images.length > 0 && (
                  <div className="flex flex-wrap gap-2.5 mt-3">
                    {msg.images.map((img) => {
                      const src = img.previewUrl || resolveApiUrl(img.url);
                      const failed = Boolean(failedImageIds[img.file_id]);
                      if (failed) {
                        return (
                          <div
                            key={img.file_id}
                            className={`inline-flex items-center gap-1.5 px-3 py-2 rounded-xl border text-xs ${
                              isDark
                                ? 'bg-[#14141A] border-white/[0.1] text-zinc-400'
                                : 'bg-slate-100 border-slate-200 text-slate-500'
                            }`}
                            title={`${img.filename} is expired or unavailable`}
                          >
                            <ImageOff className="w-3.5 h-3.5 opacity-70 shrink-0" />
                            <span>Image expired or unavailable</span>
                          </div>
                        );
                      }
                      return (
                        <button
                          key={img.file_id}
                          type="button"
                          onClick={() => setLightboxImage(img)}
                          className={`group/img relative overflow-hidden rounded-xl border transition-transform hover:scale-[1.01] focus:outline-none focus:ring-2 focus:ring-indigo-400 ${
                            isDark
                              ? 'border-white/[0.12] bg-[#14141A]'
                              : 'border-slate-200 bg-white shadow-sm'
                          }`}
                          title={`Click to expand ${img.filename}`}
                        >
                          <img
                            src={src}
                            alt={img.filename}
                            className="max-h-72 max-w-full sm:max-w-[360px] object-contain block"
                            loading="lazy"
                            onError={() =>
                              setFailedImageIds((prev) => ({
                                ...prev,
                                [img.file_id]: true,
                              }))
                            }
                          />
                        </button>
                      );
                    })}
                  </div>
                )}
                <SourceCitationsPills
                  sources={msg.sources}
                  webSources={msg.webSources}
                  isDark={isDark}
                  onOpenInSideBrowser={onOpenInSideBrowser}
                />
              </div>
            )}

            {!isLastStreaming && msg.content && (
              <div className="relative flex items-center flex-wrap gap-1.5 mt-3">
                {renderBranchSwitcher()}
                {(msg.isDeepResearch || msg.researchProgress?.stage === 'complete') &&
                  onSaveResearchToNotebook && (
                    <PopoverRoot
                      modal={false}
                      open={showSaveNbPicker}
                      onOpenChange={setShowSaveNbPicker}
                    >
                      <PopoverTrigger className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg text-[11px] font-medium border border-[var(--border-subtle)] bg-[var(--accent-tint)] text-[var(--accent-text)] hover:bg-[var(--bg-l3)] transition-colors">
                        <BookMarked className="w-3 h-3" />
                        <span>Save to Notebook</span>
                      </PopoverTrigger>
                      <PopoverPortal>
                        <PopoverPositioner side="top" align="start">
                          <PopoverPopup className="w-64 space-y-2">
                            <div className="text-[10px] uppercase tracking-wider font-semibold text-[var(--text-muted)]">
                              Save Report to Notebook
                            </div>
                            {notebooks.length > 0 && (
                              <div className="max-h-32 overflow-y-auto space-y-1">
                                {notebooks.map((nb) => (
                                  <button
                                    key={nb.id}
                                    type="button"
                                    disabled={savingToNotebook}
                                    onClick={() => void handleSaveResearch(nb.id)}
                                    className="w-full text-start px-2 py-1.5 rounded-lg text-xs truncate text-[var(--text-primary)] hover:bg-[var(--bg-l3)] transition-colors"
                                  >
                                    {nb.name}
                                  </button>
                                ))}
                              </div>
                            )}
                            <div className="flex items-center gap-1 pt-1 border-t border-[var(--border-subtle)]">
                              <input
                                type="text"
                                value={newNotebookName}
                                onChange={(e) => setNewNotebookName(e.target.value)}
                                placeholder="New notebook name..."
                                className="flex-1 min-w-0 px-2 py-1 rounded-lg text-xs border border-[var(--border-subtle)] bg-[var(--bg-l3)] text-[var(--text-primary)] placeholder:text-[var(--text-muted)] outline-none focus:border-[var(--focus-ring)]"
                              />
                              <button
                                type="button"
                                disabled={savingToNotebook || !newNotebookName.trim()}
                                onClick={() => void handleSaveResearch(null)}
                                className="p-1.5 rounded-lg bg-[var(--accent-fill)] text-[var(--accent-fill-text)] hover:brightness-110 disabled:opacity-40"
                                title="Create notebook & save"
                                aria-label="Create notebook and save"
                              >
                                {savingToNotebook ? (
                                  <Loader2 className="w-3 h-3 animate-spin" />
                                ) : (
                                  <Plus className="w-3 h-3" />
                                )}
                              </button>
                            </div>
                          </PopoverPopup>
                        </PopoverPositioner>
                      </PopoverPortal>
                    </PopoverRoot>
                  )}
                <div className={`flex items-center gap-1 transition-opacity ${isSpeaking || isLoadingSpeech || isLatestAssistant ? 'opacity-100' : 'opacity-100 md:opacity-0 md:group-hover:opacity-100 md:focus-within:opacity-100'}`}>
                <button
                  type="button"
                  onClick={() => onCopy(msg.id, msg.content)}
                  className={`p-1.5 rounded-lg transition-colors ${
                    isDark
                      ? 'text-zinc-400 hover:text-white hover:bg-white/[0.06]'
                      : 'text-slate-400 hover:text-slate-900 hover:bg-slate-200/60'
                  }`}
                  aria-label="Copy response"
                  title="Copy response"
                >
                  {copiedMsgId === msg.id ? (
                    <Check className="w-3.5 h-3.5 text-emerald-400" />
                  ) : (
                    <Copy className="w-3.5 h-3.5" />
                  )}
                </button>

                {ttsSupported && onToggleSpeak && (
                  <button
                    type="button"
                    onClick={() => onToggleSpeak(msg.id, msg.content)}
                    className={`p-1.5 rounded-lg transition-colors ${
                      isSpeaking || isLoadingSpeech
                        ? 'text-indigo-400 bg-indigo-500/15'
                        : isDark
                        ? 'text-zinc-400 hover:text-white hover:bg-white/[0.06]'
                        : 'text-slate-400 hover:text-slate-900 hover:bg-slate-200/60'
                    }`}
                    title={
                      isLoadingSpeech
                        ? 'Synthesizing speech… (click to cancel)'
                        : isSpeaking
                        ? 'Stop speaking'
                        : 'Read aloud'
                    }
                    aria-label={
                      isLoadingSpeech
                        ? 'Synthesizing speech'
                        : isSpeaking
                        ? 'Stop speaking'
                        : 'Read aloud'
                    }
                  >
                    {isLoadingSpeech ? (
                      <Loader2 className="w-3.5 h-3.5 animate-spin" />
                    ) : isSpeaking ? (
                      <VolumeX className="w-3.5 h-3.5" />
                    ) : (
                      <Volume2 className="w-3.5 h-3.5 rtl:-scale-x-100" />
                    )}
                  </button>
                )}

                <button
                  type="button"
                  onClick={() => onRegenerate(idx)}
                  className={`p-1.5 rounded-lg transition-colors ${
                    isDark
                      ? 'text-zinc-400 hover:text-white hover:bg-white/[0.06]'
                      : 'text-slate-400 hover:text-slate-900 hover:bg-slate-200/60'
                  }`}
                  aria-label="Regenerate response"
                  title="Regenerate"
                >
                  <RotateCcw className="w-3.5 h-3.5" />
                </button>

                <button
                  type="button"
                  onClick={() => onFeedback(msg.id, 'up')}
                  className={`p-1.5 rounded-lg transition-colors ${
                    msg.feedback === 'up'
                      ? 'text-emerald-400 bg-emerald-500/10'
                      : isDark
                      ? 'text-zinc-400 hover:text-white hover:bg-white/[0.06]'
                      : 'text-slate-400 hover:text-slate-900 hover:bg-slate-200/60'
                  }`}
                  aria-label="Helpful"
                  title="Helpful"
                >
                  <ThumbsUp className="w-3.5 h-3.5" />
                </button>

                <button
                  type="button"
                  onClick={() => onFeedback(msg.id, 'down')}
                  className={`p-1.5 rounded-lg transition-colors ${
                    msg.feedback === 'down'
                      ? 'text-rose-400 bg-rose-500/10'
                      : isDark
                      ? 'text-zinc-400 hover:text-white hover:bg-white/[0.06]'
                      : 'text-slate-400 hover:text-slate-900 hover:bg-slate-200/60'
                  }`}
                  aria-label="Not helpful"
                  title="Not helpful"
                >
                  <ThumbsDown className="w-3.5 h-3.5" />
                </button>
                </div>

                {msg.appliedMemories && msg.appliedMemories.length > 0 && (
                  <PopoverRoot modal={false}>
                    <PopoverTrigger
                      data-testid="memories-applied-pill"
                      className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-[11px] border transition-colors ${
                        isDark
                          ? 'bg-indigo-500/10 border-indigo-500/25 text-indigo-300 hover:bg-indigo-500/20'
                          : 'bg-indigo-50 border-indigo-200 text-indigo-700 hover:bg-indigo-100'
                      }`}
                    >
                      <Brain className="w-3 h-3" />
                      <span>
                        {msg.appliedMemories.length === 1
                          ? '1 memory applied'
                          : `${msg.appliedMemories.length} memories applied`}
                      </span>
                    </PopoverTrigger>
                    <PopoverPortal>
                      <PopoverPositioner side="top" align="start">
                        <PopoverPopup data-native-overlay="true" className="w-80 p-3 space-y-2">
                          <div className="text-xs font-semibold flex items-center justify-between">
                            <span>Applied Memories ({msg.appliedMemories.length})</span>
                          </div>
                          <div className="space-y-2 max-h-60 overflow-y-auto opensolen-scrollbar">
                            {msg.appliedMemories.map((mem) => (
                              <div
                                key={mem.id}
                                className={`rounded-lg border p-2 text-xs space-y-1.5 ${
                                  isDark
                                    ? 'border-white/[0.08] bg-white/[0.03]'
                                    : 'border-slate-200 bg-slate-50'
                                }`}
                              >
                                <div className="flex items-center gap-1.5 flex-wrap">
                                  <span
                                    className={`text-[10px] font-medium px-1.5 py-0.5 rounded ${
                                      mem.provenance === 'user_declared'
                                        ? 'bg-emerald-500/15 text-emerald-300'
                                        : 'bg-sky-500/15 text-sky-300'
                                    }`}
                                  >
                                    {mem.provenance === 'user_declared' ? 'Declared' : 'Inferred'}
                                  </span>
                                  {mem.confirmed_date && (
                                    <span className="text-[10px] opacity-60">{mem.confirmed_date}</span>
                                  )}
                                </div>
                                <p className="text-xs leading-snug">{mem.statement}</p>
                                <div className="flex items-center gap-2 pt-0.5">
                                  {onSuppressMemory && (
                                    <button
                                      type="button"
                                      onClick={() => void onSuppressMemory(mem.id)}
                                      className="text-[11px] underline opacity-80 hover:opacity-100"
                                    >
                                      Not relevant here
                                    </button>
                                  )}
                                  {onForgetMemory && (
                                    <button
                                      type="button"
                                      onClick={() =>
                                        void onForgetMemory(
                                          mem.id,
                                          mem.kind === 'directive' ? 'directive' : 'fact'
                                        )
                                      }
                                      className="text-[11px] underline text-rose-400 hover:text-rose-300"
                                    >
                                      Forget
                                    </button>
                                  )}
                                </div>
                              </div>
                            ))}
                          </div>
                        </PopoverPopup>
                      </PopoverPositioner>
                    </PopoverPortal>
                  </PopoverRoot>
                )}
              </div>
            )}
          </div>
        </div>
      )}

      {/* Image Lightbox Modal (unmounts backdrop & blur overlay immediately on close) */}
      {lightboxImage && (
        <DialogRoot
          open={true}
          onOpenChange={(open) => {
            if (!open) closeLightbox();
          }}
        >
          <DialogPortal>
            <DialogBackdrop
              data-testid="image-lightbox-backdrop"
              onClick={closeLightbox}
              className="bg-black/80"
            />
            <DialogPopup
              data-testid="image-lightbox-modal"
              aria-label={lightboxImage.filename}
              className="max-w-[90vw] max-h-[90vh] w-auto border-0 bg-transparent shadow-none p-2 flex flex-col items-center"
            >
              <div className="w-full flex justify-end mb-2">
                <DialogClose
                  onClick={closeLightbox}
                  className="p-1.5 rounded-lg bg-[var(--bg-l3)] text-[var(--text-primary)] hover:bg-[var(--bg-l2)] border border-[var(--border-subtle)] transition-colors"
                  aria-label="Close image preview"
                >
                  <X className="w-5 h-5" />
                </DialogClose>
              </div>
              <img
                src={lightboxImage.previewUrl || resolveApiUrl(lightboxImage.url)}
                alt={lightboxImage.filename}
                className="max-w-[90vw] max-h-[80vh] rounded-xl object-contain shadow-2xl border border-[var(--border-subtle)]"
              />
              <div className="mt-2 text-xs text-[var(--text-primary)] font-mono">
                {lightboxImage.filename}
              </div>
            </DialogPopup>
          </DialogPortal>
        </DialogRoot>
      )}
    </article>
  );
};
