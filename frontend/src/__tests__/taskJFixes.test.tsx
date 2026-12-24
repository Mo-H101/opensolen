import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import { ArtifactPreviewPane } from '../components/ArtifactPreviewPane';
import { ConnectorsDrawer } from '../components/ConnectorsDrawer';
import { isPlaceholderConversationTitle, mergeConversationTitle } from '../types/chat';

describe('Task J — Preview Zoom/Pan, Title Preservation & Workspace Folder Picker', () => {
  it('supports toolbar + keyboard zoom (+/-/0), arrow-key panning, and ctrlKey wheel pinch-zoom on diagram previews', () => {
    render(
      <ArtifactPreviewPane
        artifact={{
          language: 'svg',
          code: '<svg viewBox="0 0 200 100"><rect width="200" height="100" fill="blue" /></svg>',
          title: 'Architecture Diagram',
        }}
        isDark={true}
        onClose={vi.fn()}
      />
    );

    const viewport = screen.getByTestId('artifact-diagram-viewport');
    const stage = screen.getByTestId('artifact-diagram-stage');
    const zoomLabel = screen.getByTestId('artifact-zoom-level');

    expect(viewport).toHaveAttribute('role', 'region');
    expect(viewport).toHaveAttribute('aria-label', 'Diagram preview');
    expect(viewport).toHaveAttribute('tabIndex', '0');
    expect(zoomLabel.textContent).toBe('100%');

    // Keyboard '+' zooms in by +15%
    fireEvent.keyDown(viewport, { key: '+' });
    expect(zoomLabel.textContent).toBe('115%');

    // Keyboard '-' zooms out by -15%
    fireEvent.keyDown(viewport, { key: '-' });
    expect(zoomLabel.textContent).toBe('100%');

    // Toolbar '+' button
    fireEvent.click(screen.getByTestId('artifact-zoom-in'));
    expect(zoomLabel.textContent).toBe('115%');

    // Arrow-key panning (48px default, 120px with Shift)
    fireEvent.keyDown(viewport, { key: 'ArrowRight' });
    expect(stage.style.transform).toMatch(/translate3d\(-48px,\s*0px,\s*0(px)?\)/);

    fireEvent.keyDown(viewport, { key: 'ArrowDown', shiftKey: true });
    expect(stage.style.transform).toMatch(/translate3d\(-48px,\s*-120px,\s*0(px)?\)/);

    // Keyboard '0' resets / fits to view (pan back to 0,0)
    fireEvent.keyDown(viewport, { key: '0' });
    expect(zoomLabel.textContent).toBe('100%');
    expect(stage.style.transform).toMatch(/translate3d\(0px,\s*0px,\s*0(px)?\)/);

    // Trackpad pinch-to-zoom (wheel with ctrlKey: true)
    const wheelEvent = new WheelEvent('wheel', {
      deltaY: -60,
      ctrlKey: true,
      bubbles: true,
      cancelable: true,
    });
    fireEvent(viewport, wheelEvent);
    expect(wheelEvent.defaultPrevented).toBe(true);
    const zoomedPct = parseInt((zoomLabel.textContent || '100').replace('%', ''), 10);
    expect(zoomedPct).toBeGreaterThan(100);

    // SVG iframe sandboxing remains strictly intact
    const svgIframe = screen.getByTitle('SVG Artifact Preview') as HTMLIFrameElement;
    expect(svgIframe.getAttribute('sandbox')).toBe('allow-scripts');
  });

  it('preserves non-placeholder optimistic sidebar titles during intermediate refreshes until a real title arrives', () => {
    expect(isPlaceholderConversationTitle('New Conversation')).toBe(true);
    expect(isPlaceholderConversationTitle('New Chat')).toBe(true);
    expect(isPlaceholderConversationTitle('')).toBe(true);
    expect(isPlaceholderConversationTitle('NYC Weather Forecast')).toBe(false);

    // Must NOT overwrite optimistic title with placeholder
    expect(mergeConversationTitle('How is the weather in NYC?', 'New Conversation')).toBe(
      'How is the weather in NYC?'
    );
    expect(mergeConversationTitle('How is the weather in NYC?', 'New Chat')).toBe(
      'How is the weather in NYC?'
    );

    // MUST update once backend returns a real generated title
    expect(mergeConversationTitle('How is the weather in NYC?', 'NYC Weather Forecast')).toBe(
      'NYC Weather Forecast'
    );
  });

  it('renders a Change folder action on the Filesystem (Workspace) connector card and triggers callback', () => {
    const onChangeWorkspaceFolder = vi.fn();

    render(
      <ConnectorsDrawer
        isOpen={true}
        onClose={vi.fn()}
        isDark={true}
        servers={[
          {
            id: 'filesystem',
            label: 'Filesystem (Workspace)',
            description: 'Sandboxed file access.',
            enabled: true,
            transport: 'stdio',
            connected: true,
            tool_count: 4,
            blocked_tool_count: 0,
            last_error: null,
            tools: [],
          },
          {
            id: 'web_search',
            label: 'Web Search',
            description: 'Live web search.',
            enabled: true,
            transport: 'chain',
            connected: true,
            tool_count: 2,
            blocked_tool_count: 0,
            last_error: null,
            tools: [],
          },
        ]}
        loading={false}
        onToggleServer={vi.fn().mockResolvedValue(undefined)}
        onReconnectServer={vi.fn().mockResolvedValue(undefined)}
        onRefresh={vi.fn().mockResolvedValue(undefined)}
        onChangeWorkspaceFolder={onChangeWorkspaceFolder}
      />
    );

    const changeBtn = screen.getByTestId('connector-change-workspace-folder');
    expect(changeBtn).toBeInTheDocument();
    expect(changeBtn).toHaveTextContent(/change folder/i);

    fireEvent.click(changeBtn);
    expect(onChangeWorkspaceFolder).toHaveBeenCalledTimes(1);
  });
});
