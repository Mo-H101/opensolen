import React from 'react';
import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { GracefulDegradationBanner } from '../components/GracefulDegradationBanner';
import { shouldShowLoadingShimmer } from '../utils/chatHelpers';

describe('Task E fixes', () => {
  it('never shows "No offline neural voice pack is installed" when a voice pack is installed', () => {
    render(
      <GracefulDegradationBanner
        kind="tts_runtime_error"
        packInstalled
        detail="Neural TTS synthesis failed: test error"
        onInstallPack={vi.fn()}
        onDismiss={vi.fn()}
      />
    );
    expect(screen.queryByText(/No offline neural voice pack is installed/i)).toBeNull();
    expect(screen.queryByText(/Install Pack/i)).toBeNull();
    expect(screen.getByText(/Neural TTS synthesis failed: test error/i)).toBeTruthy();
  });

  it('shows missing-pack notice with Install Pack button when no voice pack is installed', () => {
    render(
      <GracefulDegradationBanner
        kind="tts_browser_fallback"
        packInstalled={false}
        onInstallPack={vi.fn()}
        onDismiss={vi.fn()}
      />
    );
    expect(screen.getByText(/No offline neural voice pack is installed/i)).toBeTruthy();
    expect(screen.getByText(/Install Pack/i)).toBeTruthy();
  });

  it('shows loading shimmer identically when submitted or streaming with empty assistant message', () => {
    expect(
      shouldShowLoadingShimmer({
        status: 'submitted',
        latestAssistantContent: '',
        latestAssistantReasoning: null,
      })
    ).toBe(true);
    expect(
      shouldShowLoadingShimmer({
        status: 'streaming',
        latestAssistantContent: '',
        latestAssistantReasoning: null,
      })
    ).toBe(true);
    expect(
      shouldShowLoadingShimmer({
        status: 'streaming',
        latestAssistantContent: 'Hello',
        latestAssistantReasoning: null,
      })
    ).toBe(false);
  });
});
