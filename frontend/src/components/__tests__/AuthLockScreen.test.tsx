import React, { useState } from 'react';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { AuthLockScreen } from '../AuthLockScreen';
import { ChatHeader } from '../ChatHeader';
import { Sidebar } from '../Sidebar';
import { MessageBubble } from '../MessageBubble';
import { UIMessage } from '../../types/chat';

describe('AuthLockScreen & Mobile Ergonomics (v1.6)', () => {
  const origFetch = globalThis.fetch;

  beforeEach(() => {
    vi.restoreAllMocks();
  });

  afterEach(() => {
    globalThis.fetch = origFetch;
  });

  it('submits passphrase and unlocks on HTTP 200', async () => {
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      headers: new Headers(),
      json: async () => ({ authenticated: true }),
    });
    globalThis.fetch = fetchMock as unknown as typeof fetch;

    const onUnlocked = vi.fn();
    render(<AuthLockScreen isDark onUnlocked={onUnlocked} />);

    const input = screen.getByLabelText(/^passphrase \/ pin$/i);
    fireEvent.change(input, { target: { value: 'my-secret-pin' } });
    fireEvent.click(screen.getByRole('button', { name: /^unlock$/i }));

    await waitFor(() => {
      expect(onUnlocked).toHaveBeenCalledTimes(1);
    });

    expect(fetchMock).toHaveBeenCalledWith(
      '/api/auth/login',
      expect.objectContaining({
        method: 'POST',
        credentials: 'same-origin',
        body: JSON.stringify({ token: 'my-secret-pin' }),
      })
    );
  });

  it('displays invalid passphrase error on HTTP 401 and rate-limit error on HTTP 429', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce({
        ok: false,
        status: 401,
        headers: new Headers(),
        json: async () => ({ detail: 'Invalid passphrase or PIN.' }),
      })
      .mockResolvedValueOnce({
        ok: false,
        status: 429,
        headers: new Headers({ 'Retry-After': '45' }),
        json: async () => ({ detail: 'Too many failed login attempts.' }),
      });
    globalThis.fetch = fetchMock as unknown as typeof fetch;

    const onUnlocked = vi.fn();
    render(<AuthLockScreen isDark onUnlocked={onUnlocked} />);

    const input = screen.getByLabelText(/^passphrase \/ pin$/i);
    const submitBtn = screen.getByRole('button', { name: /^unlock$/i });

    fireEvent.change(input, { target: { value: 'wrong-1' } });
    fireEvent.click(submitBtn);

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Invalid passphrase or PIN.'
    );
    expect(onUnlocked).not.toHaveBeenCalled();

    fireEvent.change(input, { target: { value: 'wrong-2' } });
    fireEvent.click(submitBtn);

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Too many failed attempts. Try again in 45s.'
    );
    expect(onUnlocked).not.toHaveBeenCalled();
  });

  it('opens mobile sidebar via hamburger button and auto-closes on notebook selection', () => {
    const onSelectNotebook = vi.fn();
    const onLogout = vi.fn();

    const Harness: React.FC = () => {
      const [mobileOpen, setMobileOpen] = useState(false);
      return (
        <div>
          <ChatHeader
            isDark
            sidebarOpen={false}
            onOpenSidebar={vi.fn()}
            onOpenMobileDrawer={() => setMobileOpen(true)}
            models={[{ id: 'auto', owned_by: 'freellmapi' }]}
            selectedModelId="auto"
            onSelectModel={vi.fn()}
            escalate={false}
            onToggleEscalate={vi.fn()}
            activeConversation={null}
            currentNotebook={null}
            onEditNotebook={vi.fn()}
            onExportChat={vi.fn()}
            onExportNotebook={vi.fn()}
            onOpenCommandPalette={vi.fn()}
            onNewChat={vi.fn()}
          />
          <Sidebar
            isDark
            sidebarOpen={false}
            mobileDrawerOpen={mobileOpen}
            onCloseSidebar={vi.fn()}
            onCloseMobileDrawer={() => setMobileOpen(false)}
            isGenerating={false}
            routerOnline
            onOpenLogoModal={vi.fn()}
            onToggleTheme={vi.fn()}
            onNewChat={vi.fn()}
            onOpenCommandPalette={vi.fn()}
            memoryStatus={null}
            onOpenMemoryDrawer={vi.fn()}
            knowledgeSources={[]}
            attachedSourceIds={[]}
            searchAllDocs={false}
            onOpenKnowledgeDrawer={vi.fn()}
            toolServers={[]}
            onOpenConnectorsDrawer={vi.fn()}
            tasks={[]}
            taskPendingApprovals={[]}
            hasActiveBackgroundTasks={false}
            onOpenTasksDrawer={vi.fn()}
            searchQuery=""
            onSearchQueryChange={vi.fn()}
            notebooksSectionOpen
            onToggleNotebooksSection={vi.fn()}
            chatsSectionOpen
            onToggleChatsSection={vi.fn()}
            notebooks={[
              {
                id: 7,
                name: 'Mobile Research',
                slug: 'mobile-research',
                description: '',
                instructions: '',
                created_at: '2026-01-01T00:00:00Z',
                updated_at: '2026-01-01T00:00:00Z',
                conversation_count: 1,
                file_count: 0,
              },
            ]}
            activeNotebookId={null}
            currentNotebook={null}
            currentNotebookSources={[]}
            onSelectNotebook={onSelectNotebook}
            onCreateNotebook={vi.fn()}
            onEditNotebook={vi.fn()}
            onNewChatInNotebook={vi.fn()}
            onExportNotebook={vi.fn()}
            uploadingNotebookFile={false}
            onUploadNotebookFiles={vi.fn()}
            onLinkSourceToNotebook={vi.fn()}
            onDeleteKnowledgeSource={vi.fn()}
            activeConvId={null}
            filteredConvs={[]}
            groupedConvs={{ Today: [], 'Previous 7 Days': [], Older: [] }}
            onSelectConversation={vi.fn()}
            onRenameConversation={vi.fn().mockResolvedValue(undefined)}
            onDeleteConversation={vi.fn()}
            onMoveConversation={vi.fn()}
            showLogout
            onLogout={onLogout}
          />
        </div>
      );
    };

    render(<Harness />);

    expect(
      screen.queryByRole('complementary', { name: 'Mobile navigation drawer' })
    ).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Open menu' }));

    const drawer = screen.getByRole('complementary', {
      name: 'Mobile navigation drawer',
    });
    expect(drawer).toBeInTheDocument();

    // Lock / Sign Out button is rendered when showLogout is true
    const lockButtons = screen.getAllByRole('button', {
      name: /lock \/ sign out/i,
    });
    expect(lockButtons.length).toBeGreaterThan(0);
    fireEvent.click(lockButtons[lockButtons.length - 1]);
    expect(onLogout).toHaveBeenCalledTimes(1);

    // Selecting a Notebook auto-closes the mobile drawer
    const nbItems = screen.getAllByText('Mobile Research');
    fireEvent.click(nbItems[nbItems.length - 1]);
    expect(onSelectNotebook).toHaveBeenCalledWith(7);
    expect(
      screen.queryByRole('complementary', { name: 'Mobile navigation drawer' })
    ).not.toBeInTheDocument();
  });

  it('keeps message action controls touch-visible on mobile without hover', () => {
    const assistantMsg: UIMessage = {
      id: 'db-42',
      dbId: 42,
      role: 'assistant',
      content: 'Hello from mobile OpenSolen!',
      timestamp: '10:00 AM',
    };

    render(
      <MessageBubble
        msg={assistantMsg}
        idx={0}
        isDark
        isGenerating={false}
        isLastStreaming={false}
        agentMode={false}
        deepThink={false}
        pendingApproval={null}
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
        ttsSupported
        onToggleSpeak={vi.fn()}
      />
    );

    const copyBtn = screen.getByTitle('Copy response');
    const actionBar = copyBtn.parentElement;
    expect(actionBar).not.toBeNull();
    expect(actionBar?.className).toContain('opacity-100');
    expect(actionBar?.className).toContain('md:opacity-0');
    expect(screen.getByRole('button', { name: 'Read aloud' })).toBeInTheDocument();
    expect(screen.getByTitle('Regenerate')).toBeInTheDocument();
  });
});
