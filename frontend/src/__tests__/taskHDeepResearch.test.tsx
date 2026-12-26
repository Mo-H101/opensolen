import React from 'react';
import { describe, expect, it, vi, beforeEach } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { SourceCitationsPills } from '../components/SourceCitationsPills';
import { ResearchPlanCard } from '../components/ResearchPlanCard';
import { ResearchReportPane } from '../components/ResearchReportPane';
import { MessageBubble } from '../components/MessageBubble';
import type { ResearchPlan, ResearchReport, WebSourceCitation } from '../api/opensolen';
import type { UIMessage } from '../types/chat';

vi.mock('../api/opensolen', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../api/opensolen')>();
  return {
    ...actual,
    exportResearchReport: vi.fn(async (payload: { format: string; title: string }) => ({
      content:
        payload.format === 'html'
          ? '<!DOCTYPE html><html><body><h1>Report</h1></body></html>'
          : '# Report\n\nExported body.',
      filename: `report.${payload.format === 'html' ? 'pdf' : payload.format}`,
      contentType:
        payload.format === 'html'
          ? 'text/html; charset=utf-8'
          : payload.format === 'txt'
          ? 'text/plain; charset=utf-8'
          : 'text/markdown; charset=utf-8',
    })),
  };
});

vi.mock('../api/desktopIpc', () => ({
  exportHtmlToDesktopPdf: vi.fn(async () => ({
    ok: true,
    mode: 'desktop',
    message: 'Saved PDF to report.pdf',
  })),
}));

const makeUrl = (host: string, path: string) => ['https', '://', host, path].join('');

const SAMPLE_WEB_SOURCES: WebSourceCitation[] = [
  {
    index: 1,
    title: 'Seattle Weather Forecast',
    url: makeUrl('weather.example.org', '/seattle'),
    domain: 'weather.example.org',
    snippet: '12°C with light afternoon showers.',
    used: true,
  },
  {
    index: 2,
    title: 'Seattle Climate Overview',
    url: makeUrl('wiki.example.org', '/seattle'),
    domain: 'wiki.example.org',
    snippet: 'Temperate marine climate with wet winters.',
    used: true,
  },
  {
    index: 3,
    title: 'Live Wind Observations',
    url: makeUrl('meteo.example.org', '/current'),
    domain: 'meteo.example.org',
    snippet: 'Current wind 11 km/h, humidity 78%.',
    used: true,
  },
];

const SAMPLE_PLAN: ResearchPlan = {
  plan_id: 'plan-abc123',
  conversation_id: 'conv-1',
  original_prompt: 'Compare local LLM inference engines',
  title: 'Local LLM Inference Engines Comparison',
  overview: 'Multi-angle analysis of llama.cpp, vLLM, and Ollama.',
  steps: [
    {
      id: 'step-1',
      title: 'Quantization & memory footprint',
      queries: ['GGUF vs AWQ memory usage'],
    },
    {
      id: 'step-2',
      title: 'Throughput benchmarks',
      queries: ['llama.cpp vs vLLM tokens per second'],
    },
  ],
  budget: {
    tier: 'comprehensive',
    label: 'Comprehensive',
    reason: 'Balanced multi-wave depth backed by 4 active providers.',
    target_sources: 60,
    max_waves: 2,
    queries_per_wave: 6,
    max_synthesis_sources: 24,
    max_output_sections: 7,
    active_providers_count: 4,
    has_dedicated_search: false,
  },
  status: 'awaiting_approval',
};

const SAMPLE_REPORT: ResearchReport = {
  plan_id: 'plan-abc123',
  title: 'Local LLM Inference Engines Comparison',
  summary: "I've completed your research. Feel free to ask follow-up questions or request changes.",
  markdown:
    '# Local LLM Inference Engines Comparison\n\n' +
    '## Executive Summary\nLocal inference engines have matured rapidly [1].\n\n' +
    '## Benchmark Results\n| Engine | Throughput |\n| --- | --- |\n| llama.cpp | High |\n',
  used_sources: SAMPLE_WEB_SOURCES.slice(0, 2),
  browsed_sources: [SAMPLE_WEB_SOURCES[2]],
  total_scanned: 3,
  completed_at: '2026-12-24T12:00:00Z',
  headings: [
    { id: 'executive-summary', level: 2, text: 'Executive Summary' },
    { id: 'benchmark-results', level: 2, text: 'Benchmark Results' },
  ],
};

describe('Task H — Rounded Sources Box & Adaptive Deep Research Studio', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    Object.defineProperty(URL, 'createObjectURL', {
      configurable: true,
      writable: true,
      value: vi.fn(() => 'blob-test-url'),
    });
    Object.defineProperty(URL, 'revokeObjectURL', {
      configurable: true,
      writable: true,
      value: vi.fn(),
    });
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {});
  });

  it('renders a rounded Sources pill box with zero external images and expands on click', () => {
    const { container } = render(
      <SourceCitationsPills webSources={SAMPLE_WEB_SOURCES} isDark={true} />
    );

    const toggle = screen.getByTestId('web-sources-pill-toggle');
    expect(toggle).toHaveAttribute('aria-expanded', 'false');
    expect(toggle.textContent).toContain('weather.example.org');
    expect(toggle.textContent).toContain('+1 source');

    // Strict CSP: zero <img> tags (local monogram badges only)
    expect(container.querySelectorAll('img')).toHaveLength(0);

    fireEvent.click(toggle);
    expect(toggle).toHaveAttribute('aria-expanded', 'true');
    const panel = screen.getByTestId('web-sources-panel');
    expect(panel).toBeInTheDocument();
    expect(screen.getByText('Seattle Weather Forecast')).toBeInTheDocument();
    expect(screen.getByText('Live Wind Observations')).toBeInTheDocument();
    expect(container.querySelectorAll('img')).toHaveLength(0);

    // Escape closes the panel
    fireEvent.keyDown(window, { key: 'Escape' });
    expect(screen.queryByTestId('web-sources-panel')).not.toBeInTheDocument();
  });

  it('renders ResearchPlanCard with budget badge, supports Edit plan, and triggers Start research', () => {
    const onStartResearch = vi.fn();
    render(
      <ResearchPlanCard
        plan={SAMPLE_PLAN}
        messageDbId={42}
        onStartResearch={onStartResearch}
      />
    );

    expect(screen.getByTestId('research-budget-pill').textContent).toContain('Comprehensive');
    expect(screen.getByTestId('research-budget-pill').textContent).toContain('4 active providers');
    expect(screen.getByText('Quantization & memory footprint')).toBeInTheDocument();

    // Edit plan toggles inline editor
    fireEvent.click(screen.getByTestId('edit-research-plan-btn'));
    expect(screen.getByTestId('research-plan-editor')).toBeInTheDocument();
    const firstInput = screen.getByLabelText('Research step 1') as HTMLInputElement;
    fireEvent.change(firstInput, { target: { value: 'GGUF Q4_K_M memory footprint' } });

    // Switch tier to Exhaustive and start research
    fireEvent.click(screen.getByRole('button', { name: 'Exhaustive' }));
    fireEvent.click(screen.getByTestId('start-research-btn'));

    expect(onStartResearch).toHaveBeenCalledTimes(1);
    const callArg = onStartResearch.mock.calls[0][0];
    expect(callArg.planId).toBe('plan-abc123');
    expect(callArg.messageId).toBe(42);
    expect(callArg.depthTier).toBe('exhaustive');
    expect(callArg.steps[0].title).toBe('GGUF Q4_K_M memory footprint');
  });

  it('renders compact Report Card with Open button and opens ResearchReportPane with TOC, collapsible sources, and md/pdf/txt export feedback', async () => {
    const onOpenReport = vi.fn();
    const completedMsg: UIMessage = {
      id: 'db-99',
      dbId: 99,
      role: 'assistant',
      content: SAMPLE_REPORT.summary,
      timestamp: '2:15 PM',
      isDeepResearch: true,
      researchReport: SAMPLE_REPORT,
      webSources: SAMPLE_REPORT.used_sources,
    };

    render(
      <MessageBubble
        msg={completedMsg}
        idx={0}
        isDark={true}
        isGenerating={false}
        isLastStreaming={false}
        agentMode={false}
        deepThink={false}
        pendingApproval={null}
        copiedMsgId={null}
        editingMsgId={null}
        editingMsgDraft=""
        onEditingDraftChange={vi.fn()}
        onStartEdit={vi.fn()}
        onCancelEdit={vi.fn()}
        onSubmitEdit={vi.fn()}
        onCopy={vi.fn()}
        onRegenerate={vi.fn()}
        onFeedback={vi.fn()}
        onApprovalDecision={vi.fn()}
        onOpenResearchReport={onOpenReport}
      />
    );

    expect(screen.getByTestId('research-report-card')).toBeInTheDocument();
    fireEvent.click(screen.getByTestId('open-research-report-btn'));
    expect(onOpenReport).toHaveBeenCalledWith(SAMPLE_REPORT);

    // Render ResearchReportPane
    const onClose = vi.fn();
    const { container } = render(
      <ResearchReportPane report={SAMPLE_REPORT} isDark={true} onClose={onClose} />
    );

    expect(screen.getByTestId('research-report-pane')).toBeInTheDocument();
    expect(container.querySelectorAll('img')).toHaveLength(0);

    // Contents TOC dropdown
    fireEvent.click(screen.getByTestId('report-contents-btn'));
    expect(screen.getByTestId('report-contents-menu')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Executive Summary' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Benchmark Results' })).toBeInTheDocument();

    // Collapsible Sources used (expanded by default) & Sources browsed (collapsed by default)
    expect(screen.getByText('Sources used in the report (2)')).toBeInTheDocument();
    expect(screen.getByText('Sources browsed but not used (1)')).toBeInTheDocument();
    expect(screen.queryByText('Live Wind Observations')).not.toBeInTheDocument();
    fireEvent.click(screen.getByText('Sources browsed but not used (1)'));
    expect(screen.getByText('Live Wind Observations')).toBeInTheDocument();

    // Export .md, .pdf, .txt and verify Downloaded feedback
    for (const testId of ['export-report-md', 'export-report-pdf', 'export-report-txt']) {
      fireEvent.click(screen.getByTestId('report-export-btn'));
      fireEvent.click(screen.getByTestId(testId));
      await waitFor(() => {
        expect(screen.getByTestId('report-download-status').textContent).toContain('Downloaded');
      });
    }
  });
});
