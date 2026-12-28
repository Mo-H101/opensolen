import React from 'react';
import { describe, expect, it, vi, beforeEach } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { LiveBrowserPane } from '../components/LiveBrowserPane';
import { ChatHeader } from '../components/ChatHeader';
import type { ModelItem } from '../api/opensolen';

const {
  mockFetchConversationBrowserState,
  mockSaveConversationBrowserState,
  mockFetchBrowserState,
  mockStreamBrowserEvents,
  mockSendBrowserInput,
  mockCloseBrowserLive,
  mockEmbeddedBrowserNavigate,
} = vi.hoisted(() => ({
  mockFetchConversationBrowserState: vi.fn(),
  mockSaveConversationBrowserState: vi.fn(),
  mockFetchBrowserState: vi.fn(),
  mockStreamBrowserEvents: vi.fn(),
  mockSendBrowserInput: vi.fn(),
  mockCloseBrowserLive: vi.fn(),
  mockEmbeddedBrowserNavigate: vi.fn(),
}));

vi.mock('../api/opensolen', async () => {
  const actual = await vi.importActual<typeof import('../api/opensolen')>('../api/opensolen');
  return {
    ...actual,
    fetchConversationBrowserState: mockFetchConversationBrowserState,
    saveConversationBrowserState: mockSaveConversationBrowserState,
    fetchBrowserState: mockFetchBrowserState,
    streamBrowserEvents: mockStreamBrowserEvents,
    sendBrowserInput: mockSendBrowserInput,
    closeBrowserLive: mockCloseBrowserLive,
  };
});

vi.mock('../api/desktopIpc', () => ({
  isTauriDesktop: () => false,
  openEmbeddedBrowser: vi.fn(),
  closeEmbeddedBrowser: vi.fn().mockResolvedValue(undefined),
  embeddedBrowserNavigate: mockEmbeddedBrowserNavigate.mockResolvedValue(undefined),
  embeddedBrowserNavAction: vi.fn().mockResolvedValue(undefined),
  setEmbeddedBrowserBounds: vi.fn().mockResolvedValue(undefined),
  setEmbeddedBrowserVisible: vi.fn().mockResolvedValue(undefined),
  listenEmbeddedBrowserNavigated: vi.fn().mockResolvedValue(() => {}),
}));

describe('Pass 3 — Persistent Live Browser History & Model Picker Polish', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    window.localStorage.clear();
    mockFetchBrowserState.mockResolvedValue({
      conversation_id: 'conv-browser-1',
      active: true,
      url: '',
      title: '',
      viewport_width: 1280,
      viewport_height: 720,
      control_mode: 'user',
      status: 'idle',
      agent_browsing: false,
      status_text: '',
      updated_at: '2026-01-01T00:00:00Z',
    });
    mockStreamBrowserEvents.mockResolvedValue(undefined);
    mockCloseBrowserLive.mockResolvedValue({ ok: true, state: {} });
    mockSaveConversationBrowserState.mockImplementation(async (convId, payload) => ({
      conversation_id: convId,
      current_url: payload.current_url || '',
      current_title: payload.current_title || '',
      history: payload.history || [],
      history_index: payload.history_index ?? -1,
      is_open: payload.is_open ?? true,
      updated_at: '2026-01-01T00:00:00Z',
    }));
    mockSendBrowserInput.mockImplementation(async (payload) => ({
      ok: true,
      state: {
        conversation_id: payload.conversation_id,
        active: true,
        url: payload.url || 'https://example.com',
        title: 'Example Page',
        viewport_width: 1280,
        viewport_height: 720,
        control_mode: 'user',
        status: 'idle',
        agent_browsing: false,
        status_text: '',
        updated_at: '2026-01-01T00:00:00Z',
      },
    }));
  });

  it('restores saved conversation URL and history, supports History dropdown jump & Clear, and persists is_open=false on close', async () => {
    mockFetchConversationBrowserState.mockResolvedValue({
      conversation_id: 'conv-browser-1',
      current_url: 'https://www.amazon.com/dp/B001',
      current_title: 'Amazon Product',
      history: [
        {
          url: 'https://www.amazon.com',
          title: 'Amazon Home',
          visited_at: '2026-01-01T00:00:00Z',
          source: 'agent',
        },
        {
          url: 'https://www.amazon.com/dp/B001',
          title: 'Amazon Product',
          visited_at: '2026-01-01T00:01:00Z',
          source: 'user',
        },
      ],
      history_index: 1,
      is_open: true,
      updated_at: '2026-01-01T00:01:00Z',
    });

    const onClose = vi.fn();
    render(
      <LiveBrowserPane
        conversationId="conv-browser-1"
        isDark={true}
        onClose={onClose}
      />
    );

    // Restores saved URL instead of DuckDuckGo
    await waitFor(() => {
      expect((screen.getByTestId('browser-url-input') as HTMLInputElement).value).toBe(
        'https://www.amazon.com/dp/B001'
      );
    });

    // Open History dropdown and verify both entries appear
    fireEvent.click(screen.getByTestId('browser-history-btn'));
    expect(screen.getByTestId('browser-history-menu')).toBeInTheDocument();
    expect(screen.getByText('Amazon Home')).toBeInTheDocument();
    expect(screen.getByText('Amazon Product')).toBeInTheDocument();

    // Jump back to entry 0
    fireEvent.click(screen.getByTestId('browser-history-item-0'));
    await waitFor(() => {
      expect((screen.getByTestId('browser-url-input') as HTMLInputElement).value).toBe(
        'https://www.amazon.com'
      );
    });

    // Clear history
    fireEvent.click(screen.getByTestId('browser-history-btn'));
    fireEvent.click(screen.getByTestId('browser-history-clear-btn'));
    await waitFor(() => {
      expect(mockSaveConversationBrowserState).toHaveBeenCalledWith(
        'conv-browser-1',
        expect.objectContaining({ history: [], history_index: -1, is_open: true })
      );
    });

    // Closing the pane persists is_open: false without wiping current_url
    fireEvent.click(screen.getByTestId('live-browser-close-btn'));
    expect(mockSaveConversationBrowserState).toHaveBeenCalledWith(
      'conv-browser-1',
      expect.objectContaining({
        current_url: 'https://www.amazon.com',
        is_open: false,
      })
    );
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it('shows visible per-row status pills and deduplicates Auto Router concrete alias rows in Model Picker', () => {
    window.localStorage.setItem('opensolen.modelPicker.readyOnly', 'false');
    const models: ModelItem[] = [
      { id: 'auto', name: 'Auto Router', owned_by: 'OpenSolen Auto Router', platform: 'auto', execution_status: 'ready' },
      // Duplicate unqualified alias that should be deduplicated because groq owns it
      { id: 'openai/gpt-oss-120b', name: 'openai/gpt-oss-120b', owned_by: 'Model Router', platform: 'auto', execution_status: 'ready' },
      { id: 'groq:openai/gpt-oss-120b', name: 'gpt-oss-120b', owned_by: 'Groq', platform: 'groq', provider_label: 'Groq', execution_status: 'ready' },
      { id: 'google:gemini-2.5-flash', name: 'Gemini 2.5 Flash', owned_by: 'Google AI Studio', platform: 'google', provider_label: 'Google AI Studio', execution_status: 'cooldown', cooldown_label: '5m' },
      { id: 'nvidia:llama-3.3', name: 'Llama 3.3', owned_by: 'NVIDIA NIM', platform: 'nvidia', provider_label: 'NVIDIA NIM', execution_status: 'paused' },
      { id: 'mistral:bad-model', name: 'Bad Model', owned_by: 'Mistral', platform: 'mistral', provider_label: 'Mistral', execution_status: 'invalid' },
      { id: 'ollama:llama3.2', name: 'Llama 3.2 Cloud', owned_by: 'Ollama Cloud', platform: 'ollama', provider_label: 'Ollama Cloud', execution_status: 'needs_key' },
    ];

    render(
      <ChatHeader
        isDark={true}
        sidebarOpen={true}
        onOpenSidebar={vi.fn()}
        onOpenMobileDrawer={vi.fn()}
        models={models}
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

    fireEvent.click(screen.getByRole('button', { name: /Model selector/i }));

    // Duplicate unqualified alias must NOT be rendered
    expect(screen.queryByTestId('model-origin-badge-openai/gpt-oss-120b')).not.toBeInTheDocument();

    // Every concrete model row has a visible accessible status pill
    expect(screen.getByTestId('model-status-pill-groq:openai/gpt-oss-120b')).toHaveTextContent('Ready');
    expect(screen.getByTestId('model-status-pill-google:gemini-2.5-flash')).toHaveTextContent('Cooldown · 5m');
    expect(screen.getByTestId('model-status-pill-nvidia:llama-3.3')).toHaveTextContent('Paused');
    expect(screen.getByTestId('model-status-pill-mistral:bad-model')).toHaveTextContent('Invalid');
    expect(screen.getByTestId('model-status-pill-ollama:llama3.2')).toHaveTextContent('Needs Key');
  });
});
