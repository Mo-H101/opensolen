import React, { useEffect } from 'react';
import { useStickToBottom } from 'use-stick-to-bottom';
import { useVirtualizer } from '@tanstack/react-virtual';
import { ArrowDown, Loader2 } from 'lucide-react';
import {
  NotebookSummary,
  ResearchPlanStep,
  ResearchReport,
  ToolApprovalRequest,
} from '../api/opensolen';
import { UIMessage } from '../types/chat';
import type { ChatStreamStatus } from '../utils/chatHelpers';
import type { ArtifactPayload } from './ArtifactPreviewPane';
import { MessageBubble } from './MessageBubble';

const VIRTUALIZE_THRESHOLD = 24;

interface ChatTranscriptProps {
  messages: UIMessage[];
  isDark: boolean;
  isGenerating: boolean;
  streamStatus: ChatStreamStatus;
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
  ttsSupported: boolean;
  speakingMsgId: string | null;
  ttsLoadingMsgId: string | null;
  onToggleSpeak: (msgId: string, content: string) => void;
  onSwitchBranch: (messageId: number) => void;
  notebooks: NotebookSummary[];
  onSaveResearchToNotebook: (payload: {
    title: string;
    content: string;
    notebook_id?: number | null;
    new_notebook_name?: string | null;
  }) => Promise<void>;
  artifactOpen: boolean;
  hasMoreMessages?: boolean;
  loadingMoreMessages?: boolean;
  onLoadEarlierMessages?: () => void;
  onForgetMemory?: (id: string, kind: 'fact' | 'directive') => Promise<void> | void;
  onSuppressMemory?: (id: string) => Promise<void> | void;
  onApproveDirective?: (id: string) => Promise<void> | void;
  onDismissDirective?: (id: string) => Promise<void> | void;
}

export const ChatTranscript: React.FC<ChatTranscriptProps> = ({
  messages,
  isDark,
  isGenerating,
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
  ttsSupported,
  speakingMsgId,
  ttsLoadingMsgId,
  onToggleSpeak,
  onSwitchBranch,
  notebooks,
  onSaveResearchToNotebook,
  artifactOpen,
  hasMoreMessages = false,
  loadingMoreMessages = false,
  onLoadEarlierMessages,
  onForgetMemory,
  onSuppressMemory,
  onApproveDirective,
  onDismissDirective,
}) => {
  const { scrollRef, contentRef, isAtBottom, scrollToBottom } = useStickToBottom({
    resize: 'smooth',
    initial: 'instant',
  });

  // Only enable row virtualization when list is long AND container has real layout height
  // (jsdom reports clientHeight === 0, so tests fall through cleanly without blank rows).
  const scrollEl = scrollRef.current;
  const hasRealViewport = Boolean(scrollEl && scrollEl.clientHeight > 0);
  const shouldVirtualize = messages.length >= VIRTUALIZE_THRESHOLD && hasRealViewport;

  const rowVirtualizer = useVirtualizer({
    count: shouldVirtualize ? messages.length : 0,
    getScrollElement: () => scrollRef.current,
    estimateSize: () => 180,
    overscan: 6,
  });

  // Re-measure when messages length changes during virtualization
  useEffect(() => {
    if (shouldVirtualize) {
      rowVirtualizer.measure();
    }
  }, [shouldVirtualize, messages.length, rowVirtualizer]);

  let latestAssistantIdx = -1;
  for (let i = messages.length - 1; i >= 0; i -= 1) {
    if (messages[i].role === 'assistant') {
      latestAssistantIdx = i;
      break;
    }
  }

  const renderMessage = (msg: UIMessage, idx: number) => {
    const isLastStreaming =
      isGenerating && msg.role === 'assistant' && idx === messages.length - 1;
    return (
      <MessageBubble
        key={msg.id}
        msg={msg}
        idx={idx}
        isDark={isDark}
        isGenerating={isGenerating}
        isLastStreaming={isLastStreaming}
        isLatestAssistant={idx === latestAssistantIdx}
        streamStatus={isLastStreaming ? streamStatus : 'idle'}
        agentMode={agentMode}
        deepThink={deepThink}
        pendingApproval={pendingApproval}
        copiedMsgId={copiedMsgId}
        editingMsgId={editingMsgId}
        editingMsgDraft={editingMsgDraft}
        onEditingDraftChange={onEditingDraftChange}
        onStartEdit={onStartEdit}
        onCancelEdit={onCancelEdit}
        onSubmitEdit={onSubmitEdit}
        onCopy={onCopy}
        onRegenerate={onRegenerate}
        onContinue={onContinue}
        onFeedback={onFeedback}
        onApprovalDecision={onApprovalDecision}
        onPreviewArtifact={onPreviewArtifact}
        onStartResearch={onStartResearch}
        onOpenResearchReport={onOpenResearchReport}
        onOpenInSideBrowser={onOpenInSideBrowser}
        ttsSupported={ttsSupported}
        isSpeaking={speakingMsgId === msg.id}
        isLoadingSpeech={ttsLoadingMsgId === msg.id}
        onToggleSpeak={onToggleSpeak}
        onSwitchBranch={onSwitchBranch}
        notebooks={notebooks}
        onSaveResearchToNotebook={onSaveResearchToNotebook}
        onForgetMemory={onForgetMemory}
        onSuppressMemory={onSuppressMemory}
        onApproveDirective={onApproveDirective}
        onDismissDirective={onDismissDirective}
      />
    );
  };

  return (
    <div className="relative flex-1 min-h-0 flex flex-col">
      {/* Full-viewport outer scroll container (mouse wheel works anywhere across margins) */}
      <div
        ref={scrollRef}
        role="log"
        aria-label="Conversation"
        aria-live="off"
        aria-relevant="additions"
        data-artifact-open={artifactOpen ? 'true' : 'false'}
        className="opensolen-chat-viewport flex-1 overflow-y-auto opensolen-scrollbar"
      >
        <div ref={contentRef} className="w-full px-4 sm:px-6 pt-6 pb-8">
          <div className="opensolen-prose-column">
            {hasMoreMessages && onLoadEarlierMessages && (
              <div className="flex justify-center mb-5">
                <button
                  type="button"
                  disabled={loadingMoreMessages}
                  onClick={onLoadEarlierMessages}
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full text-xs font-medium border border-[var(--border-subtle)] bg-[var(--bg-l2)] hover:bg-[var(--bg-l3)] text-[var(--text-secondary)] hover:text-[var(--text-primary)] transition-colors disabled:opacity-50"
                >
                  {loadingMoreMessages ? (
                    <>
                      <Loader2 className="w-3.5 h-3.5 animate-spin" />
                      <span>Loading earlier messages...</span>
                    </>
                  ) : (
                    <span>Load earlier messages</span>
                  )}
                </button>
              </div>
            )}

            {shouldVirtualize ? (
              <div
                style={{
                  height: `${rowVirtualizer.getTotalSize()}px`,
                  width: '100%',
                  position: 'relative',
                }}
              >
                {rowVirtualizer.getVirtualItems().map((virtualRow) => {
                  const msg = messages[virtualRow.index];
                  if (!msg) return null;
                  return (
                    <div
                      key={msg.id}
                      data-index={virtualRow.index}
                      ref={rowVirtualizer.measureElement}
                      style={{
                        position: 'absolute',
                        top: 0,
                        insetInlineStart: 0,
                        width: '100%',
                        transform: `translateY(${virtualRow.start}px)`,
                        paddingBottom: 'var(--turn-gap, 24px)',
                      }}
                    >
                      {renderMessage(msg, virtualRow.index)}
                    </div>
                  );
                })}
              </div>
            ) : (
              <div className="flex flex-col" style={{ gap: 'var(--turn-gap, 24px)' }}>
                {messages.map((msg, idx) => renderMessage(msg, idx))}
              </div>
            )}
          </div>
        </div>
      </div>

      {/* Floating circular scroll-to-bottom button anchored above the composer */}
      {!isAtBottom && (
        <div className="pointer-events-none absolute bottom-3 inset-x-0 flex justify-center z-10">
          <button
            type="button"
            onClick={() => void scrollToBottom()}
            aria-label="Scroll to bottom"
            title="Scroll to bottom"
            className="pointer-events-auto flex items-center justify-center w-9 h-9 rounded-full border border-[var(--border-subtle)] bg-[var(--bg-l2)] hover:bg-[var(--bg-l3)] text-[var(--text-primary)] shadow-md transition-all active:scale-95"
          >
            <ArrowDown className="w-4 h-4" />
          </button>
        </div>
      )}
    </div>
  );
};
