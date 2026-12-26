import React, { useRef, useState } from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import * as opensolenApi from '../api/opensolen';
import { Composer } from '../components/Composer';
import { FirstRunWizard } from '../components/FirstRunWizard';

const MOCK_PROBES: opensolenApi.HostProbesResponse = {
  recommended_path: 'free_router',
  probes: {
    ollama: { available: false, models: [], base_url: 'http://localhost:11434' },
    lmstudio: { available: false, models: [], base_url: 'http://localhost:1234/v1' },
    docker: { available: false },
    wsl2: { available: false, default_distro: null },
    tailscale: { available: false, hostname: null, https_ready: false },
  },
  timeout_ms: 1500,
};

const EXPECTED_PROVIDER_LINKS: Array<{ label: RegExp; url: string }> = [
  { label: /Get Groq Key/i, url: 'https://console.groq.com/keys' },
  { label: /Get NVIDIA NIM Key/i, url: 'https://build.nvidia.com/' },
  { label: /Get Google AI Studio Key/i, url: 'https://aistudio.google.com/apikey' },
  { label: /Get OpenRouter Key/i, url: 'https://openrouter.ai/keys' },
];

describe('Task AF — Simple Chat Interface Default & External Setup Links', () => {
  beforeEach(() => {
    vi.spyOn(opensolenApi, 'getOnboardingProbes').mockResolvedValue(MOCK_PROBES);
    vi.spyOn(opensolenApi, 'listPacks').mockResolvedValue({
      manifest_version: 1,
      packs: [],
      disk: {
        total_bytes: 500_000_000_000,
        used_bytes: 200_000_000_000,
        free_bytes: 300_000_000_000,
        reserve_bytes: 524_288_000,
      },
    });
  });

  afterEach(() => {
    vi.restoreAllMocks();
    const win = window as unknown as Record<string, unknown>;
    delete win.__TAURI__;
    delete win.__TAURI_INTERNALS__;
  });

  it('defaults Composer to Simple Chat Interface enabled (hiding footer pill) and shows pill when disabled', () => {
    const ComposerHarness: React.FC<{ simplify?: boolean }> = ({ simplify }) => {
      const [val, setVal] = useState('');
      const ref = useRef<HTMLTextAreaElement>(null);
      return (
        <Composer
          isDark
          input={val}
          onInputChange={setVal}
          textareaRef={ref}
          isGenerating={false}
          uploadingKnowledge={false}
          agentMode={false}
          onToggleAgentMode={vi.fn()}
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
          personas={[]}
          selectedAssistant="general-assistant"
          onSelectAssistant={vi.fn()}
          onToggleAttachSource={vi.fn()}
          onUploadKnowledgeFiles={vi.fn()}
          onRefreshKnowledgeSources={vi.fn()}
          onOpenKnowledgeDrawer={vi.fn()}
          selectedModelId="groq/llama-3.3-70b"
          contextFillPct={35}
          lastTurnTokens={1200}
          onSend={vi.fn()}
          onStop={vi.fn()}
          {...(simplify !== undefined ? { simplifyChatControls: simplify } : {})}
        />
      );
    };

    // Default prop -> simplified on -> footer metrics pill hidden, essentials still present
    const { rerender } = render(<ComposerHarness />);
    expect(screen.queryByTestId('composer-footer-metrics-pill')).not.toBeInTheDocument();
    expect(screen.getByRole('textbox')).toBeInTheDocument();
    expect(screen.getByLabelText('Send message')).toBeInTheDocument();

    // Explicitly toggling off -> reveals footer metrics pill
    rerender(<ComposerHarness simplify={false} />);
    expect(screen.getByTestId('composer-footer-metrics-pill')).toBeInTheDocument();
    expect(screen.getByTestId('composer-footer-metrics-pill')).toHaveTextContent('35% ctx');
  });

  it('routes every "Get ... API Key" link in FirstRunWizard through Tauri open_external_url in desktop mode', async () => {
    const invokeMock = vi.fn().mockResolvedValue(undefined);
    (window as unknown as Record<string, unknown>).__TAURI__ = {
      core: { invoke: invokeMock },
    };

    render(
      <FirstRunWizard
        isOpen
        onClose={vi.fn()}
        onCompleted={vi.fn()}
        theme="dark"
        palette="atelier-clay"
        onSetTheme={vi.fn()}
        onSetPalette={vi.fn()}
      />
    );

    // Step 1 renders Choose Your AI directly
    await waitFor(() => {
      expect(screen.getByRole('link', { name: /Get Groq Key/i })).toBeInTheDocument();
    });

    for (const { label } of EXPECTED_PROVIDER_LINKS) {
      const link = screen.getByRole('link', { name: label });
      expect(link).toHaveAttribute('target', '_blank');
      expect(link).toHaveAttribute('rel', 'noopener noreferrer');
      fireEvent.click(link);
    }

    await waitFor(() => {
      expect(invokeMock).toHaveBeenCalledTimes(EXPECTED_PROVIDER_LINKS.length);
    });

    for (const { url } of EXPECTED_PROVIDER_LINKS) {
      expect(invokeMock).toHaveBeenCalledWith('open_external_url', { url });
    }
  });

  it('routes OpenRouter Privacy Settings link through Tauri open_external_url when policy blocked', async () => {
    const invokeMock = vi.fn().mockResolvedValue(undefined);
    (window as unknown as Record<string, unknown>).__TAURI__ = {
      core: { invoke: invokeMock },
    };
    vi.spyOn(opensolenApi, 'validateProviderKey').mockResolvedValue({
      valid: false,
      provider: 'openrouter',
      models: [],
      policy_blocked: true,
      privacy_settings_url: 'https://openrouter.ai/settings/privacy',
      privacy_disclosure: {
        provider: 'openrouter',
        label: 'OpenRouter (:free)',
        data_locality: 'cloud',
        trains_on_free_tier: true,
        summary: 'OpenRouter free tier may log prompts unless opted out.',
      },
      message: 'Enable free model data policy in OpenRouter privacy settings.',
    });

    render(
      <FirstRunWizard
        isOpen
        onClose={vi.fn()}
        onCompleted={vi.fn()}
        theme="dark"
        palette="atelier-clay"
        onSetTheme={vi.fn()}
        onSetPalette={vi.fn()}
      />
    );

    const keyInput = await screen.findByLabelText(/Free Provider API Key/i);
    fireEvent.change(keyInput, { target: { value: 'sk-or-v1-testkey1234567890' } });

    const privacyLink = await screen.findByTestId('openrouter-privacy-link');
    expect(privacyLink).toHaveAttribute('rel', 'noopener noreferrer');
    fireEvent.click(privacyLink);

    await waitFor(() => {
      expect(invokeMock).toHaveBeenCalledWith('open_external_url', {
        url: 'https://openrouter.ai/settings/privacy',
      });
    });
  });

  it('preserves standard browser anchor navigation when outside Tauri desktop mode', async () => {
    render(
      <FirstRunWizard
        isOpen
        onClose={vi.fn()}
        onCompleted={vi.fn()}
        theme="dark"
        palette="atelier-clay"
        onSetTheme={vi.fn()}
        onSetPalette={vi.fn()}
      />
    );

    const groqLink = await screen.findByRole('link', { name: /Get Groq Key/i });
    const clickEvent = new MouseEvent('click', { bubbles: true, cancelable: true });
    groqLink.dispatchEvent(clickEvent);
    expect(clickEvent.defaultPrevented).toBe(false);
  });
});
