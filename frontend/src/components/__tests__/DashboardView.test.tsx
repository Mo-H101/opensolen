import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { DashboardView, DashboardViewProps } from '../DashboardView';
import * as opensolenApi from '../../api/opensolen';

vi.mock('../../api/opensolen', async () => {
  const actual = await vi.importActual<typeof import('../../api/opensolen')>('../../api/opensolen');
  return {
    ...actual,
    fetchDashboardSummary: vi.fn(),
  };
});

const mockedFetchDashboardSummary = vi.mocked(opensolenApi.fetchDashboardSummary);

const makeSummary = (
  overrides: Partial<opensolenApi.DashboardSummary> = {}
): opensolenApi.DashboardSummary => ({
  counts: {
    conversations: 12,
    notebooks: 3,
    memory_notes: 7,
    vault_files: 5,
    active_tasks: 2,
    pending_approvals: 0,
    ...overrides.counts,
  },
  health: {
    backend: 'ok',
    version: '1.5.0',
    router: 'online',
    mcp_servers: {
      enabled: 3,
      connected: 2,
      total: 3,
    },
    ...overrides.health,
  },
  recent_notebooks: overrides.recent_notebooks ?? [
    {
      id: 10,
      name: 'OpenSolen Architecture',
      description: 'Core design notes and specs',
      chat_count: 4,
      file_count: 2,
      updated_at: new Date().toISOString(),
    },
  ],
  recent_conversations: overrides.recent_conversations ?? [
    {
      id: 'conv-42',
      title: 'v1.5 Dashboard Plan',
      notebook_id: 10,
      notebook_name: 'OpenSolen Architecture',
      updated_at: new Date().toISOString(),
      message_count: 6,
    },
  ],
  recent_tasks: overrides.recent_tasks ?? [
    {
      id: 'task-1',
      name: 'Morning Digest',
      schedule_type: 'cron',
      enabled: true,
      last_status: 'completed',
      next_run_at: new Date(Date.now() + 3600_000).toISOString(),
      last_run_at: new Date(Date.now() - 3600_000).toISOString(),
    },
  ],
});

const makeProps = (): DashboardViewProps => ({
  isDark: true,
  refreshTrigger: 0,
  fallbackRouterOnline: true,
  onOpenLogoModal: vi.fn(),
  onStartAgentMode: vi.fn(),
  onStartDeepResearch: vi.fn(),
  onCreateNotebook: vi.fn(),
  onOpenCommandPalette: vi.fn(),
  onOpenMemoryDrawer: vi.fn(),
  onOpenKnowledgeDrawer: vi.fn(),
  onOpenConnectorsDrawer: vi.fn(),
  onOpenTasksDrawer: vi.fn(),
  onSelectNotebook: vi.fn(),
  onSelectConversation: vi.fn(),
});

describe('DashboardView', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('renders greeting, live health pills, counts, recent notebooks, conversations, and tasks', async () => {
    mockedFetchDashboardSummary.mockResolvedValueOnce(makeSummary());
    const props = makeProps();

    render(<DashboardView {...props} />);

    // Greeting is visible immediately
    expect(
      screen.getByRole('heading', { name: /Good (morning|afternoon|evening)/i })
    ).toBeInTheDocument();

    // Wait for dashboard summary to populate
    await screen.findByText('v1.5 Dashboard Plan');

    expect(screen.getByText('Router: Online')).toBeInTheDocument();
    expect(screen.getByText('MCP 2/3')).toBeInTheDocument();
    expect(screen.getByText('7 Notes')).toBeInTheDocument();
    expect(screen.getByText('v1.5.0')).toBeInTheDocument();

    // Counts in Knowledge & Vault snapshot
    expect(screen.getByText('12')).toBeInTheDocument();
    expect(screen.getByText('7')).toBeInTheDocument();
    expect(screen.getByText('5')).toBeInTheDocument();

    // Recent items
    expect(screen.getAllByText('OpenSolen Architecture').length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText('4c · 2f')).toBeInTheDocument();
    expect(screen.getByText('Morning Digest')).toBeInTheDocument();
    expect(screen.getByText('Completed')).toBeInTheDocument();

    // Pending approvals banner should NOT show when pending_approvals === 0
    expect(screen.queryByText(/approval.*waiting/i)).not.toBeInTheDocument();
  });

  it('shows conditional pending approvals banner when pending_approvals > 0 and opens TasksDrawer on click', async () => {
    mockedFetchDashboardSummary.mockResolvedValueOnce(
      makeSummary({
        counts: {
          conversations: 2,
          notebooks: 1,
          memory_notes: 1,
          vault_files: 1,
          active_tasks: 1,
          pending_approvals: 2,
        },
      })
    );
    const props = makeProps();

    render(<DashboardView {...props} />);

    const banner = await screen.findByText(
      /2 background task tool approvals waiting for your review/i
    );
    fireEvent.click(banner);
    expect(props.onOpenTasksDrawer).toHaveBeenCalledTimes(1);
  });

  it('triggers quick-launch callbacks for Agent Mode, Deep Research, New Notebook, Command Palette, and Memory Vault', async () => {
    mockedFetchDashboardSummary.mockResolvedValueOnce(makeSummary());
    const props = makeProps();

    render(<DashboardView {...props} />);
    await screen.findByText('v1.5 Dashboard Plan');

    fireEvent.click(screen.getByRole('button', { name: /Agent Mode/i }));
    expect(props.onStartAgentMode).toHaveBeenCalledTimes(1);

    fireEvent.click(screen.getByRole('button', { name: /Deep Research/i }));
    expect(props.onStartDeepResearch).toHaveBeenCalledTimes(1);

    fireEvent.click(screen.getByRole('button', { name: /New Notebook/i }));
    expect(props.onCreateNotebook).toHaveBeenCalledTimes(1);

    fireEvent.click(screen.getByRole('button', { name: /Command Search/i }));
    expect(props.onOpenCommandPalette).toHaveBeenCalledTimes(1);

    fireEvent.click(screen.getByRole('button', { name: /Memory Vault/i }));
    expect(props.onOpenMemoryDrawer).toHaveBeenCalledTimes(1);
  });

  it('fires selection handlers when clicking a recent Notebook or recent Conversation', async () => {
    mockedFetchDashboardSummary.mockResolvedValueOnce(makeSummary());
    const props = makeProps();

    render(<DashboardView {...props} />);
    await screen.findByText('v1.5 Dashboard Plan');

    fireEvent.click(screen.getByRole('button', { name: /OpenSolen Architecture.*4c · 2f/i }));
    expect(props.onSelectNotebook).toHaveBeenCalledWith(10);

    fireEvent.click(screen.getByRole('button', { name: /v1.5 Dashboard Plan/i }));
    expect(props.onSelectConversation).toHaveBeenCalledWith('conv-42');
  });

  it('degrades gracefully when dashboard fetch fails', async () => {
    mockedFetchDashboardSummary.mockRejectedValueOnce(new Error('Network offline'));
    const props = makeProps();

    render(<DashboardView {...props} />);

    await waitFor(() => {
      expect(
        screen.getByText(/Dashboard metrics are currently unavailable/i)
      ).toBeInTheDocument();
    });

    // Quick-launch cards still work even when summary fails
    fireEvent.click(screen.getByRole('button', { name: /Agent Mode/i }));
    expect(props.onStartAgentMode).toHaveBeenCalledTimes(1);
  });

  it('renders the Terminal Sandbox status pill for Docker, WSL2, and Local modes', async () => {
    mockedFetchDashboardSummary.mockResolvedValueOnce(
      makeSummary({
        health: {
          backend: 'ok',
          version: '1.9.0',
          router: 'online',
          mcp_servers: { enabled: 2, connected: 2, total: 2 },
          terminal_isolation: {
            configured_mode: 'auto',
            effective_mode: 'docker',
            docker_available: true,
            wsl_available: false,
          },
        },
      })
    );

    const props = makeProps();
    const { unmount } = render(<DashboardView {...props} />);
    const dockerPill = await screen.findByTestId('dashboard-sandbox-pill');
    expect(dockerPill).toHaveTextContent('Sandbox: Docker');
    expect(dockerPill).toHaveAttribute(
      'title',
      expect.stringContaining('Docker: available')
    );
    unmount();

    mockedFetchDashboardSummary.mockResolvedValueOnce(
      makeSummary({
        health: {
          backend: 'ok',
          version: '1.9.0',
          router: 'online',
          mcp_servers: { enabled: 2, connected: 2, total: 2 },
          terminal_isolation: {
            configured_mode: 'wsl',
            effective_mode: 'wsl',
            docker_available: false,
            wsl_available: true,
          },
        },
      })
    );

    const { unmount: unmountWsl } = render(<DashboardView {...props} />);
    const wslPill = await screen.findByTestId('dashboard-sandbox-pill');
    expect(wslPill).toHaveTextContent('Sandbox: WSL2');
    expect(wslPill).toHaveAttribute(
      'title',
      expect.stringContaining('WSL2: available')
    );
    unmountWsl();

    mockedFetchDashboardSummary.mockResolvedValueOnce(
      makeSummary({
        health: {
          backend: 'ok',
          version: '1.9.0',
          router: 'online',
          mcp_servers: { enabled: 2, connected: 2, total: 2 },
          terminal_isolation: {
            configured_mode: 'local',
            effective_mode: 'local',
            docker_available: false,
            wsl_available: false,
          },
        },
      })
    );

    render(<DashboardView {...props} />);
    const localPill = await screen.findByTestId('dashboard-sandbox-pill');
    expect(localPill).toHaveTextContent('Sandbox: Local');
  });
});
