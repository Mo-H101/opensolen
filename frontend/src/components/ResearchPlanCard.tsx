import React, { useState } from 'react';
import {
  Globe,
  Layers,
  Loader2,
  Pencil,
  Play,
  Plus,
  Search,
  Sparkles,
  Trash2,
} from 'lucide-react';
import {
  ResearchPlan,
  ResearchPlanStep,
  ResearchProgressEvent,
} from '../api/opensolen';

type DepthTier = 'focused' | 'comprehensive' | 'exhaustive';

interface ResearchPlanCardProps {
  plan: ResearchPlan;
  messageDbId?: number;
  progress?: ResearchProgressEvent | null;
  isGenerating?: boolean;
  onStartResearch: (payload: {
    planId: string;
    messageId?: number;
    steps: ResearchPlanStep[];
    additionalInstructions: string;
    depthTier: DepthTier;
  }) => void;
}

const TIER_META: Record<
  DepthTier,
  { label: string; sourcesLabel: string; description: string }
> = {
  focused: {
    label: 'Focused',
    sourcesLabel: '~20 sources',
    description: 'Focused — 1 research wave, ~20 sources, concise executive brief',
  },
  comprehensive: {
    label: 'Comprehensive',
    sourcesLabel: '~60 sources',
    description: 'Comprehensive — 2 research waves, 5–7 sections, structured synthesis',
  },
  exhaustive: {
    label: 'Exhaustive',
    sourcesLabel: '~250 sources',
    description:
      'Exhaustive — 4 research waves, 8–10 deep sections, tables & full bibliography',
  },
};

export const ResearchPlanCard: React.FC<ResearchPlanCardProps> = ({
  plan,
  messageDbId,
  progress,
  isGenerating = false,
  onStartResearch,
}) => {
  const [isEditing, setIsEditing] = useState(false);
  const [editableSteps, setEditableSteps] = useState<ResearchPlanStep[]>(() =>
    plan.steps.map((s) => ({ ...s, queries: [...(s.queries || [])] }))
  );
  const [additionalInstructions, setAdditionalInstructions] = useState('');
  const [selectedTier, setSelectedTier] = useState<DepthTier>(
    plan.budget?.tier || 'focused'
  );

  const isRunning = plan.status === 'running' || (Boolean(progress) && progress?.stage !== 'complete');

  const handleStepTitleChange = (idx: number, nextTitle: string) => {
    setEditableSteps((prev) =>
      prev.map((step, i) => (i === idx ? { ...step, title: nextTitle } : step))
    );
  };

  const handleRemoveStep = (idx: number) => {
    setEditableSteps((prev) => prev.filter((_, i) => i !== idx));
  };

  const handleAddStep = () => {
    setEditableSteps((prev) => [
      ...prev,
      {
        id: `step-${prev.length + 1}`,
        title: '',
        queries: [],
      },
    ]);
  };

  const handleLaunch = () => {
    const cleanedSteps = editableSteps
      .map((s, idx) => ({
        id: s.id || `step-${idx + 1}`,
        title: s.title.trim(),
        queries: (s.queries || []).map((q) => q.trim()).filter(Boolean),
      }))
      .filter((s) => s.title.length > 0);
    setIsEditing(false);
    onStartResearch({
      planId: plan.plan_id,
      messageId: messageDbId,
      steps: cleanedSteps.length > 0 ? cleanedSteps : plan.steps,
      additionalInstructions: additionalInstructions.trim(),
      depthTier: selectedTier,
    });
  };

  const activeProviders = plan.budget?.active_providers_count ?? 1;
  const tierInfo = TIER_META[selectedTier] || TIER_META.focused;

  return (
    <section
      data-testid="research-plan-card"
      aria-label="Deep Research Plan"
      className="my-2 rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-l2)] text-[var(--text-primary)] overflow-hidden opensolen-fade-in"
    >
      {/* Header */}
      <div className="px-4 py-3 border-b border-[var(--border-subtle)] flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-2 text-[11px] font-semibold uppercase tracking-wider text-[var(--accent-text)]">
            <Sparkles className="w-3.5 h-3.5 shrink-0" />
            <span>Deep Research Plan</span>
          </div>
          <h3 className="mt-1 text-sm font-semibold text-[var(--text-primary)] text-start">
            {plan.title}
          </h3>
          {plan.overview && (
            <p className="mt-0.5 text-xs text-[var(--text-secondary)] text-start leading-relaxed">
              {plan.overview}
            </p>
          )}
        </div>

        {/* Quiet Resource Budget Pill */}
        <div
          data-testid="research-budget-pill"
          title={plan.budget?.reason || 'Adaptive research depth'}
          className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-[11px] font-medium border border-[var(--border-subtle)] bg-[var(--bg-l1)] text-[var(--text-secondary)] shrink-0"
        >
          <Layers className="w-3 h-3 text-[var(--accent-text)] shrink-0" />
          <span>
            {tierInfo.label} · {tierInfo.sourcesLabel} · {activeProviders}{' '}
            {activeProviders === 1 ? 'active provider' : 'active providers'}
          </span>
        </div>
      </div>

      {/* Live Multi-Wave Progress Strip (when running) */}
      {isRunning && (() => {
        const syncedSources = Math.max(
          progress?.scanned_count ?? 0,
          progress?.source_count ?? 0,
          progress?.sources?.length ?? 0
        );
        const syncedQueries = progress?.queries?.length ?? 0;
        return (
          <div
            data-testid="research-live-progress"
            className="px-4 py-2.5 bg-[var(--bg-l1)] border-b border-[var(--border-subtle)] flex items-center justify-between gap-2"
          >
            <div className="flex items-center gap-2 min-w-0 text-xs font-medium text-[var(--accent-text)]">
              <Loader2 className="w-3.5 h-3.5 animate-spin shrink-0" aria-hidden="true" />
              <span className="truncate">
                {progress?.message || 'Launching multi-wave deep research…'}
              </span>
            </div>
            {(syncedSources > 0 || syncedQueries > 0) && (
              <span
                data-testid="research-plan-live-count"
                className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-medium border border-[var(--border-subtle)] bg-[var(--bg-l2)] text-[var(--text-secondary)] shrink-0"
              >
                <Globe className="w-3 h-3 text-[var(--accent-text)]" />
                <span>
                  {syncedSources > 0
                    ? `${syncedSources} scanned`
                    : `${syncedQueries} ${syncedQueries === 1 ? 'query' : 'queries'}`}
                </span>
              </span>
            )}
          </div>
        );
      })()}

      {/* Steps List or Inline Editor */}
      <div className="px-4 py-3 space-y-2.5">
        {isEditing ? (
          <div className="space-y-2" data-testid="research-plan-editor">
            {editableSteps.map((step, idx) => (
              <div key={step.id || idx} className="flex items-center gap-2">
                <span className="text-xs font-mono text-[var(--text-muted)] w-5 text-end shrink-0">
                  {idx + 1}.
                </span>
                <input
                  type="text"
                  aria-label={`Research step ${idx + 1}`}
                  value={step.title}
                  onChange={(e) => handleStepTitleChange(idx, e.target.value)}
                  placeholder="Research angle or question…"
                  className="flex-1 min-w-0 px-2.5 py-1.5 rounded-xl text-xs border border-[var(--border-subtle)] bg-[var(--bg-l1)] text-[var(--text-primary)] placeholder:text-[var(--text-muted)] outline-none focus:border-[var(--focus-ring)]"
                />
                {editableSteps.length > 1 && (
                  <button
                    type="button"
                    onClick={() => handleRemoveStep(idx)}
                    aria-label={`Remove step ${idx + 1}`}
                    className="p-1.5 rounded-lg text-[var(--text-muted)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-l3)] transition-colors"
                  >
                    <Trash2 className="w-3.5 h-3.5" />
                  </button>
                )}
              </div>
            ))}

            <button
              type="button"
              onClick={handleAddStep}
              className="inline-flex items-center gap-1.5 text-xs font-medium text-[var(--accent-text)] hover:underline ps-7"
            >
              <Plus className="w-3.5 h-3.5" />
              <span>Add research angle</span>
            </button>

            <div className="pt-2">
              <label
                htmlFor={`focus-notes-${plan.plan_id}`}
                className="block text-[11px] font-medium text-[var(--text-secondary)] mb-1 text-start"
              >
                Additional focus instructions (optional)
              </label>
              <textarea
                id={`focus-notes-${plan.plan_id}`}
                rows={2}
                value={additionalInstructions}
                onChange={(e) => setAdditionalInstructions(e.target.value)}
                placeholder="e.g., Focus on 2026 benchmarks, include pricing comparison table…"
                className="w-full px-3 py-2 rounded-xl text-xs border border-[var(--border-subtle)] bg-[var(--bg-l1)] text-[var(--text-primary)] placeholder:text-[var(--text-muted)] outline-none focus:border-[var(--focus-ring)] resize-y"
              />
            </div>
          </div>
        ) : (
          <ol className="space-y-2">
            {editableSteps.map((step, idx) => (
              <li key={step.id || idx} className="flex items-start gap-2.5 text-start">
                <span className="mt-0.5 inline-flex items-center justify-center w-5 h-5 rounded-full text-[11px] font-semibold bg-[var(--bg-l3)] text-[var(--text-secondary)] border border-[var(--border-subtle)] shrink-0">
                  {idx + 1}
                </span>
                <div className="min-w-0 flex-1">
                  <div className="text-xs font-medium text-[var(--text-primary)]">
                    {step.title}
                  </div>
                  {step.queries && step.queries.length > 0 && (
                    <div className="mt-1 flex flex-wrap gap-1">
                      {step.queries.slice(0, 2).map((q, qIdx) => (
                        <span
                          key={`${q}-${qIdx}`}
                          className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] border border-[var(--border-subtle)] bg-[var(--bg-l1)] text-[var(--text-muted)]"
                        >
                          <Search className="w-2.5 h-2.5 shrink-0" />
                          <span className="truncate max-w-[220px]">{q}</span>
                        </span>
                      ))}
                    </div>
                  )}
                </div>
              </li>
            ))}
          </ol>
        )}
      </div>

      {/* Footer: Depth Tier Switcher + Edit / Start Research actions */}
      {!isRunning && plan.status !== 'completed' && (
        <div className="px-4 py-2.5 border-t border-[var(--border-subtle)] bg-[var(--bg-l1)] space-y-2">
          <div className="flex flex-wrap items-center justify-between gap-2.5">
          {/* Compact Tier Switcher */}
          <div
            role="group"
            aria-label="Research depth tier"
            className="inline-flex items-center rounded-full p-0.5 border border-[var(--border-subtle)] bg-[var(--bg-l2)]"
          >
            {(['focused', 'comprehensive', 'exhaustive'] as DepthTier[]).map((tier) => {
              const active = selectedTier === tier;
              return (
                <button
                  key={tier}
                  type="button"
                  aria-pressed={active}
                  title={TIER_META[tier].description}
                  onClick={() => setSelectedTier(tier)}
                  className={`px-2.5 py-1 rounded-full text-[11px] font-medium transition-colors ${
                    active
                      ? 'bg-[var(--bg-l3)] text-[var(--text-primary)] shadow-xs'
                      : 'text-[var(--text-muted)] hover:text-[var(--text-primary)]'
                  }`}
                >
                  {TIER_META[tier].label}
                </button>
              );
            })}
          </div>

          <div className="flex items-center gap-2 ms-auto">
            <button
              type="button"
              data-testid="edit-research-plan-btn"
              onClick={() => setIsEditing((prev) => !prev)}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full text-xs font-medium border border-[var(--border-subtle)] bg-[var(--bg-l2)] hover:bg-[var(--bg-l3)] text-[var(--text-primary)] transition-colors"
            >
              <Pencil className="w-3.5 h-3.5" />
              <span>{isEditing ? 'Done editing' : 'Edit plan'}</span>
            </button>

            <button
              type="button"
              data-testid="start-research-btn"
              disabled={isGenerating}
              onClick={handleLaunch}
              className="inline-flex items-center gap-1.5 px-4 py-1.5 rounded-full text-xs font-semibold bg-[var(--accent-fill)] text-[var(--accent-fill-text)] hover:brightness-110 transition-all disabled:opacity-50 shadow-xs"
            >
              <Play className="w-3.5 h-3.5 fill-current" />
              <span>Start research</span>
            </button>
          </div>
          </div>
          <p
            data-testid="research-tier-description"
            className="text-[11px] text-[var(--text-secondary)] text-start leading-snug"
          >
            {tierInfo.description}
          </p>
        </div>
      )}
    </section>
  );
};
