import React from 'react';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, fireEvent, waitFor, cleanup } from '@testing-library/react';
import { act } from 'react';

import App from '../App';
import { sanitizeMermaidCode } from '../components/MarkdownMessage';
import {
  RIGHT_PANE_WIDTH_STORAGE_KEY,
  RIGHT_PANE_MIN_PCT,
  RIGHT_PANE_MAX_PCT,
} from '../components/SplitPaneResizer';
import * as opensolenApi from '../api/opensolen';

describe('Task O Fixes: Drag-Drop Overlay, Mermaid Sanitizer, Per-Chat Right Pane Scoping & Resizable Split-Pane Divider', () => {
  beforeEach(() => {
    window.localStorage.clear();
    window.sessionStorage.clear();
    vi.restoreAllMocks();
    if (typeof globalThis.ResizeObserver === 'undefined') {
      globalThis.ResizeObserver = class ResizeObserver {
        observe() {}
        unobserve() {}
        disconnect() {}
      };
    }
  });

  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
  });

  function mockAppBootApis(overrides?: {
    conversations?: opensolenApi.ConversationSummary[];
    conversationDetails?: Record<string, opensolenApi.ConversationDetail>;
  }) {
    vi.spyOn(opensolenApi, 'fetchAuthStatus').mockResolvedValue({
      auth_enabled: false,
      authenticated: true,
      localhost_bypass: true,
    });
    vi.spyOn(opensolenApi, 'fetchModels').mockResolvedValue({
      models: [{ id: 'auto', owned_by: 'Model Router' }],
      default: 'auto',
      online: true,
      error: null,
    });
    vi.spyOn(opensolenApi, 'fetchConversations').mockResolvedValue(
      overrides?.conversations ?? []
    );
    if (overrides?.conversationDetails) {
      const details = overrides.conversationDetails;
      vi.spyOn(opensolenApi, 'fetchConversation').mockImplementation(async (convId: string) => {
        if (details[convId]) return details[convId];
        return {
          id: convId,
          title: 'Chat',
          assistant: 'auto',
          created_at: '2026-12-25T09:00:00Z',
          updated_at: '2026-12-25T09:00:00Z',
          last_activity_at: '2026-12-25T09:00:00Z',
          notebook_id: null,
          messages: [],
        } as unknown as opensolenApi.ConversationDetail;
      });
    }
    vi.spyOn(opensolenApi, 'fetchActiveStreamIds').mockResolvedValue([]);
    vi.spyOn(opensolenApi, 'fetchAssistants').mockResolvedValue([
      { id: 'auto', name: 'Auto', description: 'Auto mode', model: 'auto', temperature: 0.4 },
    ]);
    vi.spyOn(opensolenApi, 'fetchMemoryStatus').mockResolvedValue({
      connected: true,
      tool_count: 2,
      tools: [],
      url: 'http://127.0.0.1:8000/mcp',
      last_error: null,
    } as unknown as opensolenApi.MemoryStatus);
    vi.spyOn(opensolenApi, 'fetchKnowledgeSources').mockResolvedValue([]);
    vi.spyOn(opensolenApi, 'fetchToolServers').mockResolvedValue([]);
    vi.spyOn(opensolenApi, 'fetchNotebooks').mockResolvedValue([]);
    vi.spyOn(opensolenApi, 'fetchRetentionStatus').mockResolvedValue({
      ttl_days: 7,
      ephemeral_sources: 0,
      permanent_sources: 0,
    } as unknown as opensolenApi.RetentionStatus);
    vi.spyOn(opensolenApi, 'fetchTasks').mockResolvedValue([]);
    vi.spyOn(opensolenApi, 'fetchTaskPendingApprovals').mockResolvedValue([]);
    vi.spyOn(opensolenApi, 'getOnboardingStatus').mockResolvedValue({
      completed: true,
      skipped_demo: false,
      onboarding_path: 'free_router',
    } as unknown as opensolenApi.OnboardingStatus);
    vi.spyOn(opensolenApi, 'listPacks').mockResolvedValue({
      manifest_version: '1',
      disk: { free_bytes: 1024, total_bytes: 2048 },
      packs: [],
    } as unknown as opensolenApi.PacksListResponse);
    vi.spyOn(opensolenApi, 'listPersonas').mockResolvedValue([]);
    vi.spyOn(opensolenApi, 'fetchTerminalStatus').mockResolvedValue({
      configured_mode: 'local',
      effective_mode: 'local',
      recovery_required: false,
      reason: '',
      docker_available: false,
      wsl_available: false,
      available_wsl_distros: [],
    } as unknown as opensolenApi.TerminalIsolationStatus);
    vi.spyOn(opensolenApi, 'getSettings').mockResolvedValue({
      general: {
        theme: 'dark',
        density: 'comfortable',
        language: 'auto',
        workspace_dir: 'D:\\Projects\\OpenSolen',
        recent_workspace_folders: ['D:\\Projects\\OpenSolen'],
        onboarding_completed: true,
        skipped_demo: false,
        onboarding_path: 'free_router',
      },
      models: {
        default_model: 'auto',
        quick_model: 'auto',
        model_routing_enabled: true,
        active_provider: 'free_router',
        ollama_base_url: 'http://127.0.0.1:11434',
        lmstudio_base_url: 'http://127.0.0.1:1234/v1',
        custom_provider_name: '',
        custom_base_url: '',
      },
      voice: {
        tts_provider: 'local',
        tts_default_en_voice: 'af_heart',
        tts_default_fa_voice: 'fa_IR-amir-medium',
        tts_idle_ttl_seconds: 300,
        tts_auto_read: false,
      },
      packs: {
        rag_enabled: true,
        rag_top_k: 5,
        rag_max_distance: 1.0,
        playwright_enabled: false,
        pdf_direct_read_max_tokens: 12000,
      },
      connectors: {
        search_provider: 'duckduckgo',
        duckduckgo_label: 'DuckDuckGo',
        searxng_url: '',
        terminal_isolation_mode: 'local',
        terminal_docker_image: 'python:3.12-slim',
        terminal_docker_network: 'none',
        terminal_docker_memory: '512m',
        terminal_docker_cpus: 1,
        terminal_docker_pids_limit: 64,
        terminal_wsl_distro: '',
      },
      privacy: {
        telemetry_enabled: false,
        ephemeral_ttl_days: 7,
      },
    } as unknown as Awaited<ReturnType<typeof opensolenApi.getSettings>>);
  }

  it('1. Dropping a file immediately clears the drag-and-drop overlay even while upload is pending or fails', async () => {
    mockAppBootApis();

    // Never-resolving upload promise simulates an in-flight/slow upload
    let rejectUpload!: (reason?: unknown) => void;
    const pendingUpload = new Promise<opensolenApi.KnowledgeUploadResponse>((_res, rej) => {
      rejectUpload = rej;
    });
    const uploadSpy = vi
      .spyOn(opensolenApi, 'uploadKnowledgeFile')
      .mockReturnValue(pendingUpload);

    render(<App />);
    const mainCanvas = await screen.findByTestId('chat-main-canvas');

    // Drag enter shows the overlay
    fireEvent.dragEnter(mainCanvas, { dataTransfer: { types: ['Files'] } });
    expect(screen.getByTestId('canvas-drop-overlay')).toBeInTheDocument();

    // Drop immediately clears the overlay BEFORE the upload settles
    const testFile = new File(['hello'], 'notes.txt', { type: 'text/plain' });
    fireEvent.drop(mainCanvas, {
      dataTransfer: { types: ['Files'], files: [testFile] },
    });
    expect(screen.queryByTestId('canvas-drop-overlay')).toBeNull();
    expect(uploadSpy).toHaveBeenCalledTimes(1);

    // Rejecting upload never brings overlay back
    await act(async () => {
      rejectUpload(new Error('Network error'));
      await Promise.resolve();
    });
    expect(screen.queryByTestId('canvas-drop-overlay')).toBeNull();

    // Clicking the overlay or pressing Escape also dismisses it immediately
    fireEvent.dragEnter(mainCanvas, { dataTransfer: { types: ['Files'] } });
    const overlay = screen.getByTestId('canvas-drop-overlay');
    fireEvent.click(overlay);
    expect(screen.queryByTestId('canvas-drop-overlay')).toBeNull();

    fireEvent.dragEnter(mainCanvas, { dataTransfer: { types: ['Files'] } });
    expect(screen.getByTestId('canvas-drop-overlay')).toBeInTheDocument();
    fireEvent.keyDown(window, { key: 'Escape' });
    expect(screen.queryByTestId('canvas-drop-overlay')).toBeNull();
  });

  it('2. sanitizeMermaidCode cleanly quotes real-world LLM flowchart node & edge labels', () => {
    const raw = [
      'flowchart TD',
      '  A[User] -->|Writes prompt| B[OpenSolen Frontend (React/TS)]',
      '  B -->|POST /api/chat/stream (prompt, settings)| C[FastAPI Endpoint /v1/chat]',
      '  D -->|Normalized request| E[ModelRouter.dispatch(request)]',
      '  G -->|Inject context: system prompt + memory| H[Memory/RAG/Files]',
      '  S[[Subroutine Node]] --> DB[(SQLite DB)]',
    ].join('\n');

    const sanitized = sanitizeMermaidCode(raw);

    expect(sanitized).toContain('A[User]');
    expect(sanitized).toContain('B["OpenSolen Frontend (React/TS)"]');
    expect(sanitized).toContain('-->|"POST /api/chat/stream (prompt, settings)"|');
    expect(sanitized).toContain('C["FastAPI Endpoint /v1/chat"]');
    expect(sanitized).toContain('E["ModelRouter.dispatch(request)"]');
    expect(sanitized).toContain('-->|"Inject context: system prompt + memory"|');
    expect(sanitized).toContain('H["Memory/RAG/Files"]');
    // Preserve subroutine and cylinder syntax untouched
    expect(sanitized).toContain('S[[Subroutine Node]]');
    expect(sanitized).toContain('DB[(SQLite DB)]');
  });

  it('3. Switching activeConvId or clicking New Chat closes an open ResearchReportPane and resize separator adjusts width cleanly', async () => {
    const reportPayload: opensolenApi.ResearchReport = {
      plan_id: 'plan-a',
      title: 'Quantum Computing 2026',
      summary: "I've completed your research.",
      markdown: '# Quantum Computing 2026\n\n## Overview\n\nKey findings.',
      used_sources: [],
      browsed_sources: [],
      total_scanned: 5,
      headings: [{ id: 'overview', level: 2, text: 'Overview' }],
      completed_at: '2026-12-25T09:00:00Z',
    };

    const convA: opensolenApi.ConversationSummary = {
      id: 'conv-a',
      title: 'Chat A Research',
      assistant: 'research',
      created_at: '2026-12-25T09:00:00Z',
      updated_at: '2026-12-25T09:00:00Z',
      last_activity_at: '2026-12-25T09:00:00Z',
      notebook_id: null,
    };
    const convB: opensolenApi.ConversationSummary = {
      id: 'conv-b',
      title: 'Chat B Casual',
      assistant: 'auto',
      created_at: '2026-12-25T08:00:00Z',
      updated_at: '2026-12-25T08:00:00Z',
      last_activity_at: '2026-12-25T08:00:00Z',
      notebook_id: null,
    };

    mockAppBootApis({
      conversations: [convA, convB],
      conversationDetails: {
        'conv-a': {
          ...convA,
          messages: [
            {
              id: 1,
              conversation_id: 'conv-a',
              role: 'user',
              content: 'Research quantum computing',
              created_at: '2026-12-25T09:00:00Z',
            },
            {
              id: 2,
              conversation_id: 'conv-a',
              role: 'assistant',
              content: "I've completed your research.",
              created_at: '2026-12-25T09:01:00Z',
              metadata: {
                research_report: reportPayload,
                report_ready: true,
              },
            },
          ],
        } as unknown as opensolenApi.ConversationDetail,
        'conv-b': {
          ...convB,
          messages: [
            {
              id: 3,
              conversation_id: 'conv-b',
              role: 'user',
              content: 'Hello from Chat B',
              created_at: '2026-12-25T08:00:00Z',
            },
          ],
        } as unknown as opensolenApi.ConversationDetail,
      },
    });

    render(<App />);

    // Open Chat A
    const chatAButton = await screen.findByText('Chat A Research');
    fireEvent.click(chatAButton);

    // Click "Open" research report card button to open ResearchReportPane
    const openReportBtn = await screen.findByTestId('open-research-report-btn');
    fireEvent.click(openReportBtn);

    await screen.findByTestId('research-report-pane');

    // Verify resizable split-pane divider adjusts width via keyboard & pointer within clamped bounds
    const separator = screen.getByRole('separator', { name: /resize side panel/i });
    expect(separator).toHaveAttribute('aria-orientation', 'vertical');
    expect(separator).toHaveAttribute('aria-valuemin', String(RIGHT_PANE_MIN_PCT));
    expect(separator).toHaveAttribute('aria-valuemax', String(RIGHT_PANE_MAX_PCT));
    expect(separator).toHaveAttribute('aria-valuenow', '48');

    fireEvent.keyDown(separator, { key: 'ArrowLeft' });
    expect(separator).toHaveAttribute('aria-valuenow', '52');
    expect(window.localStorage.getItem(RIGHT_PANE_WIDTH_STORAGE_KEY)).toBe('52');

    fireEvent.keyDown(separator, { key: 'ArrowRight' });
    expect(separator).toHaveAttribute('aria-valuenow', '48');

    // Pointer drag clamping test (extreme left -> clamped to 72, extreme right -> clamped to 30)
    fireEvent.pointerDown(separator, { pointerId: 1, clientX: 600 });
    fireEvent.pointerMove(separator, { pointerId: 1, clientX: 10 });
    expect(separator).toHaveAttribute('aria-valuenow', String(RIGHT_PANE_MAX_PCT));
    fireEvent.pointerMove(separator, { pointerId: 1, clientX: 1250 });
    expect(separator).toHaveAttribute('aria-valuenow', String(RIGHT_PANE_MIN_PCT));
    fireEvent.pointerUp(separator, { pointerId: 1 });

    // Switch to Chat B -> ResearchReportPane MUST close immediately
    const chatBButton = screen.getByText('Chat B Casual');
    fireEvent.click(chatBButton);
    await waitFor(() => {
      expect(screen.queryByTestId('research-report-pane')).toBeNull();
    });

    // Re-open Chat A & report, then click New Chat -> ResearchReportPane MUST close immediately
    fireEvent.click(screen.getByText('Chat A Research'));
    const openReportAgain = await screen.findByTestId('open-research-report-btn');
    fireEvent.click(openReportAgain);
    await screen.findByTestId('research-report-pane');

    const newChatBtn = screen.getByRole('button', { name: /new chat/i });
    fireEvent.click(newChatBtn);
    await waitFor(() => {
      expect(screen.queryByTestId('research-report-pane')).toBeNull();
    });
  });
});
