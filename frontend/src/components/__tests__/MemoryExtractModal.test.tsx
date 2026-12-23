import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryExtractModal } from '../MemoryExtractModal';

vi.mock('../../api/opensolen', () => ({
  extractConversationMemory: vi.fn(),
  fetchMemoryNotes: vi.fn(),
  saveMemoryNote: vi.fn(),
}));

import {
  extractConversationMemory,
  fetchMemoryNotes,
  saveMemoryNote,
} from '../../api/opensolen';

describe('MemoryExtractModal', () => {
  it('previews extracted memory, allows editing fields, and saves to Basic Memory', async () => {
    vi.mocked(extractConversationMemory).mockResolvedValueOnce({
      conversation_id: 'conv-1',
      title: 'SQLite WAL Decision',
      folder: 'notebooks/opensolen-arch',
      suggested_path: 'notebooks/opensolen-arch/sqlite-wal-decision.md',
      path_conflict_resolved: false,
      tags: ['sqlite', 'architecture'],
      content: '# SQLite WAL Decision\n\n- Keep WAL mode enabled.',
      notebook_slug: 'opensolen-arch',
    });
    vi.mocked(fetchMemoryNotes).mockResolvedValueOnce([]);

    vi.mocked(saveMemoryNote).mockResolvedValueOnce({
      path: 'notebooks/opensolen-arch/updated-title.md',
      title: 'Updated Title',
      content: '# Updated Title\n\n- Keep WAL mode enabled.',
      size: 42,
      updated_at: '2026-12-19T12:00:00Z',
    });

    const onClose = vi.fn();
    const onSaved = vi.fn();
    const onToast = vi.fn();

    render(
      <MemoryExtractModal
        isOpen={true}
        onClose={onClose}
        isDark={true}
        conversationId="conv-1"
        conversationTitle="Architecture Chat"
        onSaved={onSaved}
        onToast={onToast}
      />
    );

    await waitFor(() => {
      expect(screen.getByDisplayValue('SQLite WAL Decision')).toBeInTheDocument();
    });

    expect(screen.getByDisplayValue('notebooks/opensolen-arch')).toBeInTheDocument();
    expect(screen.getByText('#sqlite')).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText(/^title$/i), {
      target: { value: 'Updated Title' },
    });
    fireEvent.change(screen.getByLabelText(/markdown content/i), {
      target: { value: '# Updated Title\n\n- Keep WAL mode enabled.' },
    });

    fireEvent.click(screen.getByRole('button', { name: /save to memory/i }));

    await waitFor(() => {
      expect(saveMemoryNote).toHaveBeenCalledWith(
        'notebooks/opensolen-arch/updated-title.md',
        '# Updated Title\n\n- Keep WAL mode enabled.'
      );
    });

    expect(onSaved).toHaveBeenCalledWith('notebooks/opensolen-arch/updated-title.md');
    expect(onToast).toHaveBeenCalledWith(
      'Saved memory note: notebooks/opensolen-arch/updated-title.md'
    );
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it('warns before overwriting an existing note path and allows explicit Overwrite & Save', async () => {
    vi.mocked(extractConversationMemory).mockResolvedValueOnce({
      conversation_id: 'conv-2',
      title: 'SQLite WAL Decision',
      folder: 'notes',
      suggested_path: 'notes/sqlite-wal-decision-2.md',
      path_conflict_resolved: true,
      tags: ['sqlite'],
      content: '# SQLite WAL Decision\n\n- New version.',
      notebook_slug: null,
    });
    vi.mocked(fetchMemoryNotes).mockResolvedValueOnce([
      {
        path: 'notes/existing-note.md',
        title: 'Existing Note',
        size: 120,
        updated_at: '2026-12-19T10:00:00Z',
      },
    ]);
    vi.mocked(saveMemoryNote).mockResolvedValueOnce({
      path: 'notes/existing-note.md',
      title: 'Existing Note',
      content: '# SQLite WAL Decision\n\n- New version.',
      size: 38,
      updated_at: '2026-12-19T12:05:00Z',
    });

    const onClose = vi.fn();
    const onSaved = vi.fn();
    const onToast = vi.fn();

    render(
      <MemoryExtractModal
        isOpen={true}
        onClose={onClose}
        isDark={true}
        conversationId="conv-2"
        onSaved={onSaved}
        onToast={onToast}
      />
    );

    await waitFor(() => {
      expect(screen.getByText('notes/sqlite-wal-decision-2.md')).toBeInTheDocument();
    });
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();

    // User manually edits title to collide with an existing note
    fireEvent.change(screen.getByLabelText(/^title$/i), {
      target: { value: 'Existing Note' },
    });

    expect(screen.getByRole('alert')).toHaveTextContent(/already exists/i);
    const overwriteBtn = screen.getByRole('button', { name: /overwrite & save/i });
    expect(overwriteBtn).toBeInTheDocument();

    fireEvent.click(overwriteBtn);

    await waitFor(() => {
      expect(saveMemoryNote).toHaveBeenCalledWith(
        'notes/existing-note.md',
        '# SQLite WAL Decision\n\n- New version.'
      );
    });
    expect(onSaved).toHaveBeenCalledWith('notes/existing-note.md');
  });

  it('normalizes Windows backslashes and leading slashes when detecting colliding Notebook paths', async () => {
    vi.mocked(extractConversationMemory).mockResolvedValueOnce({
      conversation_id: 'conv-3',
      title: 'Fresh Decision',
      folder: 'notebooks/alpha',
      suggested_path: 'notebooks/alpha/fresh-decision.md',
      path_conflict_resolved: false,
      tags: ['alpha'],
      content: '# Fresh Decision\n\n- Keep clean paths.',
      notebook_slug: 'alpha',
    });
    vi.mocked(fetchMemoryNotes).mockResolvedValueOnce([
      {
        path: 'notebooks\\alpha\\existing-plan.md',
        title: 'Existing Plan',
        size: 90,
        updated_at: '2026-12-19T11:00:00Z',
      },
    ]);

    render(
      <MemoryExtractModal
        isOpen={true}
        onClose={vi.fn()}
        isDark={true}
        conversationId="conv-3"
        onSaved={vi.fn()}
        onToast={vi.fn()}
      />
    );

    await waitFor(() => {
      expect(screen.getByDisplayValue('Fresh Decision')).toBeInTheDocument();
    });

    fireEvent.change(screen.getByLabelText(/^folder$/i), {
      target: { value: '/notebooks\\alpha/' },
    });
    fireEvent.change(screen.getByLabelText(/^title$/i), {
      target: { value: 'Existing Plan' },
    });

    expect(screen.getByRole('alert')).toHaveTextContent(/already exists/i);
    expect(screen.getByRole('button', { name: /overwrite & save/i })).toBeInTheDocument();
  });
});
