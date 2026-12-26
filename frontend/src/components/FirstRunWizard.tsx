import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { BRAND } from '../config/brand';
import {
  AlertTriangle,
  Check,
  CheckCircle2,
  Cpu,
  Download,
  ExternalLink,
  HardDrive,
  KeyRound,
  Loader2,
  Server,
  Shield,
  ShieldCheck,
  Sparkles,
} from 'lucide-react';
import {
  type CompleteOnboardingResponse,
  type HostProbesResponse,
  type PackDiskStatus,
  type PackItem,
  type ValidateKeyResponse,
  completeOnboarding,
  getOnboardingProbes,
  installPack,
  listPacks,
  validateProviderKey,
} from '../api/opensolen';
import type { PaletteName, ThemePreference } from '../hooks/useThemeManager';
import { handleExternalLinkClick } from '../utils/externalLinks';
import {
  DialogBackdrop,
  DialogDescription,
  DialogPopup,
  DialogPortal,
  DialogRoot,
  DialogTitle,
} from './ui/Dialog';

type OnboardingPath = 'free_router' | 'local' | 'paid_custom';
type PaidPreset = 'openai' | 'anthropic' | 'deepseek' | 'custom';

const DISK_RESERVE_BYTES = 500 * 1024 * 1024; // 500 MiB

const PAID_PRESETS: Record<
  PaidPreset,
  { label: string; baseUrl: string; placeholder: string }
> = {
  openai: {
    label: 'OpenAI',
    baseUrl: 'https://api.openai.com/v1',
    placeholder: 'sk-...',
  },
  anthropic: {
    label: 'Anthropic',
    baseUrl: 'https://api.anthropic.com/v1',
    placeholder: 'sk-ant-...',
  },
  deepseek: {
    label: 'DeepSeek',
    baseUrl: 'https://api.deepseek.com/v1',
    placeholder: 'sk-...',
  },
  custom: {
    label: 'Custom OpenAI-Compatible',
    baseUrl: '',
    placeholder: 'API key or bearer token',
  },
};

function formatBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) return '0 MB';
  const gb = bytes / (1024 * 1024 * 1024);
  if (gb >= 1) return `${gb.toFixed(2)} GB`;
  const mb = bytes / (1024 * 1024);
  return `${Math.round(mb)} MB`;
}

function detectKeyProviderClient(key: string): string {
  const k = key.trim();
  if (k.startsWith('gsk_')) return 'groq';
  if (k.startsWith('nvapi-')) return 'nvidia';
  if (k.startsWith('AIza')) return 'google';
  if (k.startsWith('sk-or-')) return 'openrouter';
  if (k.startsWith('sk-ant-')) return 'anthropic';
  if (k.startsWith('sk-')) return 'openai';
  return 'custom';
}

function getLocalDisclosure(path: OnboardingPath, detectedProvider: string): string {
  if (path === 'local') {
    return '100% local on-device inference. Prompts and conversations never leave your PC.';
  }
  if (detectedProvider === 'groq') {
    return 'GroqCloud Free Tier: Prompts are sent to GroqCloud API endpoints. Review Groq API retention terms in your console.';
  }
  if (detectedProvider === 'nvidia') {
    return 'NVIDIA NIM Free Tier: Prompts are sent to NVIDIA NIM API endpoints (integrate.api.nvidia.com). Review NVIDIA NIM terms in your console.';
  }
  if (detectedProvider === 'google') {
    return 'Google AI Studio Free Tier: Free-tier prompts may be used by Google to improve products unless upgraded to a paid billing tier.';
  }
  if (detectedProvider === 'openrouter') {
    return 'OpenRouter :free models: Requires enabling free-model prompt logging/publication in OpenRouter Privacy Settings.';
  }
  if (detectedProvider === 'anthropic') {
    return 'Anthropic API: Prompts are sent to Anthropic commercial API endpoints.';
  }
  if (detectedProvider === 'openai') {
    return 'OpenAI API: Prompts are sent to OpenAI API endpoints under OpenAI API data usage terms.';
  }
  if (detectedProvider === 'deepseek') {
    return 'DeepSeek API: Prompts are sent to DeepSeek API endpoints. Review DeepSeek API privacy policy.';
  }
  return 'Prompts are sent to your selected provider. Your keys are encrypted locally in Windows DPAPI vault.';
}

export interface FirstRunWizardProps {
  isOpen: boolean;
  onClose: () => void;
  onCompleted: (result: CompleteOnboardingResponse, selectedPackIds: string[]) => void;
  theme: ThemePreference;
  palette: PaletteName;
  onSetTheme: (next: ThemePreference) => void;
  onSetPalette: (next: PaletteName) => void;
  workspaceDir?: string;
}

export const FirstRunWizard: React.FC<FirstRunWizardProps> = ({
  isOpen,
  onClose,
  onCompleted,
  theme,
  palette,
  onSetTheme,
  onSetPalette,
  workspaceDir = '',
}) => {
  const [step, setStep] = useState<1 | 2 | 3>(1);
  const [probes, setProbes] = useState<HostProbesResponse | null>(null);
  const [probing, setProbing] = useState(false);

  // Step 1 state
  const [selectedPath, setSelectedPath] = useState<OnboardingPath>('free_router');
  const [freeApiKey, setFreeApiKey] = useState('');
  const [validatingKey, setValidatingKey] = useState(false);
  const [validationResult, setValidationResult] = useState<ValidateKeyResponse | null>(null);
  const debounceTimerRef = useRef<number | null>(null);

  const [selectedLocalModel, setSelectedLocalModel] = useState('');

  const [paidPreset, setPaidPreset] = useState<PaidPreset>('openai');
  const [paidBaseUrl, setPaidBaseUrl] = useState(PAID_PRESETS.openai.baseUrl);
  const [paidApiKey, setPaidApiKey] = useState('');
  const [testingPaid, setTestingPaid] = useState(false);
  const [paidValidation, setPaidValidation] = useState<ValidateKeyResponse | null>(null);

  // Step 2 state (Optional packs — unchecked by default)
  const [packs, setPacks] = useState<PackItem[]>([]);
  const [diskInfo, setDiskInfo] = useState<PackDiskStatus | null>(null);
  const [selectedPackIds, setSelectedPackIds] = useState<string[]>([]);
  const [loadingPacks, setLoadingPacks] = useState(false);

  // Completion state
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);

  // Step 0 Silent Pre-Scan on mount when open
  useEffect(() => {
    if (!isOpen) return;
    let cancelled = false;
    setProbing(true);
    getOnboardingProbes()
      .then((res) => {
        if (cancelled) return;
        setProbes(res);
        const ollamaModels = res.probes?.ollama?.models || [];
        const lmsModels = res.probes?.lmstudio?.models || [];
        const allLocal = [
          ...ollamaModels.map((m) => `ollama/${m}`),
          ...lmsModels.map((m) => `lmstudio/${m}`),
        ];
        if (res.recommended_path === 'local' || allLocal.length > 0) {
          setSelectedPath('local');
          if (allLocal.length > 0) {
            setSelectedLocalModel(allLocal[0]);
          }
        } else {
          setSelectedPath('free_router');
        }
      })
      .catch(() => {
        if (!cancelled) {
          setSelectedPath('free_router');
        }
      })
      .finally(() => {
        if (!cancelled) setProbing(false);
      });

    setLoadingPacks(true);
    listPacks()
      .then((res) => {
        if (cancelled) return;
        setPacks(res.packs || []);
        setDiskInfo(res.disk || null);
      })
      .catch(() => {
        // Non-fatal
      })
      .finally(() => {
        if (!cancelled) setLoadingPacks(false);
      });

    return () => {
      cancelled = true;
    };
  }, [isOpen]);

  // 400 ms debounced live key validation for Path A
  useEffect(() => {
    if (debounceTimerRef.current !== null) {
      window.clearTimeout(debounceTimerRef.current);
      debounceTimerRef.current = null;
    }
    const trimmed = freeApiKey.trim();
    if (selectedPath !== 'free_router' || trimmed.length < 8) {
      setValidationResult(null);
      setValidatingKey(false);
      return;
    }
    setValidatingKey(true);
    debounceTimerRef.current = window.setTimeout(() => {
      validateProviderKey({ api_key: trimmed })
        .then((res) => {
          setValidationResult(res);
        })
        .catch((err) => {
          setValidationResult({
            valid: false,
            provider: detectKeyProviderClient(trimmed),
            models: [],
            policy_blocked: false,
            message: err instanceof Error ? err.message : 'Validation failed.',
            privacy_disclosure: {
              provider: detectKeyProviderClient(trimmed),
              label: 'Provider',
              data_locality: 'cloud',
              trains_on_free_tier: false,
              summary: getLocalDisclosure('free_router', detectKeyProviderClient(trimmed)),
            },
          });
        })
        .finally(() => {
          setValidatingKey(false);
        });
    }, 400);

    return () => {
      if (debounceTimerRef.current !== null) {
        window.clearTimeout(debounceTimerRef.current);
      }
    };
  }, [freeApiKey, selectedPath]);

  const localModels = useMemo(() => {
    const ollama = (probes?.probes?.ollama?.models || []).map((m) => `ollama/${m}`);
    const lmstudio = (probes?.probes?.lmstudio?.models || []).map((m) => `lmstudio/${m}`);
    return [...ollama, ...lmstudio];
  }, [probes]);

  const selectedBytes = useMemo(() => {
    return packs
      .filter((p) => selectedPackIds.includes(p.id) && !p.installed)
      .reduce((acc, p) => acc + (p.expected_bytes || 0), 0);
  }, [packs, selectedPackIds]);

  const requiredDiskBytes = selectedBytes > 0 ? selectedBytes * 2 + DISK_RESERVE_BYTES : 0;
  const freeDiskBytes = diskInfo?.free_bytes ?? Number.MAX_SAFE_INTEGER;
  const diskInsufficient = selectedBytes > 0 && freeDiskBytes < requiredDiskBytes;

  const togglePackSelection = useCallback((packId: string) => {
    setSelectedPackIds((prev) =>
      prev.includes(packId) ? prev.filter((id) => id !== packId) : [...prev, packId]
    );
  }, []);

  const handleTestPaidConnection = async () => {
    const trimmed = paidApiKey.trim();
    if (!trimmed) return;
    setTestingPaid(true);
    setPaidValidation(null);
    try {
      const res = await validateProviderKey({
        api_key: trimmed,
        provider: paidPreset,
        base_url: paidBaseUrl.trim() || undefined,
      });
      setPaidValidation(res);
    } catch (err) {
      setPaidValidation({
        valid: false,
        provider: paidPreset,
        models: [],
        policy_blocked: false,
        message: err instanceof Error ? err.message : 'Connection test failed.',
        privacy_disclosure: {
          provider: paidPreset,
          label: PAID_PRESETS[paidPreset].label,
          data_locality: 'cloud',
          trains_on_free_tier: false,
          summary: getLocalDisclosure('paid_custom', paidPreset),
        },
      });
    } finally {
      setTestingPaid(false);
    }
  };

  const handleSkipDemo = async () => {
    setSubmitting(true);
    setSubmitError(null);
    try {
      const res = await completeOnboarding({
        skipped_demo: true,
        onboarding_path: 'demo',
        theme,
      });
      onCompleted(res, []);
      onClose();
    } catch (err) {
      setSubmitError(err instanceof Error ? err.message : 'Could not enter demo mode.');
    } finally {
      setSubmitting(false);
    }
  };

  const handleFinish = async () => {
    setSubmitting(true);
    setSubmitError(null);
    try {
      const apiKeys: Record<string, string> = {};
      let activeProvider = 'free_router';
      let defaultModel = 'auto';
      let availableModels: string[] = [];

      if (selectedPath === 'free_router') {
        const trimmed = freeApiKey.trim();
        if (trimmed) {
          const prov = validationResult?.provider || detectKeyProviderClient(trimmed);
          apiKeys[prov] = trimmed;
          activeProvider = prov;
          availableModels = validationResult?.models || [];
        }
      } else if (selectedPath === 'local') {
        activeProvider = 'local';
        if (selectedLocalModel) {
          defaultModel = selectedLocalModel;
          availableModels = localModels;
        }
      } else if (selectedPath === 'paid_custom') {
        activeProvider = paidPreset;
        if (paidApiKey.trim()) {
          apiKeys[paidPreset] = paidApiKey.trim();
        }
        availableModels = paidValidation?.models || [];
      }

      const res = await completeOnboarding({
        skipped_demo: false,
        onboarding_path: selectedPath,
        active_provider: activeProvider,
        default_model: defaultModel,
        available_models: availableModels,
        api_keys: Object.keys(apiKeys).length > 0 ? apiKeys : undefined,
        custom_base_url: selectedPath === 'paid_custom' ? paidBaseUrl.trim() || undefined : undefined,
        custom_provider_name: selectedPath === 'paid_custom' ? PAID_PRESETS[paidPreset].label : undefined,
        theme,
      });

      // Hand off selected packs to persistent FastAPI DownloadManager (non-blocking)
      for (const pid of selectedPackIds) {
        void installPack(pid).catch(() => {});
      }

      onCompleted(res, selectedPackIds);
      onClose();
    } catch (err) {
      setSubmitError(err instanceof Error ? err.message : 'Failed to finish setup.');
    } finally {
      setSubmitting(false);
    }
  };

  const activeDisclosure =
    selectedPath === 'free_router'
      ? validationResult?.privacy_disclosure?.summary ||
        getLocalDisclosure('free_router', detectKeyProviderClient(freeApiKey))
      : selectedPath === 'local'
      ? getLocalDisclosure('local', 'local')
      : paidValidation?.privacy_disclosure?.summary ||
        getLocalDisclosure('paid_custom', paidPreset);

  return (
    <DialogRoot
      open={isOpen}
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
    >
      <DialogPortal>
        <DialogBackdrop />
        <DialogPopup
          data-testid="first-run-wizard"
          className="max-w-[720px] max-h-[90dvh] flex flex-col"
        >
          {/* Header */}
          <div className="px-6 pt-5 pb-4 border-b border-[var(--border-subtle)] flex items-start justify-between gap-4">
            <div className="space-y-1">
              <div className="flex items-center gap-2">
                <Sparkles className="w-4 h-4 text-[var(--accent-text)]" />
                <DialogTitle className="text-base">Welcome to {BRAND.display_name}</DialogTitle>
                <span className="px-2 py-0.5 rounded-full text-[10px] font-semibold bg-[var(--accent-tint)] text-[var(--accent-text)]">
                  Step {step} of 3
                </span>
              </div>
              <DialogDescription>
                {step === 1 && 'Connect a free router key, local model, or custom API in under 90 seconds.'}
                {step === 2 && 'Choose optional offline packs. Downloads run in the background while you chat.'}
                {step === 3 && 'Review your workspace, appearance, and host security defaults.'}
              </DialogDescription>
            </div>
            {probing && (
              <span className="inline-flex items-center gap-1.5 text-[11px] text-[var(--text-secondary)] shrink-0">
                <Loader2 className="w-3.5 h-3.5 animate-spin text-[var(--accent-text)]" />
                <span>Scanning PC…</span>
              </span>
            )}
          </div>

          {/* Body */}
          <div className="flex-1 overflow-y-auto opensolen-scrollbar px-6 py-4 space-y-4">
            {step === 1 && (
              <div role="radiogroup" aria-label="Choose AI connection path" className="space-y-3">
                {/* Path A — Free Multi-Provider Router */}
                <div
                  className={`rounded-xl border p-3.5 transition-colors ${
                    selectedPath === 'free_router'
                      ? 'border-[var(--accent-fill)] bg-[var(--bg-l1)]'
                      : 'border-[var(--border-subtle)] bg-[var(--bg-l2)]'
                  }`}
                >
                  <div className="flex items-start gap-2.5">
                    <input
                      id="wizard-path-free"
                      type="radio"
                      name="onboarding-path"
                      value="free_router"
                      checked={selectedPath === 'free_router'}
                      onChange={() => setSelectedPath('free_router')}
                      className="mt-0.5 accent-[var(--accent-fill)]"
                    />
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center gap-2 flex-wrap">
                        <label htmlFor="wizard-path-free" className="text-xs font-semibold text-[var(--text-primary)] cursor-pointer">
                          Path A — Built-in Free Multi-Provider Router
                        </label>
                        <span className="px-1.5 py-0.5 rounded-md text-[10px] font-medium bg-[var(--accent-tint)] text-[var(--accent-text)]">
                          Zero Cost
                        </span>
                      </div>
                      <p className="text-[11px] text-[var(--text-secondary)] mt-0.5">
                        Paste a free API key from Groq, NVIDIA NIM, Google AI Studio, or OpenRouter. {BRAND.display_name} auto-detects the provider.
                      </p>
                    </div>
                  </div>

                  {selectedPath === 'free_router' && (
                    <div className="mt-3 ps-6 space-y-2.5">
                      <div className="flex flex-wrap items-center gap-2 text-[11px]">
                        <a
                          href="https://console.groq.com/keys"
                          target="_blank"
                          rel="noopener noreferrer"
                          onClick={(e) => handleExternalLinkClick(e, 'https://console.groq.com/keys')}
                          className="inline-flex items-center gap-1 px-2 py-1 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-l2)] text-[var(--accent-text)] hover:border-[var(--border-interactive)]"
                        >
                          <span>Get Groq Key (gsk_)</span>
                          <ExternalLink className="w-3 h-3" />
                        </a>
                        <a
                          href="https://build.nvidia.com"
                          target="_blank"
                          rel="noopener noreferrer"
                          onClick={(e) => handleExternalLinkClick(e, 'https://build.nvidia.com')}
                          className="inline-flex items-center gap-1 px-2 py-1 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-l2)] text-[var(--accent-text)] hover:border-[var(--border-interactive)]"
                        >
                          <span>Get NVIDIA NIM Key (nvapi-)</span>
                          <ExternalLink className="w-3 h-3" />
                        </a>
                        <a
                          href="https://aistudio.google.com/apikey"
                          target="_blank"
                          rel="noopener noreferrer"
                          onClick={(e) => handleExternalLinkClick(e, 'https://aistudio.google.com/apikey')}
                          className="inline-flex items-center gap-1 px-2 py-1 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-l2)] text-[var(--accent-text)] hover:border-[var(--border-interactive)]"
                        >
                          <span>Get Google AI Studio Key (AIza)</span>
                          <ExternalLink className="w-3 h-3" />
                        </a>
                        <a
                          href="https://openrouter.ai/keys"
                          target="_blank"
                          rel="noopener noreferrer"
                          onClick={(e) => handleExternalLinkClick(e, 'https://openrouter.ai/keys')}
                          className="inline-flex items-center gap-1 px-2 py-1 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-l2)] text-[var(--accent-text)] hover:border-[var(--border-interactive)]"
                        >
                          <span>Get OpenRouter Key (sk-or-)</span>
                          <ExternalLink className="w-3 h-3" />
                        </a>
                      </div>

                      <div className="space-y-1">
                        <label
                          htmlFor="wizard-free-key"
                          className="block text-[11px] font-medium text-[var(--text-secondary)]"
                        >
                          Free Provider API Key (stored in Windows DPAPI Vault)
                        </label>
                        <div className="flex items-center gap-2">
                          <div className="relative flex-1">
                            <input
                              id="wizard-free-key"
                              type="password"
                              value={freeApiKey}
                              onChange={(e) => setFreeApiKey(e.target.value)}
                              placeholder="Paste gsk_..., nvapi-..., AIza..., or sk-or-..."
                              className="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-l2)] px-3 py-2 text-xs text-[var(--text-primary)] placeholder:text-[var(--text-muted)] focus-visible:outline-2 focus-visible:outline-[var(--focus-ring)]"
                            />
                          </div>
                          {validatingKey && (
                            <Loader2 className="w-4 h-4 animate-spin text-[var(--accent-text)] shrink-0" />
                          )}
                        </div>
                      </div>

                      {validationResult && (
                        <div
                          data-testid="wizard-key-validation"
                          className={`rounded-xl border px-3 py-2 text-[11px] space-y-1.5 ${
                            validationResult.policy_blocked
                              ? 'border-[var(--warning)] bg-[var(--bg-l2)] text-[var(--warning)]'
                              : validationResult.valid
                              ? 'border-[var(--success)] bg-[var(--bg-l2)] text-[var(--success)]'
                              : 'border-[var(--danger)] bg-[var(--bg-l2)] text-[var(--danger)]'
                          }`}
                        >
                          <div className="flex items-center gap-1.5 font-medium">
                            {validationResult.valid && !validationResult.policy_blocked ? (
                              <CheckCircle2 className="w-3.5 h-3.5 shrink-0" />
                            ) : (
                              <AlertTriangle className="w-3.5 h-3.5 shrink-0" />
                            )}
                            <span>{validationResult.message}</span>
                          </div>
                          {validationResult.policy_blocked && (() => {
                            const privacyUrl =
                              validationResult.privacy_settings_url ||
                              'https://openrouter.ai/settings/privacy';
                            return (
                              <a
                                href={privacyUrl}
                                target="_blank"
                                rel="noopener noreferrer"
                                onClick={(e) => handleExternalLinkClick(e, privacyUrl)}
                                data-testid="openrouter-privacy-link"
                                className="inline-flex items-center gap-1 underline font-semibold text-[var(--accent-text)]"
                              >
                                <span>Open OpenRouter Privacy Settings</span>
                                <ExternalLink className="w-3 h-3" />
                              </a>
                            );
                          })()}
                        </div>
                      )}
                    </div>
                  )}
                </div>

                {/* Path B — Local Offline Models */}
                <div
                  className={`rounded-xl border p-3.5 transition-colors ${
                    selectedPath === 'local'
                      ? 'border-[var(--accent-fill)] bg-[var(--bg-l1)]'
                      : 'border-[var(--border-subtle)] bg-[var(--bg-l2)]'
                  }`}
                >
                  <div className="flex items-start gap-2.5">
                    <input
                      id="wizard-path-local"
                      type="radio"
                      name="onboarding-path"
                      value="local"
                      checked={selectedPath === 'local'}
                      onChange={() => setSelectedPath('local')}
                      className="mt-0.5 accent-[var(--accent-fill)]"
                    />
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center gap-2 flex-wrap">
                        <label htmlFor="wizard-path-local" className="text-xs font-semibold text-[var(--text-primary)] cursor-pointer">
                          Path B — Local Offline Models (Ollama / LM Studio)
                        </label>
                        {localModels.length > 0 && (
                          <span
                            data-testid="local-models-detected-pill"
                            className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] font-semibold border border-[var(--success)] text-[var(--success)] bg-[var(--bg-l2)]"
                          >
                            <Check className="w-3 h-3" />
                            <span>{localModels.length} Local Model{localModels.length === 1 ? '' : 's'} Found</span>
                          </span>
                        )}
                      </div>
                      <p className="text-[11px] text-[var(--text-secondary)] mt-0.5">
                        100% private offline inference with Ollama or LM Studio running on this PC.
                      </p>
                    </div>
                  </div>

                  {selectedPath === 'local' && (
                    <div className="mt-3 ps-6 space-y-2">
                      {localModels.length > 0 ? (
                        <div className="space-y-1">
                          <label
                            htmlFor="wizard-local-model"
                            className="block text-[11px] font-medium text-[var(--text-secondary)]"
                          >
                            Default Local Model
                          </label>
                          <select
                            id="wizard-local-model"
                            value={selectedLocalModel}
                            onChange={(e) => setSelectedLocalModel(e.target.value)}
                            className="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-l2)] px-3 py-2 text-xs text-[var(--text-primary)] focus-visible:outline-2 focus-visible:outline-[var(--focus-ring)]"
                          >
                            {localModels.map((m) => (
                              <option key={m} value={m}>
                                {m}
                              </option>
                            ))}
                          </select>
                        </div>
                      ) : (
                        <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-l2)] p-3 text-[11px] text-[var(--text-secondary)] space-y-1">
                          <div className="font-semibold text-[var(--text-primary)] flex items-center gap-1.5">
                            <Cpu className="w-3.5 h-3.5 text-[var(--accent-text)]" />
                            <span>No local models detected yet</span>
                          </div>
                          <p>
                            Run <code className="font-mono text-[var(--text-primary)]">ollama pull llama3.2</code> in a terminal, or click <strong>Start Server</strong> in LM Studio, then rescan in Settings.
                          </p>
                        </div>
                      )}
                    </div>
                  )}
                </div>

                {/* Path C — Paid / Custom OpenAI-Compatible API */}
                <div
                  className={`rounded-xl border p-3.5 transition-colors ${
                    selectedPath === 'paid_custom'
                      ? 'border-[var(--accent-fill)] bg-[var(--bg-l1)]'
                      : 'border-[var(--border-subtle)] bg-[var(--bg-l2)]'
                  }`}
                >
                  <div className="flex items-start gap-2.5">
                    <input
                      id="wizard-path-paid"
                      type="radio"
                      name="onboarding-path"
                      value="paid_custom"
                      checked={selectedPath === 'paid_custom'}
                      onChange={() => setSelectedPath('paid_custom')}
                      className="mt-0.5 accent-[var(--accent-fill)]"
                    />
                    <div className="min-w-0 flex-1">
                      <label htmlFor="wizard-path-paid" className="text-xs font-semibold text-[var(--text-primary)] cursor-pointer">
                        Path C — Paid / Custom OpenAI-Compatible API
                      </label>
                      <p className="text-[11px] text-[var(--text-secondary)] mt-0.5">
                        Bring your own OpenAI, Anthropic, DeepSeek, or self-hosted OpenAI-compatible server.
                      </p>
                    </div>
                  </div>

                  {selectedPath === 'paid_custom' && (
                    <div className="mt-3 ps-6 space-y-2.5">
                      <div className="flex flex-wrap gap-1.5">
                        {(Object.keys(PAID_PRESETS) as PaidPreset[]).map((preset) => (
                          <button
                            key={preset}
                            type="button"
                            onClick={() => {
                              setPaidPreset(preset);
                              setPaidBaseUrl(PAID_PRESETS[preset].baseUrl);
                              setPaidValidation(null);
                            }}
                            className={`px-2.5 py-1 rounded-lg text-[11px] font-medium border transition-colors ${
                              paidPreset === preset
                                ? 'bg-[var(--accent-tint)] border-[var(--accent-fill)] text-[var(--accent-text)]'
                                : 'bg-[var(--bg-l2)] border-[var(--border-subtle)] text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
                            }`}
                          >
                            {PAID_PRESETS[preset].label}
                          </button>
                        ))}
                      </div>

                      <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                        <div className="space-y-1">
                          <label
                            htmlFor="wizard-paid-base-url"
                            className="block text-[11px] font-medium text-[var(--text-secondary)]"
                          >
                            Base URL
                          </label>
                          <input
                            id="wizard-paid-base-url"
                            type="url"
                            value={paidBaseUrl}
                            onChange={(e) => setPaidBaseUrl(e.target.value)}
                            placeholder="https://api.example.com/v1"
                            className="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-l2)] px-3 py-1.5 text-xs text-[var(--text-primary)] placeholder:text-[var(--text-muted)] focus-visible:outline-2 focus-visible:outline-[var(--focus-ring)]"
                          />
                        </div>
                        <div className="space-y-1">
                          <label
                            htmlFor="wizard-paid-key"
                            className="block text-[11px] font-medium text-[var(--text-secondary)]"
                          >
                            API Key (DPAPI Vault)
                          </label>
                          <input
                            id="wizard-paid-key"
                            type="password"
                            value={paidApiKey}
                            onChange={(e) => setPaidApiKey(e.target.value)}
                            placeholder={PAID_PRESETS[paidPreset].placeholder}
                            className="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-l2)] px-3 py-1.5 text-xs text-[var(--text-primary)] placeholder:text-[var(--text-muted)] focus-visible:outline-2 focus-visible:outline-[var(--focus-ring)]"
                          />
                        </div>
                      </div>

                      <div className="flex items-center gap-2">
                        <button
                          type="button"
                          disabled={testingPaid || !paidApiKey.trim()}
                          onClick={() => void handleTestPaidConnection()}
                          className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium border border-[var(--border-interactive)] bg-[var(--bg-l2)] text-[var(--text-primary)] hover:bg-[var(--bg-l3)] disabled:opacity-50"
                        >
                          {testingPaid ? (
                            <Loader2 className="w-3.5 h-3.5 animate-spin" />
                          ) : (
                            <KeyRound className="w-3.5 h-3.5" />
                          )}
                          <span>Test Connection</span>
                        </button>
                        {paidValidation && (
                          <span
                            className={`text-[11px] font-medium ${
                              paidValidation.valid ? 'text-[var(--success)]' : 'text-[var(--danger)]'
                            }`}
                          >
                            {paidValidation.message}
                          </span>
                        )}
                      </div>
                    </div>
                  )}
                </div>

                {/* Dynamic Provider Privacy Disclosure Strip */}
                <div
                  data-testid="wizard-privacy-disclosure"
                  className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-l1)] px-3.5 py-2.5 flex items-start gap-2 text-[11px] text-[var(--text-secondary)]"
                >
                  <Shield className="w-4 h-4 text-[var(--accent-text)] shrink-0 mt-0.5" />
                  <span>{activeDisclosure}</span>
                </div>
              </div>
            )}

            {step === 2 && (
              <div className="space-y-3">
                <div className="flex items-center justify-between gap-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-l1)] px-3.5 py-2.5 text-xs">
                  <span className="inline-flex items-center gap-1.5 text-[var(--text-secondary)]">
                    <HardDrive className="w-4 h-4 text-[var(--accent-text)]" />
                    <span>
                      Available Disk Space:{' '}
                      <strong className="text-[var(--text-primary)]">
                        {diskInfo ? formatBytes(diskInfo.free_bytes) : 'Checking…'}
                      </strong>
                    </span>
                  </span>
                  {selectedBytes > 0 && (
                    <span className="text-[11px] text-[var(--text-secondary)]">
                      Required (2× + 500 MB):{' '}
                      <strong
                        className={
                          diskInsufficient
                            ? 'text-[var(--danger)]'
                            : 'text-[var(--success)]'
                        }
                      >
                        {formatBytes(requiredDiskBytes)}
                      </strong>
                    </span>
                  )}
                </div>

                {diskInsufficient && (
                  <div
                    role="alert"
                    data-testid="wizard-disk-guard-alert"
                    className="rounded-xl border border-[var(--danger)] bg-[var(--bg-l1)] px-3.5 py-2.5 flex items-start gap-2 text-xs text-[var(--danger)]"
                  >
                    <AlertTriangle className="w-4 h-4 shrink-0 mt-0.5" />
                    <span>
                      Not enough free disk space for the selected packs. Need{' '}
                      {formatBytes(requiredDiskBytes)} free, but only{' '}
                      {formatBytes(freeDiskBytes)} available. Deselect a pack or free disk space.
                    </span>
                  </div>
                )}

                {loadingPacks ? (
                  <div className="py-8 flex items-center justify-center gap-2 text-xs text-[var(--text-secondary)]">
                    <Loader2 className="w-4 h-4 animate-spin text-[var(--accent-text)]" />
                    <span>Loading optional packs…</span>
                  </div>
                ) : (
                  <div className="space-y-2.5">
                    {packs.map((pack) => {
                      const checked = selectedPackIds.includes(pack.id);
                      return (
                        <div
                          key={pack.id}
                          className={`block rounded-xl border p-3 transition-colors ${
                            checked
                              ? 'border-[var(--accent-fill)] bg-[var(--bg-l1)]'
                              : 'border-[var(--border-subtle)] bg-[var(--bg-l2)] hover:border-[var(--border-interactive)]'
                          }`}
                        >
                          <div className="flex items-start gap-3">
                            <input
                              id={`wizard-pack-${pack.id}`}
                              type="checkbox"
                              checked={checked}
                              disabled={pack.installed}
                              onChange={() => togglePackSelection(pack.id)}
                              className="mt-1 accent-[var(--accent-fill)]"
                            />
                            <div className="min-w-0 flex-1 space-y-1">
                              <div className="flex items-center justify-between gap-2 flex-wrap">
                                <label
                                  htmlFor={`wizard-pack-${pack.id}`}
                                  className="text-xs font-semibold text-[var(--text-primary)] cursor-pointer"
                                >
                                  {pack.name}
                                </label>
                                <div className="flex items-center gap-1.5">
                                  <span className="px-2 py-0.5 rounded-full text-[10px] font-medium border border-[var(--border-subtle)] bg-[var(--bg-l3)] text-[var(--text-secondary)]">
                                    {formatBytes(pack.expected_bytes)}
                                  </span>
                                  <span className="px-2 py-0.5 rounded-full text-[10px] font-medium bg-[var(--accent-tint)] text-[var(--accent-text)]">
                                    {pack.license}
                                  </span>
                                </div>
                              </div>
                              <p className="text-[11px] text-[var(--text-secondary)] leading-relaxed">
                                {pack.description}
                              </p>
                              {pack.provenance_notice && (
                                <p className="text-[10px] text-[var(--warning)] leading-relaxed">
                                  {pack.provenance_notice}
                                </p>
                              )}
                            </div>
                          </div>
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>
            )}

            {step === 3 && (
              <div className="space-y-4">
                <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-l1)] p-3.5 space-y-2">
                  <div className="text-xs font-semibold text-[var(--text-primary)]">
                    Workspace &amp; Appearance
                  </div>
                  <div className="text-[11px] text-[var(--text-secondary)]">
                    Workspace directory:{' '}
                    <code className="font-mono text-[var(--text-primary)]">
                      {workspaceDir || 'Default Local Workspace'}
                    </code>
                  </div>
                  <div className="flex flex-wrap items-center gap-2 pt-1">
                    {(['dark', 'light', 'system'] as ThemePreference[]).map((t) => (
                      <button
                        key={t}
                        type="button"
                        onClick={() => onSetTheme(t)}
                        className={`px-2.5 py-1 rounded-lg text-xs font-medium border capitalize transition-colors ${
                          theme === t
                            ? 'bg-[var(--accent-tint)] border-[var(--accent-fill)] text-[var(--accent-text)]'
                            : 'bg-[var(--bg-l2)] border-[var(--border-subtle)] text-[var(--text-secondary)]'
                        }`}
                      >
                        {t}
                      </button>
                    ))}
                    <span className="text-[var(--text-muted)] text-xs">|</span>
                    <button
                      type="button"
                      onClick={() => onSetPalette('atelier-clay')}
                      className={`px-2.5 py-1 rounded-lg text-xs font-medium border transition-colors ${
                        palette === 'atelier-clay'
                          ? 'bg-[var(--accent-tint)] border-[var(--accent-fill)] text-[var(--accent-text)]'
                          : 'bg-[var(--bg-l2)] border-[var(--border-subtle)] text-[var(--text-secondary)]'
                      }`}
                    >
                      Atelier Clay
                    </button>
                    <button
                      type="button"
                      title="Deep obsidian pine with emerald accents"
                      onClick={() => onSetPalette('doomsday-parchment')}
                      className={`px-2.5 py-1 rounded-lg text-xs font-medium border transition-colors ${
                        palette === 'doomsday-parchment'
                          ? 'bg-[var(--accent-tint)] border-[var(--accent-fill)] text-[var(--accent-text)]'
                          : 'bg-[var(--bg-l2)] border-[var(--border-subtle)] text-[var(--text-secondary)]'
                      }`}
                    >
                      Emerald Pine
                    </button>
                  </div>
                </div>

                <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-l1)] p-3.5 space-y-2">
                  <div className="text-xs font-semibold text-[var(--text-primary)] flex items-center gap-1.5">
                    <Server className="w-3.5 h-3.5 text-[var(--accent-text)]" />
                    <span>Detected Host Environment &amp; Security</span>
                  </div>
                  <div className="flex flex-wrap gap-2">
                    <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full text-[11px] font-medium border border-[var(--border-subtle)] bg-[var(--bg-l2)] text-[var(--text-primary)]">
                      <ShieldCheck className="w-3.5 h-3.5 text-[var(--success)]" />
                      <span>Global Quick-Summon: Ctrl+Shift+O</span>
                    </span>
                    <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full text-[11px] font-medium border border-[var(--border-subtle)] bg-[var(--bg-l2)] text-[var(--text-primary)]">
                      <span>
                        Sandbox:{' '}
                        {probes?.probes?.docker?.available
                          ? 'Docker Ready'
                          : probes?.probes?.wsl2?.available
                          ? `WSL2 (${probes.probes.wsl2.default_distro || 'Ready'})`
                          : 'Local Workspace Jail'}
                      </span>
                    </span>
                    <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full text-[11px] font-medium border border-[var(--border-subtle)] bg-[var(--bg-l2)] text-[var(--text-primary)]">
                      <span>
                        Tailscale:{' '}
                        {probes?.probes?.tailscale?.available
                          ? probes.probes.tailscale.hostname || 'Connected'
                          : 'Not detected'}
                      </span>
                    </span>
                  </div>
                </div>

                {selectedPackIds.length > 0 && (
                  <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-l1)] px-3.5 py-2.5 flex items-center gap-2 text-xs text-[var(--text-secondary)]">
                    <Download className="w-4 h-4 text-[var(--accent-text)] shrink-0" />
                    <span>
                      {selectedPackIds.length} optional pack
                      {selectedPackIds.length === 1 ? '' : 's'} will download in the background as soon as you enter chat.
                    </span>
                  </div>
                )}
              </div>
            )}

            {submitError && (
              <div
                role="alert"
                className="rounded-xl border border-[var(--danger)] bg-[var(--bg-l1)] px-3 py-2 text-xs text-[var(--danger)]"
              >
                {submitError}
              </div>
            )}
          </div>

          {/* Persistent Footer */}
          <div className="px-6 py-3.5 border-t border-[var(--border-subtle)] bg-[var(--bg-l1)] space-y-2.5">
            <div className="flex items-center justify-between gap-2 flex-wrap">
              <button
                type="button"
                disabled={submitting}
                onClick={() => void handleSkipDemo()}
                className="text-xs font-medium text-[var(--text-secondary)] hover:text-[var(--text-primary)] underline underline-offset-2 focus-visible:outline-2 focus-visible:outline-[var(--focus-ring)]"
              >
                Skip &amp; Explore Demo/Offline Mode
              </button>

              <div className="flex items-center gap-2">
                {step > 1 && (
                  <button
                    type="button"
                    disabled={submitting}
                    onClick={() => setStep((s) => (s > 1 ? ((s - 1) as 1 | 2 | 3) : s))}
                    className="px-3.5 py-1.5 rounded-xl text-xs font-medium border border-[var(--border-subtle)] bg-[var(--bg-l2)] text-[var(--text-primary)] hover:bg-[var(--bg-l3)]"
                  >
                    Back
                  </button>
                )}
                {step < 3 ? (
                  <button
                    type="button"
                    disabled={step === 2 && diskInsufficient}
                    onClick={() => setStep((s) => (s < 3 ? ((s + 1) as 1 | 2 | 3) : s))}
                    className="px-4 py-1.5 rounded-xl text-xs font-semibold bg-[var(--accent-fill)] text-[var(--accent-fill-text)] hover:brightness-110 disabled:opacity-50"
                  >
                    Continue
                  </button>
                ) : (
                  <button
                    type="button"
                    disabled={submitting}
                    onClick={() => void handleFinish()}
                    className="inline-flex items-center gap-1.5 px-4 py-1.5 rounded-xl text-xs font-semibold bg-[var(--accent-fill)] text-[var(--accent-fill-text)] hover:brightness-110 disabled:opacity-50"
                  >
                    {submitting && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
                    <span>Start Chatting</span>
                  </button>
                )}
              </div>
            </div>

            {/* Persistent Zero-Telemetry Honesty Pill */}
            <div className="flex items-center justify-center">
              <span className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full text-[11px] font-medium border border-[var(--border-subtle)] bg-[var(--bg-l2)] text-[var(--text-secondary)]">
                <ShieldCheck className="w-3.5 h-3.5 text-[var(--success)]" />
                <span>Zero Telemetry · Chats, files, and memory stay on this PC</span>
              </span>
            </div>
          </div>
        </DialogPopup>
      </DialogPortal>
    </DialogRoot>
  );
};

export default FirstRunWizard;
