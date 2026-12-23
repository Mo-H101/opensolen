import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import { Sidebar } from '../Sidebar';

const makeProps = () => ({
  isDark: true,
  sidebarOpen: true,
  mobileDrawerOpen: false,
  onCloseSidebar: vi.fn(),
  onCloseMobileDrawer: vi.fn(),
  isGenerating: false,
  routerOnline: true,
  onOpenLogoModal: vi.fn(),
  onToggleTheme: vi.fn(),
  onNewChat: vi.fn(),
  onOpenCommandPalette: vi.fn(),
  memoryStatus: { connected: true, url: 'http://127.0.0.1:8000/mcp', tool_count: 5, note_count: 3 },
  onOpenMemoryDrawer: vi.fn(),
  knowledgeSources: [],
  attachedSourceIds: [],
  searchAllDocs: false,
  onOpenKnowledgeDrawer: vi.fn(),
  toolServers: [],
  onOpenConnectorsDrawer: vi.fn(),
  tasks: [],
  taskPendingApprovals: [],
  hasActiveBackgroundTasks: false,
  onOpenTasksDrawer: vi.fn(),
  searchQuery: '',
  onSearchQueryChange: vi.fn(),
  notebooksSectionOpen: true,
  onToggleNotebooksSection: vi.fn(),
  chatsSectionOpen: true,
  onToggleChatsSection: vi.fn(),
  notebooks: [
    {
      id: 1,
      name: 'Research Hub',
      slug: 'research-hub',
      description: 'Papers',
      instructions: '',
      created_at: '2026-12-19',
      updated_at: '2026-12-19',
      conversation_count: 2,
      file_count: 1,
    },
  ],
  activeNotebookId: null,
  currentNotebook: null,
  currentNotebookSources: [],
  onSelectNotebook: vi.fn(),
  onCreateNotebook: vi.fn(),
  onEditNotebook: vi.fn(),
  onNewChatInNotebook: vi.fn(),
  onExportNotebook: vi.fn(),
  uploadingNotebookFile: false,
  onUploadNotebookFiles: vi.fn(),
  onLinkSourceToNotebook: vi.fn(),
  onDeleteKnowledgeSource: vi.fn(),
  activeConvId: null,
  filteredConvs: [],
  groupedConvs: { Today: [], 'Previous 7 Days': [], Older: [] },
  onSelectConversation: vi.fn(),
  onRenameConversation: vi.fn().mockResolvedValue(undefined),
  onDeleteConversation: vi.fn(),
  onMoveConversation: vi.fn(),
});

describe('Sidebar', () => {
  it('fires drawer, new chat, notebook, and collapsible section callbacks', () => {
    const props = makeProps();
    render(<Sidebar {...props} />);

    fireEvent.click(screen.getByRole('button', { name: /New Chat/i }));
    expect(props.onNewChat).toHaveBeenCalledTimes(1);

    fireEvent.click(screen.getByRole('button', { name: /Open Command Palette/i }));
    expect(props.onOpenCommandPalette).toHaveBeenCalledTimes(1);

    fireEvent.click(screen.getByRole('button', { name: /Memory/i }));
    expect(props.onOpenMemoryDrawer).toHaveBeenCalledTimes(1);

    fireEvent.click(screen.getByRole('button', { name: /Files/i }));
    expect(props.onOpenKnowledgeDrawer).toHaveBeenCalledTimes(1);

    fireEvent.click(screen.getByRole('button', { name: /Connectors/i }));
    expect(props.onOpenConnectorsDrawer).toHaveBeenCalledTimes(1);

    fireEvent.click(screen.getByRole('button', { name: /Tasks/i }));
    expect(props.onOpenTasksDrawer).toHaveBeenCalledTimes(1);

    fireEvent.click(screen.getByRole('button', { name: /Create new Notebook/i }));
    expect(props.onCreateNotebook).toHaveBeenCalledTimes(1);

    fireEvent.click(screen.getByRole('button', { name: /Notebooks/i }));
    expect(props.onToggleNotebooksSection).toHaveBeenCalledTimes(1);

    fireEvent.click(screen.getByRole('button', { name: /^Chats$/i }));
    expect(props.onToggleChatsSection).toHaveBeenCalledTimes(1);
  });

  it('hides notebooks list when notebooksSectionOpen is false', () => {
    const props = { ...makeProps(), notebooksSectionOpen: false };
    render(<Sidebar {...props} />);
    expect(screen.queryByText('Research Hub')).not.toBeInTheDocument();
  });
});
