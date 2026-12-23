import fs from 'node:fs';
import path from 'node:path';
import React, { useRef, useState } from 'react';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterAll, beforeAll, describe, expect, it, vi } from 'vitest';
import { axe } from 'vitest-axe';
import type { ToolApprovalRequest } from '../api/opensolen';
import { ChatTranscript } from '../components/ChatTranscript';
import { Composer } from '../components/Composer';
import { MarkdownMessage } from '../components/MarkdownMessage';
import { MessageBubble } from '../components/MessageBubble';
import { ShortcutsModal } from '../components/ShortcutsModal';
import { ToolApprovalCard } from '../components/ToolApprovalCard';
import { useGlobalShortcuts } from '../hooks/useGlobalShortcuts';
import type { UIMessage } from '../types/chat';
import { resolveBlockDir } from '../utils/bidi';

const AXE_OPTIONS = {
  rules: {
    // Exact WCAG AA luminance is verified by styles/__tests__/tokens.contrast.test.ts
    'color-contrast': { enabled: false },
  },
};

const baseBubbleProps = {
  idx: 0,
  isDark: true,
  isGenerating: false,
  isLastStreaming: false,
  agentMode: false,
  deepThink: false,
  pendingApproval: null,
  copiedMsgId: null,
  editingMsgId: null,
  editingMsgDraft: '',
  onEditingDraftChange: vi.fn(),
  onStartEdit: vi.fn(),
  onCancelEdit: vi.fn(),
  onSubmitEdit: vi.fn(),
  onCopy: vi.fn(),
  onRegenerate: vi.fn(),
  onFeedback: vi.fn(),
  onApprovalDecision: vi.fn().mockResolvedValue(undefined),
  ttsSupported: false,
  onToggleSpeak: vi.fn(),
  onSwitchBranch: vi.fn(),
  notebooks: [],
  onSaveResearchToNotebook: vi.fn().mockResolvedValue(undefined),
};

const samplePendingApproval: ToolApprovalRequest = {
  approval_id: 'appr-a11y-1',
  tool_call_id: 'call-a11y-1',
  server_id: 'terminal',
  tool_name: 'opensolen_run_command',
  display_name: 'Run Terminal Command',
  reason: 'Verify workspace files safely.',
  isolation_backend: 'docker',
  docker_network: 'none',
  arguments: {
    executable: 'python',
    args: ['-c', 'print("hi\u202Eworld")'],
    cwd: 'D:\\Projects\\OpenSolen',
  },
};

function collectComponentFiles(dir: string): string[] {
  const out: string[] = [];
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    if (entry.name === '__tests__') continue;
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) {
      out.push(...collectComponentFiles(full));
    } else if (/\.(ts|tsx)$/.test(entry.name) && !entry.name.includes('.test.')) {
      out.push(full);
    }
  }
  return out;
}

describe('M3.4 Layer 2 — vitest-axe Automated A11y Audits', () => {
  const mixedBilingualMsg: UIMessage = {
    id: 'msg-bilingual-1',
    role: 'assistant',
    content: [
      'Here is an English intro with inline math $E = mc^2$.',
      '',
      '`FastAPI` خیلی سریع است و برای سرویس‌های محلی عالی کار می‌کند.',
      '',
      '```python',
      'def greet(name: str) -> str:',
      '    return f"Hello {name}"',
      '```',
    ].join('\n'),
    timestamp: '12:00 PM',
  };

  it('passes axe audit for MessageBubble + MarkdownMessage (EN + FA + code + KaTeX) in LTR', async () => {
    const { container } = render(
      <div dir="ltr">
        <MessageBubble {...baseBubbleProps} msg={mixedBilingualMsg} />
      </div>
    );
    const results = await axe(container, AXE_OPTIONS);
    expect(results.violations).toEqual([]);
  });

  it('passes axe audit for MessageBubble + MarkdownMessage (EN + FA + code + KaTeX) in RTL', async () => {
    const { container } = render(
      <div dir="rtl">
        <MessageBubble {...baseBubbleProps} msg={mixedBilingualMsg} />
      </div>
    );
    const results = await axe(container, AXE_OPTIONS);
    expect(results.violations).toEqual([]);
  });

  it('passes axe audit for ToolApprovalCard (pending state with Unicode X-Ray warning)', async () => {
    const { container } = render(
      <ToolApprovalCard
        approval={samplePendingApproval}
        isDark={true}
        onDecision={vi.fn().mockResolvedValue(undefined)}
      />
    );
    expect(screen.getByTestId('unicode-xray-warning')).toBeInTheDocument();
    const results = await axe(container, AXE_OPTIONS);
    expect(results.violations).toEqual([]);
  });

  it('passes axe audit for Composer', async () => {
    const ComposerHarness: React.FC = () => {
      const ref = useRef<HTMLTextAreaElement | null>(null);
      return (
        <Composer
          isDark={true}
          input=""
          onInputChange={vi.fn()}
          textareaRef={ref}
          isGenerating={false}
          uploadingKnowledge={false}
          agentMode={false}
          onToggleAgentMode={vi.fn()}
          deepResearch={false}
          onToggleDeepResearch={vi.fn()}
          deepThink={false}
          onToggleDeepThink={vi.fn()}
          escalate={false}
          onToggleEscalate={vi.fn()}
          searchAllDocs={false}
          onToggleSearchAllDocs={vi.fn()}
          attachedSourceIds={[]}
          knowledgeSources={[]}
          currentNotebook={null}
          currentNotebookSources={[]}
          ttlDays={7}
          assistants={[]}
          selectedAssistant="auto"
          onSelectAssistant={vi.fn()}
          onToggleAttachSource={vi.fn()}
          onUploadKnowledgeFiles={vi.fn()}
          onRefreshKnowledgeSources={vi.fn()}
          onOpenKnowledgeDrawer={vi.fn()}
          onSend={vi.fn()}
          onStop={vi.fn()}
        />
      );
    };

    const { container } = render(<ComposerHarness />);
    const results = await axe(container, AXE_OPTIONS);
    expect(results.violations).toEqual([]);
  });

  it('passes axe audit for open ShortcutsModal (Base UI Dialog)', async () => {
    render(<ShortcutsModal isOpen={true} onClose={vi.fn()} />);
    const dialog = await screen.findByRole('dialog');
    const results = await axe(dialog, AXE_OPTIONS);
    expect(results.violations).toEqual([]);
  });
});

describe('M3.4 BiDi & RTL Audit (SPEC_03 §5)', () => {
  it('resolves RTL for Persian prose preceded by inline code (`FastAPI` خیلی سریع است)', () => {
    expect(resolveBlockDir('`FastAPI` خیلی سریع است')).toBe('rtl');
    expect(resolveBlockDir('https://example.com سلام دنیا')).toBe('rtl');
  });

  it('resolves RTL when Persian comprises >= 30% of strong chars and LTR when < 30%', () => {
    expect(resolveBlockDir('Hello سلام دنیا امروز')).toBe('rtl');
    expect(
      resolveBlockDir('This English sentence mentions سلام once and continues in English.')
    ).toBe('ltr');
  });

  it('respects explicit override parameter', () => {
    expect(resolveBlockDir('Hello world', 'rtl')).toBe('rtl');
    expect(resolveBlockDir('سلام دنیا', 'ltr')).toBe('ltr');
  });

  it('renders code blocks and inline <code> with dir="ltr" inside RTL prose', () => {
    const md = [
      '`FastAPI` خیلی سریع است.',
      '',
      '```ts',
      'const x = 42;',
      '```',
    ].join('\n');

    const { container } = render(<MarkdownMessage content={md} isDark={true} />);
    const paragraph = container.querySelector('p');
    expect(paragraph).toHaveAttribute('dir', 'rtl');

    const inlineCode = paragraph?.querySelector('code');
    expect(inlineCode).toHaveAttribute('dir', 'ltr');

    const pre = container.querySelector('pre');
    expect(pre).toHaveAttribute('dir', 'ltr');
  });

  it('enforces zero banned physical directional Tailwind utilities in frontend/src/components/', () => {
    const componentsDir = path.resolve(__dirname, '../components');
    const files = collectComponentFiles(componentsDir);
    expect(files.length).toBeGreaterThan(10);

    // Match physical directional utilities inside className strings (ignoring comments & non-class prose)
    const bannedUtilityRe =
      /(?:^|[\s"'`:])(?:ml|mr|pl|pr|left|right|scroll-ml|scroll-pl)-[a-z0-9[\]./%]+|(?:^|[\s"'`:])text-(?:left|right)(?=$|[\s"'`])|(?:^|[\s"'`:])(?:border-[lr]|rounded-[lr]|rounded-t[lr]|rounded-b[lr])(?:-[a-z0-9[\]./%]+)?(?=$|[\s"'`])/g;

    const violations: string[] = [];
    for (const file of files) {
      const content = fs.readFileSync(file, 'utf8');
      const lines = content.split(/\r?\n/);
      lines.forEach((line, idx) => {
        if (!line.includes('className')) return;
        const matches = line.match(bannedUtilityRe);
        if (matches) {
          violations.push(
            `${path.relative(componentsDir, file)}:${idx + 1} -> ${matches.map((m) => m.trim()).join(', ')}`
          );
        }
      });
    }

    expect(violations).toEqual([]);
  });
});

describe('M3.4 Layer 4 — Streaming A11y & Desktop Keyboard Map', () => {
  const originalResizeObserver = globalThis.ResizeObserver;

  beforeAll(() => {
    if (typeof globalThis.ResizeObserver === 'undefined') {
      class ResizeObserverStub {
        observe() {}
        unobserve() {}
        disconnect() {}
      }
      globalThis.ResizeObserver = ResizeObserverStub as unknown as typeof ResizeObserver;
    }
  });

  afterAll(() => {
    globalThis.ResizeObserver = originalResizeObserver;
  });

  const sampleMessages: UIMessage[] = [
    {
      id: 'u-1',
      role: 'user',
      content: 'Run the test suite please',
      timestamp: '10:00 AM',
    },
    {
      id: 'a-1',
      role: 'assistant',
      content: 'Waiting for approval before running the command.',
      timestamp: '10:01 AM',
    },
  ];

  const KeyboardHarness: React.FC = () => {
    const [shortcutsOpen, setShortcutsOpen] = useState(false);
    const [composerVal, setComposerVal] = useState('');
    const textareaRef = useRef<HTMLTextAreaElement | null>(null);

    useGlobalShortcuts({
      hasOpenModalOrDrawer: shortcutsOpen,
      hasOpenArtifact: false,
      isGenerating: true,
      onToggleCommandPalette: vi.fn(),
      onOpenSettings: vi.fn(),
      onToggleShortcutsModal: () => setShortcutsOpen((prev) => !prev),
      onNewChat: vi.fn(),
      onFocusComposer: () => textareaRef.current?.focus(),
      onCloseTopModalOrDrawer: () => setShortcutsOpen(false),
      onCloseArtifact: vi.fn(),
      onStopGenerating: vi.fn(),
    });

    return (
      <div>
        <div
          role="status"
          aria-live="polite"
          aria-atomic="true"
          data-testid="opensolen-live-status"
          className="sr-only"
        />
        <div
          role="alert"
          aria-live="assertive"
          data-testid="opensolen-live-alert"
          className="sr-only"
        />
        <button type="button" data-testid="trigger-anchor">
          Anchor Button
        </button>
        <ChatTranscript
          messages={sampleMessages}
          isDark={true}
          isGenerating={true}
          streamStatus="streaming"
          agentMode={true}
          deepThink={false}
          pendingApproval={samplePendingApproval}
          copiedMsgId={null}
          editingMsgId={null}
          editingMsgDraft=""
          onEditingDraftChange={vi.fn()}
          onStartEdit={vi.fn()}
          onCancelEdit={vi.fn()}
          onSubmitEdit={vi.fn()}
          onCopy={vi.fn()}
          onRegenerate={vi.fn()}
          onFeedback={vi.fn()}
          onApprovalDecision={vi.fn().mockResolvedValue(undefined)}
          ttsSupported={false}
          speakingMsgId={null}
          ttsLoadingMsgId={null}
          onToggleSpeak={vi.fn()}
          onSwitchBranch={vi.fn()}
          notebooks={[]}
          onSaveResearchToNotebook={vi.fn().mockResolvedValue(undefined)}
          artifactOpen={false}
        />
        <Composer
          isDark={true}
          input={composerVal}
          onInputChange={setComposerVal}
          textareaRef={textareaRef}
          isGenerating={false}
          uploadingKnowledge={false}
          agentMode={false}
          onToggleAgentMode={vi.fn()}
          deepResearch={false}
          onToggleDeepResearch={vi.fn()}
          deepThink={false}
          onToggleDeepThink={vi.fn()}
          escalate={false}
          onToggleEscalate={vi.fn()}
          searchAllDocs={false}
          onToggleSearchAllDocs={vi.fn()}
          attachedSourceIds={[]}
          knowledgeSources={[]}
          currentNotebook={null}
          currentNotebookSources={[]}
          ttlDays={7}
          assistants={[]}
          selectedAssistant="auto"
          onSelectAssistant={vi.fn()}
          onToggleAttachSource={vi.fn()}
          onUploadKnowledgeFiles={vi.fn()}
          onRefreshKnowledgeSources={vi.fn()}
          onOpenKnowledgeDrawer={vi.fn()}
          onSend={vi.fn()}
          onStop={vi.fn()}
        />
        <ShortcutsModal isOpen={shortcutsOpen} onClose={() => setShortcutsOpen(false)} />
      </div>
    );
  };

  it('mounts role="log" aria-live="off" transcript and empty root polite/assertive live regions', () => {
    render(<KeyboardHarness />);

    const transcript = screen.getByRole('log', { name: 'Conversation' });
    expect(transcript).toHaveAttribute('aria-live', 'off');
    expect(transcript).toHaveAttribute('aria-relevant', 'additions');

    const statusRegion = screen.getByTestId('opensolen-live-status');
    expect(statusRegion).toHaveAttribute('role', 'status');
    expect(statusRegion).toHaveAttribute('aria-live', 'polite');
    expect(statusRegion).toHaveTextContent('');

    const alertRegion = screen.getByTestId('opensolen-live-alert');
    expect(alertRegion).toHaveAttribute('role', 'alert');
    expect(alertRegion).toHaveAttribute('aria-live', 'assertive');
    expect(alertRegion).toHaveTextContent('');
  });

  it('handles Ctrl+/ -> Esc focus restoration, Alt+L, Alt+A (never Approve), and Alt+C', async () => {
    const user = userEvent.setup();
    render(<KeyboardHarness />);

    // Focus anchor button before opening ShortcutsModal
    const anchor = screen.getByTestId('trigger-anchor');
    anchor.focus();
    expect(document.activeElement).toBe(anchor);

    // Ctrl+/ opens ShortcutsModal
    await user.keyboard('{Control>}/{/Control}');
    expect(await screen.findByRole('dialog')).toBeInTheDocument();
    expect(screen.getByText('Keyboard Shortcuts')).toBeInTheDocument();

    // Esc closes ShortcutsModal and restores focus
    await user.keyboard('{Escape}');
    await waitFor(() => {
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    });
    await waitFor(() => {
      expect(document.activeElement).toBe(anchor);
    });

    // Alt+L jumps focus to latest assistant reply <article>
    await user.keyboard('{Alt>}l{/Alt}');
    const latestArticle = document.querySelector('article[data-latest-assistant="true"]');
    expect(latestArticle).not.toBeNull();
    expect(document.activeElement).toBe(latestArticle);

    // Alt+A jumps focus to oldest pending ToolApprovalCard heading (NEVER Approve button)
    await user.keyboard('{Alt>}a{/Alt}');
    const approveBtn = screen.getByRole('button', { name: /Approve/i });
    const approvalHeading = document.querySelector('[data-tool-approval-heading="true"]');
    expect(document.activeElement).not.toBe(approveBtn);
    expect(document.activeElement).toBe(approvalHeading);

    // Alt+C focuses Composer <textarea>
    await user.keyboard('{Alt>}c{/Alt}');
    const composerTextarea = screen.getByRole('textbox', { name: 'Message OpenSolen' });
    expect(document.activeElement).toBe(composerTextarea);
  });
});
