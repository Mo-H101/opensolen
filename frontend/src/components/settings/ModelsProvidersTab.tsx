import React, { useMemo, useState } from 'react';
import {
  AlertTriangle,
  CheckCircle2,
  Cpu,
  ExternalLink,
  HardDrive,
  KeyRound,
  Loader2,
  RefreshCw,
  Server,
  Trash2,
  Upload,
} from 'lucide-react';
import {
  type HostProbesResponse,
  type ImportKeysResponse,
  type ModelItem,
  type SettingsPayload,
  type VaultStatusResponse,
  importEnvToVault,
  importKeys,
  patchSettings,
  validateProviderKey,
} from '../../api/opensolen';
import { handleExternalLinkClick } from '../../utils/externalLinks';
import {
  AccordionHeader,
  AccordionItem,
  AccordionPanel,
  AccordionRoot,
  AccordionTrigger,
} from '../ui/Accordion';
import { Switch } from '../ui/Switch';
import {
  SettingsSection,
  SettingsSlideOverDrawer,
  SettingsSummaryRow,
  isImeComposing,
} from './SettingsPrimitives';

interface CloudProviderMeta {
  id: string;
  name: string;
  secretKey: string;
  providerSlug: string;
  placeholder: string;
  keyUrl: string;
  tagline: string;
  tierBadge: string;
}

const CLOUD_PROVIDERS: CloudProviderMeta[] = [
  {
    id: 'groq',
    name: 'Groq',
    secretKey: 'groq_api_key',
    providerSlug: 'groq',
    placeholder: 'gsk_...',
    keyUrl: 'https://console.groq.com/keys',
    tagline: 'Ultra-fast Llama & Qwen inference (Free tier available)',
    tierBadge: 'Free Tier',
  },
  {
    id: 'nvidia',
    name: 'NVIDIA NIM',
    secretKey: 'nvidia_api_key',
    providerSlug: 'nvidia',
    placeholder: 'nvapi-...',
    keyUrl: 'https://build.nvidia.com',
    tagline: 'DeepSeek, Llama & Nemotron hosted on NVIDIA NIM',
    tierBadge: 'Free Tier',
  },
  {
    id: 'google',
    name: 'Google AI Studio',
    secretKey: 'google_api_key',
    providerSlug: 'google',
    placeholder: 'AIza...',
    keyUrl: 'https://aistudio.google.com/apikey',
    tagline: 'Gemini 2.5 Flash & Pro models',
    tierBadge: 'Free Tier',
  },
  {
    id: 'openrouter',
    name: 'OpenRouter',
    secretKey: 'openrouter_api_key',
    providerSlug: 'openrouter',
    placeholder: 'sk-or-...',
    keyUrl: 'https://openrouter.ai/keys',
    tagline: 'Unified gateway to 200+ free and paid models',
    tierBadge: 'Free & Paid',
  },
  {
    id: 'openai',
    name: 'OpenAI',
    secretKey: 'openai_api_key',
    providerSlug: 'openai',
    placeholder: 'sk-...',
    keyUrl: 'https://platform.openai.com/api-keys',
    tagline: 'GPT-4o, o3, and reasoning models',
    tierBadge: 'BYOK',
  },
  {
    id: 'anthropic',
    name: 'Anthropic',
    secretKey: 'anthropic_api_key',
    providerSlug: 'anthropic',
    placeholder: 'sk-ant-...',
    keyUrl: 'https://console.anthropic.com/settings/keys',
    tagline: 'Claude Sonnet & Opus models',
    tierBadge: 'BYOK',
  },
  {
    id: 'deepseek',
    name: 'DeepSeek',
    secretKey: 'deepseek_api_key',
    providerSlug: 'deepseek',
    placeholder: 'sk-...',
    keyUrl: 'https://platform.deepseek.com/api_keys',
    tagline: 'DeepSeek Chat & R1 reasoning',
    tierBadge: 'BYOK',
  },
];

const API_KEY_PREFIXES = ['nvapi-', 'AIza', 'gsk_', 'sk-or-', 'sk-ant-', 'sk-'];

function looksLikeApiKey(val: string): boolean {
  const t = val.trim();
  return API_KEY_PREFIXES.some((p) => t.startsWith(p));
}

export interface ModelsProvidersTabProps {
  settings: SettingsPayload;
  models: ModelItem[];
  selectedModelId: string;
  probes: HostProbesResponse | null;
  vaultStatus: VaultStatusResponse | null;
  onSelectModel: (id: string) => void;
  onModelsRefresh: () => void | Promise<void>;
  onSettingsUpdated: (next: SettingsPayload) => void;
  onRescanLocal: () => Promise<void>;
  onSaveStatus: (state: 'saving' | 'saved' | 'error', error?: string) => void;
  onRestartNeeded: (reasons: string[]) => void;
}

type DrawerTarget =
  | { kind: 'cloud'; provider: CloudProviderMeta }
  | { kind: 'local'; runtime: 'ollama' | 'lmstudio' }
  | { kind: 'custom' }
  | { kind: 'bulk_import' }
  | null;

export const ModelsProvidersTab: React.FC<ModelsProvidersTabProps> = ({
  settings,
  models,
  selectedModelId,
  probes,
  vaultStatus,
  onSelectModel,
  onModelsRefresh,
  onSettingsUpdated,
  onRescanLocal,
  onSaveStatus,
  onRestartNeeded,
}) => {
  const [drawerTarget, setDrawerTarget] = useState<DrawerTarget>(null);
  const [returnFocusEl, setReturnFocusEl] = useState<HTMLElement | null>(null);

  // Drawer local state
  const [keyInput, setKeyInput] = useState('');
  const [verifyState, setVerifyState] = useState<'idle' | 'checking' | 'ok' | 'error'>('idle');
  const [verifyMsg, setVerifyMsg] = useState<string | null>(null);
  const [savingDrawer, setSavingDrawer] = useState(false);

  // Local runtime / Custom endpoint state
  const [localUrlInput, setLocalUrlInput] = useState('');
  const [customNameInput, setCustomNameInput] = useState('');
  const [customUrlInput, setCustomUrlInput] = useState('');
  const [customUrlError, setCustomUrlError] = useState<string | null>(null);

  // Bulk import state
  const [bulkText, setBulkText] = useState('');
  const [bulkPreview, setBulkPreview] = useState<ImportKeysResponse | null>(null);
  const [bulkBusy, setBulkBusy] = useState(false);
  const [rescanning, setRescanning] = useState(false);

  const secrets = settings.secrets || {};
  const routerPlatformCounts = settings.router_sync?.platform_counts || {};

  const providerModelCount = (slug: string): number => {
    const fromRouter = routerPlatformCounts[slug];
    const fromList = models.filter(
      (m) => (m.provider || '').toLowerCase() === slug.toLowerCase()
    ).length;
    return Math.max(fromList, typeof fromRouter === 'number' ? fromRouter : 0);
  };

  const { configuredCloud, availableCloud } = useMemo(() => {
    const conf: CloudProviderMeta[] = [];
    const avail: CloudProviderMeta[] = [];
    for (const p of CLOUD_PROVIDERS) {
      if (secrets[p.secretKey]?.configured) {
        conf.push(p);
      } else {
        avail.push(p);
      }
    }
    return { configuredCloud: conf, availableCloud: avail };
  }, [secrets]);

  const legacyInvalidBaseUrl =
    Boolean(settings.models?.custom_base_url) &&
    looksLikeApiKey(settings.models.custom_base_url);

  const openCloudDrawer = (provider: CloudProviderMeta, el: HTMLElement | null) => {
    setReturnFocusEl(el);
    setKeyInput('');
    setVerifyState('idle');
    setVerifyMsg(null);
    setDrawerTarget({ kind: 'cloud', provider });
  };

  const openLocalDrawer = (runtime: 'ollama' | 'lmstudio', el: HTMLElement | null) => {
    setReturnFocusEl(el);
    setLocalUrlInput(
      runtime === 'ollama'
        ? settings.models?.ollama_base_url || 'http://127.0.0.1:11434'
        : settings.models?.lmstudio_base_url || 'http://127.0.0.1:1234/v1'
    );
    setVerifyState('idle');
    setVerifyMsg(null);
    setDrawerTarget({ kind: 'local', runtime });
  };

  const openCustomDrawer = (el: HTMLElement | null) => {
    setReturnFocusEl(el);
    setCustomNameInput(settings.models?.custom_provider_name || '');
    setCustomUrlInput(settings.models?.custom_base_url || '');
    setCustomUrlError(
      legacyInvalidBaseUrl
        ? 'That looks like an API key — paste it into a provider key field instead.'
        : null
    );
    setKeyInput('');
    setVerifyState('idle');
    setVerifyMsg(null);
    setDrawerTarget({ kind: 'custom' });
  };

  const handleVerifyCloudKey = async (provider: CloudProviderMeta) => {
    const trimmed = keyInput.trim();
    if (!trimmed) return;
    setVerifyState('checking');
    setVerifyMsg('Checking key…');
    try {
      const res = await validateProviderKey({
        provider: provider.providerSlug,
        api_key: trimmed,
      });
      if (res.valid) {
        setVerifyState('ok');
        setVerifyMsg(res.message || 'Connected');
      } else {
        setVerifyState('error');
        setVerifyMsg(res.message || 'Key verification failed.');
      }
    } catch (err) {
      setVerifyState('error');
      setVerifyMsg(err instanceof Error ? err.message : 'Unable to verify key.');
    }
  };

  const handleSaveCloudKey = async (provider: CloudProviderMeta) => {
    const trimmed = keyInput.trim();
    if (!trimmed) return;
    setSavingDrawer(true);
    onSaveStatus('saving');
    try {
      const res = await patchSettings({
        secrets: { [provider.secretKey]: trimmed },
      });
      onSettingsUpdated(res.settings);
      if (res.restart_required && res.restart_reasons?.length) {
        onRestartNeeded(res.restart_reasons);
      }
      await Promise.resolve(onModelsRefresh());
      setKeyInput('');
      setVerifyState('ok');
      setVerifyMsg('Connected & saved to DPAPI vault');
      onSaveStatus('saved');
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Failed to save API key.';
      setVerifyState('error');
      setVerifyMsg(msg);
      onSaveStatus('error', msg);
    } finally {
      setSavingDrawer(false);
    }
  };

  const handleRemoveCloudKey = async (provider: CloudProviderMeta) => {
    setSavingDrawer(true);
    onSaveStatus('saving');
    try {
      const res = await patchSettings({
        secrets: { [provider.secretKey]: '' },
      });
      onSettingsUpdated(res.settings);
      await Promise.resolve(onModelsRefresh());
      setKeyInput('');
      setVerifyState('idle');
      setVerifyMsg('Key removed from vault.');
      onSaveStatus('saved');
    } catch (err) {
      onSaveStatus('error', err instanceof Error ? err.message : 'Failed to remove key.');
    } finally {
      setSavingDrawer(false);
    }
  };

  const handleSaveLocalRuntime = async (runtime: 'ollama' | 'lmstudio') => {
    setSavingDrawer(true);
    onSaveStatus('saving');
    try {
      const field = runtime === 'ollama' ? 'ollama_base_url' : 'lmstudio_base_url';
      const res = await patchSettings({
        models: { [field]: localUrlInput.trim() },
      });
      onSettingsUpdated(res.settings);
      await onRescanLocal();
      onSaveStatus('saved');
      setDrawerTarget(null);
    } catch (err) {
      onSaveStatus('error', err instanceof Error ? err.message : 'Failed to update runtime URL.');
    } finally {
      setSavingDrawer(false);
    }
  };

  const handleSaveCustomEndpoint = async () => {
    const cleanUrl = customUrlInput.trim();
    if (cleanUrl && looksLikeApiKey(cleanUrl)) {
      setCustomUrlError(
        'That looks like an API key — paste it into the matching provider key field above (or the Custom API Key field) instead.'
      );
      return;
    }
    setCustomUrlError(null);
    setSavingDrawer(true);
    onSaveStatus('saving');
    try {
      const payload: Record<string, unknown> = {
        models: {
          custom_provider_name: customNameInput.trim(),
          custom_base_url: cleanUrl,
        },
      };
      if (keyInput.trim()) {
        payload.secrets = { custom_api_key: keyInput.trim() };
      }
      const res = await patchSettings(payload);
      onSettingsUpdated(res.settings);
      if (res.restart_required && res.restart_reasons?.length) {
        onRestartNeeded(res.restart_reasons);
      }
      await Promise.resolve(onModelsRefresh());
      setKeyInput('');
      onSaveStatus('saved');
      setDrawerTarget(null);
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Failed to save custom endpoint.';
      setCustomUrlError(msg);
      onSaveStatus('error', msg);
    } finally {
      setSavingDrawer(false);
    }
  };

  const handleBulkPreview = async () => {
    const trimmed = bulkText.trim();
    if (!trimmed) return;
    setBulkBusy(true);
    try {
      const res = await importKeys(trimmed, true);
      setBulkPreview(res);
    } catch (err) {
      onSaveStatus('error', err instanceof Error ? err.message : 'Failed to parse keys.');
    } finally {
      setBulkBusy(false);
    }
  };

  const handleBulkCommit = async () => {
    const trimmed = bulkText.trim();
    if (!trimmed) return;
    setBulkBusy(true);
    onSaveStatus('saving');
    try {
      const res = await importKeys(trimmed, false);
      setBulkPreview(res);
      if (res.settings) onSettingsUpdated(res.settings);
      await Promise.resolve(onModelsRefresh());
      setBulkText('');
      onSaveStatus('saved');
    } catch (err) {
      onSaveStatus('error', err instanceof Error ? err.message : 'Bulk import failed.');
    } finally {
      setBulkBusy(false);
    }
  };

  const handleRescan = async () => {
    setRescanning(true);
    try {
      await onRescanLocal();
    } finally {
      setRescanning(false);
    }
  };

  const handleRoutingToggle = async (checked: boolean) => {
    onSaveStatus('saving');
    try {
      const res = await patchSettings({ models: { model_routing_enabled: checked } });
      onSettingsUpdated(res.settings);
      onSaveStatus('saved');
    } catch (err) {
      onSaveStatus('error', err instanceof Error ? err.message : 'Failed to update routing.');
    }
  };

  const handleDefaultModelChange = async (nextId: string) => {
    onSelectModel(nextId);
    onSaveStatus('saving');
    try {
      const res = await patchSettings({ models: { default_model: nextId } });
      onSettingsUpdated(res.settings);
      onSaveStatus('saved');
    } catch (err) {
      onSaveStatus('error', err instanceof Error ? err.message : 'Failed to save default model.');
    }
  };

  const ollamaRunning = Boolean(probes?.probes?.ollama?.available);
  const lmStudioRunning = Boolean(probes?.probes?.lmstudio?.available);

  const renderProviderRow = (provider: CloudProviderMeta) => {
    const status = secrets[provider.secretKey];
    const configured = Boolean(status?.configured);
    const count = providerModelCount(provider.providerSlug);
    return (
      <SettingsSummaryRow
        key={provider.id}
        testId={`provider-row-${provider.id}`}
        icon={<KeyRound className="w-4 h-4" />}
        title={provider.name}
        subtitle={
          configured
            ? `Key ending in ••••${status?.last4 || '****'} · Encrypted in DPAPI vault`
            : provider.tagline
        }
        badge={
          configured ? (
            <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-medium bg-[var(--accent-tint)] text-[var(--success)]">
              <CheckCircle2 className="w-3 h-3" />
              <span>Connected</span>
            </span>
          ) : (
            <span className="inline-flex items-center px-2 py-0.5 rounded-full text-[11px] font-medium bg-[var(--bg-l1)] border border-[var(--border-subtle)] text-[var(--text-secondary)]">
              {provider.tierBadge}
            </span>
          )
        }
        meta={count > 0 ? `${count} model${count === 1 ? '' : 's'}` : undefined}
        actionLabel="Configure"
        onAction={(el) => openCloudDrawer(provider, el)}
      />
    );
  };

  return (
    <div className="space-y-8" data-testid="settings-content-models">
      {/* Legacy invalid Custom Base URL recovery banner */}
      {legacyInvalidBaseUrl && (() => {
        const rawMisplaced = (settings.models?.custom_base_url || '').trim();
        const detectedTarget = rawMisplaced.startsWith('nvapi-')
          ? { label: 'NVIDIA NIM', secretKey: 'nvidia_api_key' }
          : rawMisplaced.startsWith('gsk_')
            ? { label: 'Groq', secretKey: 'groq_api_key' }
            : rawMisplaced.startsWith('AIza')
              ? { label: 'Google AI Studio', secretKey: 'google_api_key' }
              : rawMisplaced.startsWith('sk-or-')
                ? { label: 'OpenRouter', secretKey: 'openrouter_api_key' }
                : rawMisplaced.startsWith('sk-ant-')
                  ? { label: 'Anthropic', secretKey: 'anthropic_api_key' }
                  : { label: 'Custom Provider', secretKey: 'custom_api_key' };

        return (
          <div
            role="alert"
            className="rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-l2)] p-4 flex flex-wrap items-center justify-between gap-3"
          >
            <div className="flex items-start gap-2.5 text-[12.5px]">
              <AlertTriangle className="w-4 h-4 text-[var(--warning)] shrink-0 mt-0.5" />
              <div>
                <div className="font-semibold text-[var(--text-primary)]">
                  Custom Base URL looks like an API key
                </div>
                <p className="text-[var(--text-secondary)] mt-0.5">
                  Clear the invalid URL and move your key safely to the encrypted vault.
                </p>
              </div>
            </div>
            <button
              type="button"
              data-testid="recover-base-url-move-key"
              onClick={async () => {
                onSaveStatus('saving');
                try {
                  const res = await patchSettings({
                    models: { custom_base_url: '' },
                    secrets: { [detectedTarget.secretKey]: rawMisplaced },
                  });
                  onSettingsUpdated(res.settings);
                  await Promise.resolve(onModelsRefresh());
                  onSaveStatus('saved');
                } catch (err) {
                  onSaveStatus('error', err instanceof Error ? err.message : 'Recovery failed.');
                }
              }}
              className="px-3 py-1.5 rounded-[8px] text-[12px] font-semibold bg-[var(--accent-fill)] text-[var(--accent-fill-text)] shrink-0"
            >
              Move key to {detectedTarget.label}
            </button>
          </div>
        );
      })()}

      {/* Default Model & Routing */}
      <SettingsSection
        title="Default Model & Smart Routing"
        description="Choose your default model or let OpenSolen route automatically across healthy providers."
      >
        <div className="rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-l2)] p-4 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <label
              htmlFor="settings-default-model"
              className="text-[13px] font-medium text-[var(--text-primary)]"
            >
              Default Chat Model
            </label>
            <select
              id="settings-default-model"
              value={settings.models?.default_model || selectedModelId || 'auto'}
              onChange={(e) => void handleDefaultModelChange(e.target.value)}
              className="min-w-[220px] max-w-full px-3 py-1.5 rounded-[8px] border border-[var(--border-subtle)] bg-[var(--bg-l1)] text-[13px] text-[var(--text-primary)]"
            >
              <option value="auto">Auto (Smart Routing)</option>
              {models.map((m) => (
                <option key={m.id} value={m.id}>
                  {m.name || m.id}
                </option>
              ))}
            </select>
          </div>

          <div className="pt-3 border-t border-[var(--border-subtle)] flex items-center justify-between gap-4">
            <div>
              <div className="text-[13px] font-medium text-[var(--text-primary)]">
                Smart Model Routing &amp; Automatic Fallback
              </div>
              <p className="text-[12px] text-[var(--text-secondary)]">
                Automatically fail over when a provider rate-limits or cools down.
              </p>
            </div>
            <Switch
              checked={Boolean(settings.models?.model_routing_enabled)}
              onCheckedChange={(checked) => void handleRoutingToggle(checked)}
              aria-label="Smart Model Routing"
            />
          </div>
        </div>
      </SettingsSection>

      {/* Configured Providers (Pinned at Top) */}
      <SettingsSection
        title="Configured Providers"
        description={
          vaultStatus?.protector
            ? `API keys are stored encrypted via ${vaultStatus.protector} — never written to plaintext settings.`
            : 'Active providers ready for chat and smart routing.'
        }
        action={
          <div className="flex items-center gap-2">
            <button
              type="button"
              data-testid="open-bulk-key-import"
              onClick={(e) => {
                setReturnFocusEl(e.currentTarget);
                setBulkPreview(null);
                setDrawerTarget({ kind: 'bulk_import' });
              }}
              className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-[8px] text-[12px] font-medium border border-[var(--border-subtle)] bg-[var(--bg-l2)] text-[var(--text-primary)] hover:bg-[var(--bg-l3)] transition-colors duration-150"
            >
              <Upload className="w-3.5 h-3.5" />
              <span>Bulk Import Keys</span>
            </button>
          </div>
        }
      >
        {configuredCloud.length === 0 ? (
          <div className="rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-l2)] px-4 py-4 text-[12.5px] text-[var(--text-secondary)]">
            No cloud API keys configured yet. Pick any free-tier provider below to get started.
          </div>
        ) : (
          configuredCloud.map(renderProviderRow)
        )}
      </SettingsSection>

      {/* Available Cloud Providers */}
      {availableCloud.length > 0 && (
        <SettingsSection
          title="Available Cloud Providers"
          description="Click Configure to add an encrypted API key and verify connectivity."
        >
          {availableCloud.map(renderProviderRow)}
        </SettingsSection>
      )}

      {/* Local Runtimes & Custom Endpoint */}
      <SettingsSection
        title="Local Runtimes & Custom Endpoints"
        description="Run models 100% offline with Ollama or LM Studio, or connect any OpenAI-compatible server."
        action={
          <button
            type="button"
            disabled={rescanning}
            data-testid="rescan-local-runtimes-button"
            onClick={() => void handleRescan()}
            className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-[8px] text-[12px] font-medium border border-[var(--border-subtle)] bg-[var(--bg-l2)] text-[var(--text-primary)] hover:bg-[var(--bg-l3)] transition-colors duration-150 disabled:opacity-60"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${rescanning ? 'animate-spin' : ''}`} />
            <span>{rescanning ? 'Scanning…' : 'Rescan'}</span>
          </button>
        }
      >
        <SettingsSummaryRow
          testId="local-provider-row-ollama"
          icon={<HardDrive className="w-4 h-4" />}
          title="Ollama"
          subtitle={
            ollamaRunning
              ? probes?.probes?.ollama?.models?.slice(0, 3).join(', ') ||
                settings.models?.ollama_base_url ||
                'http://127.0.0.1:11434'
              : 'Not detected on :11434'
          }
          badge={
            <span
              className={`inline-flex items-center px-2 py-0.5 rounded-full text-[11px] font-medium ${
                ollamaRunning
                  ? 'bg-[var(--accent-tint)] text-[var(--success)]'
                  : 'bg-[var(--bg-l1)] border border-[var(--border-subtle)] text-[var(--text-muted)]'
              }`}
            >
              {ollamaRunning
                ? `Online · ${probes?.probes?.ollama?.models?.length || 0} model${(probes?.probes?.ollama?.models?.length || 0) === 1 ? '' : 's'}`
                : 'Offline'}
            </span>
          }
          actionLabel="Configure"
          onAction={(el) => openLocalDrawer('ollama', el)}
        />

        <SettingsSummaryRow
          testId="local-provider-row-lmstudio"
          icon={<Cpu className="w-4 h-4" />}
          title="LM Studio"
          subtitle={
            lmStudioRunning
              ? probes?.probes?.lmstudio?.models?.slice(0, 3).join(', ') ||
                settings.models?.lmstudio_base_url ||
                'http://127.0.0.1:1234/v1'
              : 'Not detected on :1234'
          }
          badge={
            <span
              className={`inline-flex items-center px-2 py-0.5 rounded-full text-[11px] font-medium ${
                lmStudioRunning
                  ? 'bg-[var(--accent-tint)] text-[var(--success)]'
                  : 'bg-[var(--bg-l1)] border border-[var(--border-subtle)] text-[var(--text-muted)]'
              }`}
            >
              {lmStudioRunning
                ? `Online · ${probes?.probes?.lmstudio?.models?.length || 0} model${(probes?.probes?.lmstudio?.models?.length || 0) === 1 ? '' : 's'}`
                : 'Offline'}
            </span>
          }
          actionLabel="Configure"
          onAction={(el) => openLocalDrawer('lmstudio', el)}
        />

        <SettingsSummaryRow
          testId="provider-row-custom"
          icon={<Server className="w-4 h-4" />}
          title={settings.models?.custom_provider_name || 'Custom OpenAI-Compatible'}
          subtitle={
            settings.models?.custom_base_url || 'Connect vLLM, LiteLLM, Together, or self-hosted APIs'
          }
          badge={
            settings.models?.custom_base_url && !legacyInvalidBaseUrl ? (
              <span className="inline-flex items-center px-2 py-0.5 rounded-full text-[11px] font-medium bg-[var(--accent-tint)] text-[var(--success)]">
                Configured
              </span>
            ) : undefined
          }
          actionLabel="Configure"
          onAction={(el) => openCustomDrawer(el)}
        />
      </SettingsSection>

      {/* 480px Slide-Over Drawer for Provider Configuration */}
      <SettingsSlideOverDrawer
        open={drawerTarget !== null}
        title={
          drawerTarget?.kind === 'cloud'
            ? `Configure ${drawerTarget.provider.name}`
            : drawerTarget?.kind === 'local'
              ? drawerTarget.runtime === 'ollama'
                ? 'Configure Ollama'
                : 'Configure LM Studio'
              : drawerTarget?.kind === 'custom'
                ? 'Custom OpenAI-Compatible Endpoint'
                : 'Bulk Import API Keys'
        }
        subtitle={
          drawerTarget?.kind === 'cloud'
            ? drawerTarget.provider.tagline
            : drawerTarget?.kind === 'bulk_import'
              ? 'Paste .env lines or JSON — preview before importing into DPAPI vault'
              : undefined
        }
        onClose={() => setDrawerTarget(null)}
        returnFocusTo={returnFocusEl}
        testId="provider-config-drawer"
        footer={
          drawerTarget?.kind === 'cloud' ? (
            <>
              <div>
                {secrets[drawerTarget.provider.secretKey]?.configured && (
                  <button
                    type="button"
                    disabled={savingDrawer}
                    onClick={() => void handleRemoveCloudKey(drawerTarget.provider)}
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-[8px] text-[12.5px] font-medium border border-[var(--border-subtle)] bg-[var(--bg-l2)] text-[var(--danger)] hover:bg-[var(--bg-l3)]"
                  >
                    <Trash2 className="w-3.5 h-3.5" />
                    <span>Remove Key</span>
                  </button>
                )}
              </div>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  disabled={savingDrawer || !keyInput.trim() || verifyState === 'checking'}
                  onClick={() => void handleVerifyCloudKey(drawerTarget.provider)}
                  className="px-3 py-1.5 rounded-[8px] text-[12.5px] font-medium border border-[var(--border-subtle)] bg-[var(--bg-l2)] text-[var(--text-primary)] hover:bg-[var(--bg-l3)] disabled:opacity-50"
                >
                  Verify
                </button>
                <button
                  type="button"
                  disabled={savingDrawer || !keyInput.trim()}
                  onClick={() => void handleSaveCloudKey(drawerTarget.provider)}
                  className="px-3.5 py-1.5 rounded-[8px] text-[12.5px] font-semibold bg-[var(--accent-fill)] text-[var(--accent-fill-text)] hover:brightness-110 disabled:opacity-50"
                >
                  {savingDrawer ? 'Saving…' : 'Save Key'}
                </button>
              </div>
            </>
          ) : drawerTarget?.kind === 'local' ? (
            <>
              <span />
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => setDrawerTarget(null)}
                  className="px-3 py-1.5 rounded-[8px] text-[12.5px] font-medium border border-[var(--border-subtle)] bg-[var(--bg-l2)] text-[var(--text-primary)]"
                >
                  Cancel
                </button>
                <button
                  type="button"
                  disabled={savingDrawer}
                  onClick={() => void handleSaveLocalRuntime(drawerTarget.runtime)}
                  className="px-3.5 py-1.5 rounded-[8px] text-[12.5px] font-semibold bg-[var(--accent-fill)] text-[var(--accent-fill-text)] disabled:opacity-50"
                >
                  {savingDrawer ? 'Saving…' : 'Save & Rescan'}
                </button>
              </div>
            </>
          ) : drawerTarget?.kind === 'custom' ? (
            <>
              <span />
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => setDrawerTarget(null)}
                  className="px-3 py-1.5 rounded-[8px] text-[12.5px] font-medium border border-[var(--border-subtle)] bg-[var(--bg-l2)] text-[var(--text-primary)]"
                >
                  Cancel
                </button>
                <button
                  type="button"
                  disabled={savingDrawer}
                  onClick={() => void handleSaveCustomEndpoint()}
                  className="px-3.5 py-1.5 rounded-[8px] text-[12.5px] font-semibold bg-[var(--accent-fill)] text-[var(--accent-fill-text)] disabled:opacity-50"
                >
                  {savingDrawer ? 'Saving…' : 'Save Endpoint'}
                </button>
              </div>
            </>
          ) : drawerTarget?.kind === 'bulk_import' ? (
            <>
              <button
                type="button"
                onClick={async () => {
                  try {
                    await importEnvToVault();
                    await Promise.resolve(onModelsRefresh());
                    onSaveStatus('saved');
                  } catch (err) {
                    onSaveStatus('error', err instanceof Error ? err.message : 'Import failed.');
                  }
                }}
                className="text-[12px] text-[var(--accent-text)] hover:underline"
              >
                Import legacy .env
              </button>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  disabled={bulkBusy || !bulkText.trim()}
                  onClick={() => void handleBulkPreview()}
                  className="px-3 py-1.5 rounded-[8px] text-[12.5px] font-medium border border-[var(--border-subtle)] bg-[var(--bg-l2)] text-[var(--text-primary)] disabled:opacity-50"
                >
                  Preview
                </button>
                <button
                  type="button"
                  data-testid="bulk-key-import-submit"
                  disabled={bulkBusy || !bulkText.trim()}
                  onClick={() => void handleBulkCommit()}
                  className="px-3.5 py-1.5 rounded-[8px] text-[12.5px] font-semibold bg-[var(--accent-fill)] text-[var(--accent-fill-text)] disabled:opacity-50"
                >
                  {bulkBusy ? 'Importing…' : 'Import Keys'}
                </button>
              </div>
            </>
          ) : undefined
        }
      >
        {drawerTarget?.kind === 'cloud' && (
          <div className="space-y-4">
            <div className="space-y-1.5">
              <div className="flex items-center justify-between">
                <label
                  htmlFor="provider-api-key-input"
                  className="text-[12.5px] font-medium text-[var(--text-primary)]"
                >
                  {drawerTarget.provider.name} API Key
                </label>
                <a
                  href={drawerTarget.provider.keyUrl}
                  target="_blank"
                  rel="noopener noreferrer"
                  onClick={(e) => handleExternalLinkClick(e, drawerTarget.provider.keyUrl)}
                  className="inline-flex items-center gap-1 text-[12px] text-[var(--accent-text)] hover:underline"
                >
                  <span>Get API key</span>
                  <ExternalLink className="w-3 h-3" />
                </a>
              </div>
              <input
                id="provider-api-key-input"
                type="password"
                autoComplete="off"
                value={keyInput}
                onChange={(e) => {
                  setKeyInput(e.target.value);
                  setVerifyState('idle');
                  setVerifyMsg(null);
                }}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' && !isImeComposing(e) && keyInput.trim()) {
                    e.preventDefault();
                    void handleSaveCloudKey(drawerTarget.provider);
                  }
                }}
                placeholder={
                  secrets[drawerTarget.provider.secretKey]?.configured
                    ? `Configured (••••${secrets[drawerTarget.provider.secretKey]?.last4 || '****'}) — enter new key to replace`
                    : drawerTarget.provider.placeholder
                }
                className="w-full px-3 py-2 rounded-[8px] border border-[var(--border-subtle)] bg-[var(--bg-l2)] text-[13px] font-mono-ids text-[var(--text-primary)] placeholder:text-[var(--text-muted)]"
              />
            </div>

            {verifyState !== 'idle' && (
              <div
                data-testid="provider-verify-status"
                className={`flex items-center gap-2 px-3 py-2 rounded-[8px] border border-[var(--border-subtle)] bg-[var(--bg-l2)] text-[12.5px] ${
                  verifyState === 'ok'
                    ? 'text-[var(--success)]'
                    : verifyState === 'error'
                      ? 'text-[var(--danger)]'
                      : 'text-[var(--text-secondary)]'
                }`}
              >
                {verifyState === 'checking' && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
                {verifyState === 'ok' && <CheckCircle2 className="w-3.5 h-3.5" />}
                {verifyState === 'error' && <AlertTriangle className="w-3.5 h-3.5" />}
                <span>{verifyMsg}</span>
              </div>
            )}

            <AccordionRoot>
              <AccordionItem value="advanced-provider">
                <AccordionHeader>
                  <AccordionTrigger className="text-[12.5px] font-medium text-[var(--text-secondary)]">
                    Advanced
                  </AccordionTrigger>
                </AccordionHeader>
                <AccordionPanel className="pt-2.5 text-[12px] text-[var(--text-secondary)] space-y-1.5">
                  <p>
                    Keys are encrypted at rest with Windows DPAPI and synced directly to the local
                    Model Router — no restart or page reload required.
                  </p>
                </AccordionPanel>
              </AccordionItem>
            </AccordionRoot>
          </div>
        )}

        {drawerTarget?.kind === 'local' && (
          <div className="space-y-4">
            <div className="space-y-1.5">
              <label
                htmlFor="local-runtime-url-input"
                className="block text-[12.5px] font-medium text-[var(--text-primary)]"
              >
                Base URL
              </label>
              <input
                id="local-runtime-url-input"
                type="url"
                value={localUrlInput}
                onChange={(e) => setLocalUrlInput(e.target.value)}
                className="w-full px-3 py-2 rounded-[8px] border border-[var(--border-subtle)] bg-[var(--bg-l2)] text-[13px] font-mono text-[var(--text-primary)]"
              />
            </div>
          </div>
        )}

        {drawerTarget?.kind === 'custom' && (
          <div className="space-y-4">
            <div className="space-y-1.5">
              <label
                htmlFor="custom-provider-name-input"
                className="block text-[12.5px] font-medium text-[var(--text-primary)]"
              >
                Display Name
              </label>
              <input
                id="custom-provider-name-input"
                type="text"
                value={customNameInput}
                onChange={(e) => setCustomNameInput(e.target.value)}
                placeholder="e.g., Local vLLM"
                className="w-full px-3 py-2 rounded-[8px] border border-[var(--border-subtle)] bg-[var(--bg-l2)] text-[13px] text-[var(--text-primary)]"
              />
            </div>

            <div className="space-y-1.5">
              <label
                htmlFor="custom-base-url-input"
                className="block text-[12.5px] font-medium text-[var(--text-primary)]"
              >
                OpenAI-Compatible Base URL
              </label>
              <input
                id="custom-base-url-input"
                type="text"
                value={customUrlInput}
                onChange={(e) => {
                  const val = e.target.value;
                  setCustomUrlInput(val);
                  if (val.trim() && looksLikeApiKey(val)) {
                    setCustomUrlError(
                      'That looks like an API key — paste it into the matching provider key field above (or the Custom API Key field) instead.'
                    );
                  } else {
                    setCustomUrlError(null);
                  }
                }}
                placeholder="https://api.example.com/v1"
                className="w-full px-3 py-2 rounded-[8px] border border-[var(--border-subtle)] bg-[var(--bg-l2)] text-[13px] font-mono text-[var(--text-primary)]"
              />
              {customUrlError && (
                <p
                  role="alert"
                  data-testid="custom-base-url-error"
                  className="text-[12px] text-[var(--danger)]"
                >
                  {customUrlError}
                </p>
              )}
            </div>

            <div className="space-y-1.5">
              <label
                htmlFor="custom-api-key-input"
                className="block text-[12.5px] font-medium text-[var(--text-primary)]"
              >
                Custom API Key (Optional)
              </label>
              <input
                id="custom-api-key-input"
                type="password"
                autoComplete="off"
                value={keyInput}
                onChange={(e) => setKeyInput(e.target.value)}
                placeholder={
                  secrets.custom_api_key?.configured
                    ? `Configured (••••${secrets.custom_api_key?.last4 || '****'})`
                    : 'Optional bearer key'
                }
                className="w-full px-3 py-2 rounded-[8px] border border-[var(--border-subtle)] bg-[var(--bg-l2)] text-[13px] font-mono-ids text-[var(--text-primary)]"
              />
            </div>
          </div>
        )}

        {drawerTarget?.kind === 'bulk_import' && (
          <div className="space-y-4">
            <textarea
              rows={7}
              data-testid="bulk-key-import-textarea"
              value={bulkText}
              onChange={(e) => setBulkText(e.target.value)}
              placeholder={'GROQ_API_KEY=gsk_...\nNVIDIA_API_KEY=nvapi-...\nGOOGLE_API_KEY=AIza...'}
              aria-label="Paste API keys to import"
              className="w-full px-3 py-2 rounded-[8px] border border-[var(--border-subtle)] bg-[var(--bg-l2)] text-[12.5px] font-mono text-[var(--text-primary)] placeholder:text-[var(--text-muted)]"
            />
            {bulkPreview && (
              <div
                data-testid="bulk-key-preview"
                className="rounded-[8px] border border-[var(--border-subtle)] bg-[var(--bg-l2)] p-3 space-y-2 text-[12px]"
              >
                <div className="font-medium text-[var(--text-primary)]">
                  {bulkPreview.dry_run
                    ? `Detected ${bulkPreview.detected_count} key(s) ready to import:`
                    : `Imported ${bulkPreview.imported_count} key(s):`}
                </div>
                {bulkPreview.items.map((item, idx) => (
                  <div
                    key={`${item.provider}-${idx}`}
                    className="flex items-center justify-between text-[var(--text-secondary)]"
                  >
                    <span>{item.provider_label || item.provider}</span>
                    <span className="font-mono">{item.masked_key}</span>
                  </div>
                ))}
              </div>
            )}
          </div>
        )}
      </SettingsSlideOverDrawer>
    </div>
  );
};
