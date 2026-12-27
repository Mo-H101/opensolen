import React, { useState } from 'react';
import { Bot, Plus, RotateCcw, Sparkles, Trash2 } from 'lucide-react';
import {
  type ModelItem,
  type PersonaItem,
  createPersona,
  deletePersona,
  resetPersona,
  updatePersona,
} from '../../api/opensolen';
import {
  AccordionHeader,
  AccordionItem,
  AccordionPanel,
  AccordionRoot,
  AccordionTrigger,
} from '../ui/Accordion';
import {
  AlertDialogBackdrop,
  AlertDialogClose,
  AlertDialogDescription,
  AlertDialogPopup,
  AlertDialogPortal,
  AlertDialogRoot,
  AlertDialogTitle,
} from '../ui/AlertDialog';
import { Slider } from '../ui/Slider';
import { Switch } from '../ui/Switch';
import {
  SettingsSection,
  SettingsSlideOverDrawer,
  SettingsSummaryRow,
  isImeComposing,
} from './SettingsPrimitives';

export interface PersonasTabProps {
  personas: PersonaItem[];
  models: ModelItem[];
  onRefreshPersonas: () => Promise<void>;
  onSaveStatus: (state: 'saving' | 'saved' | 'error', error?: string) => void;
}

interface PersonaDraft {
  id: string | null;
  name: string;
  description: string;
  system_prompt: string;
  default_model: string;
  temperature: number;
  is_builtin: boolean;
}

export const PersonasTab: React.FC<PersonasTabProps> = ({
  personas,
  models,
  onRefreshPersonas,
  onSaveStatus,
}) => {
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [returnFocusEl, setReturnFocusEl] = useState<HTMLElement | null>(null);
  const [draft, setDraft] = useState<PersonaDraft>({
    id: null,
    name: '',
    description: '',
    system_prompt: '',
    default_model: 'auto',
    temperature: 0.7,
    is_builtin: false,
  });
  const [saving, setSaving] = useState(false);
  const [deleteTarget, setDeleteTarget] = useState<PersonaItem | null>(null);
  const [deleting, setDeleting] = useState(false);

  const openEditDrawer = (persona: PersonaItem, triggerEl: HTMLElement | null) => {
    setReturnFocusEl(triggerEl);
    setDraft({
      id: persona.id,
      name: persona.name,
      description: persona.description || '',
      system_prompt: persona.system_prompt || '',
      default_model: persona.model || 'auto',
      temperature: typeof persona.temperature === 'number' ? persona.temperature : 0.7,
      is_builtin: Boolean(persona.builtin),
    });
    setDrawerOpen(true);
  };

  const openNewDrawer = (e: React.MouseEvent<HTMLButtonElement>) => {
    setReturnFocusEl(e.currentTarget);
    setDraft({
      id: null,
      name: '',
      description: '',
      system_prompt: '',
      default_model: 'auto',
      temperature: 0.7,
      is_builtin: false,
    });
    setDrawerOpen(true);
  };

  const handleSavePersona = async () => {
    const cleanName = draft.name.trim();
    const cleanPrompt = draft.system_prompt.trim();
    if (!cleanName || !cleanPrompt) {
      onSaveStatus('error', 'Name and system prompt are required.');
      return;
    }
    setSaving(true);
    onSaveStatus('saving');
    try {
      if (draft.id) {
        await updatePersona(draft.id, {
          name: cleanName,
          description: draft.description.trim(),
          system_prompt: cleanPrompt,
          model: draft.default_model || 'auto',
          temperature: draft.temperature,
        });
      } else {
        await createPersona({
          name: cleanName,
          description: draft.description.trim(),
          system_prompt: cleanPrompt,
          model: draft.default_model || 'auto',
          temperature: draft.temperature,
        });
      }
      await onRefreshPersonas();
      onSaveStatus('saved');
      setDrawerOpen(false);
    } catch (err) {
      onSaveStatus('error', err instanceof Error ? err.message : 'Failed to save persona.');
    } finally {
      setSaving(false);
    }
  };

  const handleResetBuiltin = async () => {
    if (!draft.id) return;
    setSaving(true);
    onSaveStatus('saving');
    try {
      await resetPersona(draft.id);
      await onRefreshPersonas();
      onSaveStatus('saved');
      setDrawerOpen(false);
    } catch (err) {
      onSaveStatus('error', err instanceof Error ? err.message : 'Failed to reset persona.');
    } finally {
      setSaving(false);
    }
  };

  const handleConfirmDelete = async () => {
    if (!deleteTarget) return;
    setDeleting(true);
    onSaveStatus('saving');
    try {
      await deletePersona(deleteTarget.id);
      await onRefreshPersonas();
      onSaveStatus('saved');
      setDeleteTarget(null);
      if (draft.id === deleteTarget.id) {
        setDrawerOpen(false);
      }
    } catch (err) {
      onSaveStatus('error', err instanceof Error ? err.message : 'Failed to delete persona.');
    } finally {
      setDeleting(false);
    }
  };

  const handleToggleActive = async (persona: PersonaItem, checked: boolean) => {
    onSaveStatus('saving');
    try {
      await updatePersona(persona.id, { enabled: checked } as Partial<PersonaItem>);
      await onRefreshPersonas();
      onSaveStatus('saved');
    } catch {
      onSaveStatus('error', 'Could not update persona status.');
    }
  };

  return (
    <div className="space-y-8" data-testid="settings-content-personas">
      <SettingsSection
        title="Personas & System Instructions"
        description="Select a persona to inspect or edit its instructions in the slide-over editor."
        action={
          <button
            type="button"
            data-testid="new-persona-button"
            onClick={openNewDrawer}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-[8px] text-[12.5px] font-semibold bg-[var(--accent-fill)] text-[var(--accent-fill-text)] hover:brightness-110 transition-all duration-150"
          >
            <Plus className="w-3.5 h-3.5" />
            <span>New Persona</span>
          </button>
        }
      >
        {personas.length === 0 ? (
          <div className="rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-l2)] px-4 py-6 text-center text-[13px] text-[var(--text-secondary)]">
            No personas configured yet. Create a persona to tailor system instructions and default
            models.
          </div>
        ) : (
          personas.map((persona) => {
            const isEnabled = (persona as PersonaItem & { enabled?: boolean }).enabled !== false;
            return (
              <SettingsSummaryRow
                key={persona.id}
                testId={`persona-summary-row-${persona.id}`}
                icon={
                  persona.builtin ? (
                    <Sparkles className="w-4 h-4" />
                  ) : (
                    <Bot className="w-4 h-4" />
                  )
                }
                title={persona.name}
                subtitle={persona.description || 'Custom system instructions'}
                badge={
                  <span className="inline-flex items-center px-2 py-0.5 rounded-full text-[11px] font-medium bg-[var(--bg-l1)] border border-[var(--border-subtle)] text-[var(--text-secondary)]">
                    {persona.model && persona.model !== 'auto' ? persona.model : 'Auto'}
                  </span>
                }
                trailing={
                  <Switch
                    checked={isEnabled}
                    onCheckedChange={(checked) => void handleToggleActive(persona, checked)}
                    aria-label={`Enable ${persona.name}`}
                  />
                }
                actionLabel="Edit"
                onAction={(el) => openEditDrawer(persona, el)}
              />
            );
          })
        )}
      </SettingsSection>

      {/* 480px Slide-Over Drawer for Persona Editing */}
      <SettingsSlideOverDrawer
        open={drawerOpen}
        title={draft.id ? `Edit ${draft.name || 'Persona'}` : 'New Persona'}
        subtitle={
          draft.is_builtin
            ? 'Built-in starter persona · Resettable anytime'
            : 'Custom persona stored locally'
        }
        onClose={() => setDrawerOpen(false)}
        returnFocusTo={returnFocusEl}
        testId="persona-editor-drawer"
        footer={
          <>
            <div className="flex items-center gap-2">
              {draft.id && draft.is_builtin && (
                <button
                  type="button"
                  disabled={saving}
                  onClick={() => void handleResetBuiltin()}
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-[8px] text-[12.5px] font-medium border border-[var(--border-subtle)] bg-[var(--bg-l2)] text-[var(--text-secondary)] hover:text-[var(--text-primary)] transition-colors duration-150"
                >
                  <RotateCcw className="w-3.5 h-3.5" />
                  <span>Reset Default</span>
                </button>
              )}
              {draft.id && !draft.is_builtin && (
                <button
                  type="button"
                  disabled={saving}
                  onClick={() => {
                    const target = personas.find((p) => p.id === draft.id) || null;
                    if (target) setDeleteTarget(target);
                  }}
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-[8px] text-[12.5px] font-medium border border-[var(--border-subtle)] bg-[var(--bg-l2)] text-[var(--danger)] hover:bg-[var(--bg-l3)] transition-colors duration-150"
                >
                  <Trash2 className="w-3.5 h-3.5" />
                  <span>Delete</span>
                </button>
              )}
            </div>
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => setDrawerOpen(false)}
                className="px-3 py-1.5 rounded-[8px] text-[12.5px] font-medium border border-[var(--border-subtle)] bg-[var(--bg-l2)] text-[var(--text-primary)] hover:bg-[var(--bg-l3)] transition-colors duration-150"
              >
                Cancel
              </button>
              <button
                type="button"
                disabled={saving || !draft.name.trim() || !draft.system_prompt.trim()}
                onClick={() => void handleSavePersona()}
                className="px-3.5 py-1.5 rounded-[8px] text-[12.5px] font-semibold bg-[var(--accent-fill)] text-[var(--accent-fill-text)] hover:brightness-110 transition-all duration-150 disabled:opacity-50"
              >
                {saving ? 'Saving…' : 'Save Persona'}
              </button>
            </div>
          </>
        }
      >
        <div className="space-y-4">
          <div className="space-y-1.5">
            <label
              htmlFor="persona-name-input"
              className="block text-[12.5px] font-medium text-[var(--text-primary)]"
            >
              Name
            </label>
            <input
              id="persona-name-input"
              type="text"
              value={draft.name}
              onChange={(e) => setDraft((d) => ({ ...d, name: e.target.value }))}
              onKeyDown={(e) => {
                if (e.key === 'Enter' && !isImeComposing(e)) {
                  e.preventDefault();
                }
              }}
              placeholder="e.g., Code Reviewer"
              className="w-full px-3 py-2 rounded-[8px] border border-[var(--border-subtle)] bg-[var(--bg-l2)] text-[13px] text-[var(--text-primary)] placeholder:text-[var(--text-muted)]"
            />
          </div>

          <div className="space-y-1.5">
            <label
              htmlFor="persona-tagline-input"
              className="block text-[12.5px] font-medium text-[var(--text-primary)]"
            >
              Tagline
            </label>
            <input
              id="persona-tagline-input"
              type="text"
              value={draft.description}
              onChange={(e) => setDraft((d) => ({ ...d, description: e.target.value }))}
              placeholder="Short description shown in the summary list"
              className="w-full px-3 py-2 rounded-[8px] border border-[var(--border-subtle)] bg-[var(--bg-l2)] text-[13px] text-[var(--text-primary)] placeholder:text-[var(--text-muted)]"
            />
          </div>

          <div className="space-y-1.5">
            <label
              htmlFor="persona-prompt-textarea"
              className="block text-[12.5px] font-medium text-[var(--text-primary)]"
            >
              System Prompt
            </label>
            <textarea
              id="persona-prompt-textarea"
              rows={8}
              value={draft.system_prompt}
              onChange={(e) => setDraft((d) => ({ ...d, system_prompt: e.target.value }))}
              placeholder="Define how this persona responds, formats answers, and approaches tasks…"
              className="w-full px-3 py-2 rounded-[8px] border border-[var(--border-subtle)] bg-[var(--bg-l2)] text-[13px] text-[var(--text-primary)] placeholder:text-[var(--text-muted)] leading-relaxed resize-y"
            />
          </div>

          <div className="space-y-1.5">
            <label
              htmlFor="persona-model-select"
              className="block text-[12.5px] font-medium text-[var(--text-primary)]"
            >
              Default Model
            </label>
            <select
              id="persona-model-select"
              value={draft.default_model}
              onChange={(e) => setDraft((d) => ({ ...d, default_model: e.target.value }))}
              className="w-full px-3 py-2 rounded-[8px] border border-[var(--border-subtle)] bg-[var(--bg-l2)] text-[13px] text-[var(--text-primary)]"
            >
              <option value="auto">Auto (Smart Routing)</option>
              {models.map((m) => (
                <option key={m.id} value={m.id}>
                  {m.name || m.id}
                </option>
              ))}
            </select>
          </div>

          <AccordionRoot>
            <AccordionItem value="sampling">
              <AccordionHeader>
                <AccordionTrigger className="text-[12.5px] font-medium text-[var(--text-secondary)]">
                  Sampling & Advanced
                </AccordionTrigger>
              </AccordionHeader>
              <AccordionPanel className="pt-3 space-y-3">
                <div className="space-y-1.5">
                  <div className="flex items-center justify-between text-[12.5px]">
                    <span className="text-[var(--text-primary)] font-medium">Temperature</span>
                    <span className="font-mono text-[var(--text-secondary)]">
                      {draft.temperature.toFixed(2)}
                    </span>
                  </div>
                  <Slider
                    min={0}
                    max={1.5}
                    step={0.05}
                    value={draft.temperature}
                    onValueChange={(val) =>
                      setDraft((d) => ({
                        ...d,
                        temperature: Array.isArray(val) ? Number(val[0]) : Number(val),
                      }))
                    }
                    aria-label="Persona temperature"
                  />
                </div>
              </AccordionPanel>
            </AccordionItem>
          </AccordionRoot>
        </div>
      </SettingsSlideOverDrawer>

      {/* Tier-3 Centered Confirmation Modal for Persona Deletion */}
      <AlertDialogRoot
        open={Boolean(deleteTarget)}
        onOpenChange={(open) => {
          if (!open) setDeleteTarget(null);
        }}
      >
        <AlertDialogPortal>
          <AlertDialogBackdrop />
          <AlertDialogPopup>
            <AlertDialogTitle>Delete persona &ldquo;{deleteTarget?.name}&rdquo;?</AlertDialogTitle>
            <AlertDialogDescription>
              This removes the persona configuration from Settings. Your existing chat history stays
              completely intact.
            </AlertDialogDescription>
            <div className="mt-5 flex items-center justify-end gap-2">
              <AlertDialogClose className="px-3 py-1.5 rounded-[8px] text-[12.5px] font-medium border border-[var(--border-subtle)] bg-[var(--bg-l2)] text-[var(--text-primary)] hover:bg-[var(--bg-l3)]">
                Cancel
              </AlertDialogClose>
              <button
                type="button"
                disabled={deleting}
                onClick={() => void handleConfirmDelete()}
                className="px-3.5 py-1.5 rounded-[8px] text-[12.5px] font-semibold bg-[var(--danger)] text-white hover:brightness-110 disabled:opacity-50"
              >
                {deleting ? 'Deleting…' : 'Delete Persona'}
              </button>
            </div>
          </AlertDialogPopup>
        </AlertDialogPortal>
      </AlertDialogRoot>
    </div>
  );
};
