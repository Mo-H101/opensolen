import React from 'react';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, fireEvent, waitFor, cleanup } from '@testing-library/react';
import { act } from 'react';

import App from '../App';
import { Composer } from '../components/Composer';
import { ChatHeader } from '../components/ChatHeader';
import * as opensolenApi from '../api/opensolen';

describe('Task N Fixes: Chat/Task Toggle, Folder Picker, Drag-and-Drop, Clean Composer & Model Router Labels', () => {
  beforeEach(() => {
    window.localStorage.clear();
    window.sessionStorage.clear();
    vi.restoreAllMocks();
  });

  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
  });

  function mockAppBootApis() {
    vi.spyOn(opensolenApi, 'fetchAuthStatus').mockResolvedValue({
      auth_enabled: false,
      authenticated: true,
      localhost_bypass: true,
    });
    vi.spyOn(opensolenApi, 'fetchModels').mockResolvedValue({
      models: [
        { id: 'auto', owned_by: 'freellmapi' },
        { id: 'llama-3.3-70b', owned_by: 'freellmapi' },
      ],
      default: 'auto',
      online: true,
      error: null,
    });
    vi.spyOn(opensolenApi, 'fetchConversations').mockResolvedValue([]);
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
        recent_workspace_folders: ['D:\\Projects\\OpenSolen', 'D:\\Projects\\Notes'],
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
        terminal_wsl_distro: '',
        mcp_servers_readonly: true,
      },
      privacy: {
        telemetry_enabled: false,
        catalog_sync_disabled: false,
        remote_access_enabled: false,
        opensolen_host: '127.0.0.1',
        opensolen_port: 8080,
        opensolen_tailscale_hostname: '',
        opensolen_lan_host: '',
        opensolen_auth_localhost_bypass: true,
      },
      data: {
        ephemeral_file_ttl_days: 7,
        auto_backup_enabled: false,
      },
      about: {
        telemetry_enabled: false,
        catalog_sync_disabled: false,
      },
      secrets: {},
    } as unknown as opensolenApi.SettingsPayload);
  }

  it('1. New Chat renders Chat | Task toggle; switching to Task shows heading, placeholder, and Folder picker', async () => {
    mockAppBootApis();

    render(<App />);

    await waitFor(() => {
      expect(screen.getByText('What can I help you with?')).toBeTruthy();
    });
    expect(screen.getByPlaceholderText('Ask OpenSolen')).toBeTruthy();
    expect(screen.queryByTestId('composer-folder-picker')).toBeNull();

    const toggle = screen.getByTestId('chat-task-toggle');
    const taskBtn = toggle.querySelector('button:nth-of-type(2)') as HTMLButtonElement;
    expect(taskBtn.textContent).toBe('Task');

    fireEvent.click(taskBtn);

    expect(screen.getByText('What can I tackle for you?')).toBeTruthy();
    expect(screen.getByPlaceholderText('Describe a task')).toBeTruthy();
    const folderPicker = screen.getByTestId('composer-folder-picker');
    expect(folderPicker).toBeTruthy();
    expect(folderPicker.textContent).toContain('OpenSolen');
  });

  it('2. Drag-and-drop onto the chat canvas routes images and documents to upload handlers cleanly', async () => {
    mockAppBootApis();

    const uploadDocSpy = vi.spyOn(opensolenApi, 'uploadKnowledgeFile').mockResolvedValue({
      source_id: 'src-doc-1',
      file_id: 'file-doc-1',
      status: 'ready',
      display_name: 'architecture.md',
      page_count: 1,
      chunk_count: 1,
      deduplicated: false,
    } as unknown as opensolenApi.KnowledgeUploadResponse);
    const uploadImgSpy = vi.spyOn(opensolenApi, 'uploadImageFile').mockResolvedValue({
      file_id: 'img-1',
      filename: 'diagram.png',
      mime_type: 'image/png',
      size: 128,
      url: '/api/files/img-1/content',
    });

    render(<App />);

    await waitFor(() => {
      expect(screen.getByTestId('chat-main-canvas')).toBeTruthy();
    });

    const canvas = screen.getByTestId('chat-main-canvas');
    const mdFile = new File(['# Hello'], 'architecture.md', { type: 'text/markdown' });
    const pngFile = new File([new Uint8Array([137, 80, 78, 71])], 'diagram.png', {
      type: 'image/png',
    });

    fireEvent.dragEnter(canvas, {
      dataTransfer: { types: ['Files'], files: [mdFile, pngFile] },
    });
    expect(screen.getByTestId('canvas-drop-overlay')).toBeTruthy();

    await act(async () => {
      fireEvent.drop(canvas, {
        dataTransfer: { types: ['Files'], files: [mdFile, pngFile] },
      });
    });

    await waitFor(() => {
      expect(uploadDocSpy).toHaveBeenCalledTimes(1);
      expect(uploadImgSpy).toHaveBeenCalledTimes(1);
    });
    expect(uploadDocSpy.mock.calls[0][0].name).toBe('architecture.md');
    expect(uploadImgSpy.mock.calls[0][0].name).toBe('diagram.png');
  });

  it('3. Composer hides standalone Web Search pill by default and keeps Force Web Search inside + menu', async () => {
    const ref = React.createRef<HTMLTextAreaElement>();
    const onToggleWebSearch = vi.fn();

    render(
      <Composer
        isDark
        input=""
        onInputChange={vi.fn()}
        textareaRef={ref}
        isGenerating={false}
        uploadingKnowledge={false}
        agentMode={false}
        onToggleAgentMode={vi.fn()}
        webSearch={false}
        onToggleWebSearch={onToggleWebSearch}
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
        assistants={[{ id: 'auto', name: 'Auto', description: 'Auto', model: 'auto', temperature: 0.4 }]}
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

    expect(screen.queryByRole('button', { name: /^Web Search$/i })).toBeNull();

    fireEvent.click(screen.getByLabelText('Open composer options'));
    const forceWebSearchBtn = await screen.findByTestId('composer-force-web-search-option');
    expect(forceWebSearchBtn.textContent).toContain('Force Web Search');
    fireEvent.click(forceWebSearchBtn);
    expect(onToggleWebSearch).toHaveBeenCalledTimes(1);
  });

  it('4. ChatHeader model selector renders Auto Routing / Groq with zero FREELLMAPI or freellmapi strings', async () => {
    render(
      <ChatHeader
        isDark
        sidebarOpen
        onOpenSidebar={vi.fn()}
        onOpenMobileDrawer={vi.fn()}
        models={[
          { id: 'auto', owned_by: 'freellmapi' },
          { id: 'groq/llama-3.3-70b-versatile', owned_by: 'Groq', platform: 'groq', provider_label: 'Groq' },
        ]}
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
    );

    fireEvent.click(screen.getByLabelText(/Model selector:/i));

    await waitFor(() => {
      expect(screen.getByText('Auto Routing')).toBeTruthy();
    });
    expect(screen.getByText('Provider: Groq')).toBeTruthy();
    expect(document.body.textContent || '').not.toMatch(/freellmapi/i);
  });
});
