import { afterEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { CommandPalette } from '../CommandPalette';
import * as opensolenApi from '../../api/opensolen';

const makeProps = () => ({
  isOpen: true,
  onClose: vi.fn(),
  isDark: true,
  conversations: [
    {
      id: 'conv-1',
      title: 'SQLite FTS5 Notes',
      group: 'Today' as const,
      updatedAt: '10:00 AM',
      assistant: 'coding',
      notebookId: null,
      messages: [],
      loaded: true,
    },
  ],
  notebooks: [],
  activeConversation: null,
  agentMode: false,
  escalate: false,
  onNewChat: vi.fn(),
  onToggleTheme: vi.fn(),
  onToggleAgentMode: vi.fn(),
  onToggleEscalate: vi.fn(),
  onExportChat: vi.fn(),
  onSelectConversation: vi.fn(),
  onSelectNotebook: vi.fn(),
  onOpenMemoryDrawer: vi.fn(),
  onOpenKnowledgeDrawer: vi.fn(),
  onOpenConnectorsDrawer: vi.fn(),
  onOpenTasksDrawer: vi.fn(),
});

afterEach(() => {
  vi.restoreAllMocks();
});

describe('CommandPalette', () => {
  it('runs debounced FTS5 search, safely renders <mark> highlights without executing XSS HTML, and navigates with keyboard', async () => {
    const searchSpy = vi.spyOn(opensolenApi, 'searchMessages').mockResolvedValue([
      {
        message_id: 99,
        conversation_id: 'conv-1',
        conversation_title: 'SQLite FTS5 Notes',
        notebook_id: null,
        role: 'assistant',
        created_at: '2026-12-19T10:00:00Z',
        snippet: 'Match <mark>fts5</mark> and <img src=x onerror=alert(1)> safe text',
        rank: -1.2,
      },
    ]);

    const props = makeProps();
    const { container } = render(<CommandPalette {...props} />);

    const input = screen.getByPlaceholderText(/Search messages across all chats/i);
    fireEvent.change(input, { target: { value: 'fts5' } });

    await waitFor(() => {
      expect(searchSpy).toHaveBeenCalledWith(
        'fts5',
        expect.objectContaining({ limit: 12 })
      );
    });

    // Safe <mark> element rendered, and XSS <img> tag MUST NOT exist as a DOM node
    const markEl = await screen.findByText('fts5');
    expect(markEl.tagName.toLowerCase()).toBe('mark');
    expect(container.querySelector('img')).toBeNull();
    expect(screen.getByText(/<img src=x onerror=alert\(1\)>/i)).toBeInTheDocument();

    // Press Enter to select the top FTS5 match (includes message_id for branch jumping)
    fireEvent.keyDown(input, { key: 'Enter' });
    expect(props.onSelectConversation).toHaveBeenCalledWith('conv-1', 99);
    expect(props.onClose).toHaveBeenCalled();
  });

  it('closes on Escape and triggers quick actions', () => {
    const props = makeProps();
    render(<CommandPalette {...props} />);

    const input = screen.getByPlaceholderText(/Search messages across all chats/i);
    fireEvent.keyDown(input, { key: 'Escape' });
    expect(props.onClose).toHaveBeenCalledTimes(1);

    fireEvent.click(screen.getByText('Enable Heavy / Escalate Tier'));
    expect(props.onToggleEscalate).toHaveBeenCalledTimes(1);
  });
});
