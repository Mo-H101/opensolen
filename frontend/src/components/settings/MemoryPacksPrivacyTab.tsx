import React, { useRef, useState } from 'react';
import {
  BookOpen,
  Download,
  FileArchive,
  FolderOpen,
  Lock,
  Pause,
  Play,
  QrCode,
  Shield,
  ShieldCheck,
  Smartphone,
  Trash2,
  Upload,
  Volume2,
  Wifi,
} from 'lucide-react';
import { isTauriDesktopRuntime, pickDesktopWorkspaceFolder } from '../../api/desktopIpc';
import {
  type PackDiskStatus,
  type PackItem,
  type RemoteAccessNetworkInfo,
  type SettingsPayload,
  cancelPack,
  clearAllPersonalMemories,
  enableTailscaleServe,
  exportBackupZip,
  installPack,
  logoutAllRemoteDevices,
  patchSettings,
  pausePack,
  restoreBackupZip,
  resumePack,
  synthesizeSpeech,
  uninstallPack,
} from '../../api/opensolen';
import { generateQrSvgData } from '../../utils/qrSvg';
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
} from './SettingsPrimitives';

export interface MemoryPacksPrivacyTabProps {
  settings: SettingsPayload;
  packs: PackItem[];
  packDisk: PackDiskStatus | null;
  remoteInfo: RemoteAccessNetworkInfo | null;
  ttsRate: number;
  onSetTTSRate: (rate: number) => void;
  onOpenMemoryDrawer: () => void;
  onRefreshPacks: () => Promise<void>;
  onRefreshRemoteInfo: () => Promise<void>;
  onSettingsUpdated: (next: SettingsPayload) => void;
  onWorkspaceDirChanged?: (nextDir: string, recent?: string[]) => void;
  onToast?: (msg: string, tone?: 'info' | 'success' | 'error') => void;
  onSaveStatus: (state: 'saving' | 'saved' | 'error', error?: string) => void;
  onRestartNeeded: (reasons: string[]) => void;
}

export const MemoryPacksPrivacyTab: React.FC<MemoryPacksPrivacyTabProps> = ({
  settings,
  packs,
  packDisk,
  remoteInfo,
  ttsRate,
  onSetTTSRate,
  onOpenMemoryDrawer,
  onRefreshPacks,
  onRefreshRemoteInfo,
  onSettingsUpdated,
  onWorkspaceDirChanged,
  onToast,
  onSaveStatus,
  onRestartNeeded,
}) => {
  const [modelCardPack, setModelCardPack] = useState<PackItem | null>(null);
  const [returnFocusEl, setReturnFocusEl] = useState<HTMLElement | null>(null);
  const [clearMemoryModalOpen, setClearMemoryModalOpen] = useState(false);
  const [clearingMemory, setClearingMemory] = useState(false);
  const [passphraseInput, setPassphraseInput] = useState('');
  const [workspaceInput, setWorkspaceInput] = useState(settings.general?.workspace_dir || '');
  const [testingVoice, setTestingVoice] = useState(false);
  const [backupBusy, setBackupBusy] = useState(false);
  const hasTailscale = Boolean(
    remoteInfo?.tailscale_url ||
      remoteInfo?.tailscale?.https_url ||
      remoteInfo?.tailscale?.ip_url
  );
  const [qrModeOverride, setQrModeOverride] = useState<'lan' | 'tailscale' | null>(null);
  const qrMode: 'lan' | 'tailscale' = qrModeOverride ?? (hasTailscale ? 'tailscale' : 'lan');
  const restoreInputRef = useRef<HTMLInputElement | null>(null);

  const patchAndSync = async (patch: Record<string, unknown>) => {
    onSaveStatus('saving');
    try {
      const res = await patchSettings(patch);
      onSettingsUpdated(res.settings);
      if (res.restart_required && res.restart_reasons?.length) {
        onRestartNeeded(res.restart_reasons);
      }
      onSaveStatus('saved');
      return res.settings;
    } catch (err) {
      onSaveStatus('error', err instanceof Error ? err.message : 'Save failed.');
      return null;
    }
  };

  const handlePackAction = async (
    packId: string,
    action: 'install' | 'pause' | 'resume' | 'cancel' | 'uninstall'
  ) => {
    try {
      if (action === 'install') await installPack(packId);
      else if (action === 'pause') await pausePack(packId);
      else if (action === 'resume') await resumePack(packId);
      else if (action === 'cancel') await cancelPack(packId);
      else if (action === 'uninstall') await uninstallPack(packId);
      await onRefreshPacks();
    } catch (err) {
      onSaveStatus('error', err instanceof Error ? err.message : 'Pack action failed.');
    }
  };

  const handleClearMemories = async () => {
    setClearingMemory(true);
    try {
      await clearAllPersonalMemories();
      setClearMemoryModalOpen(false);
      onToast?.('Cleared all learned memory');
      onSaveStatus('saved');
    } catch (err) {
      onSaveStatus('error', err instanceof Error ? err.message : 'Could not clear memories.');
    } finally {
      setClearingMemory(false);
    }
  };

  const handlePickWorkspace = async () => {
    const picked = await pickDesktopWorkspaceFolder();
    if (!picked) return;
    setWorkspaceInput(picked);
    const updated = await patchAndSync({ general: { workspace_dir: picked } });
    if (updated && onWorkspaceDirChanged) {
      onWorkspaceDirChanged(
        updated.general.workspace_dir,
        updated.general.recent_workspace_folders
      );
    }
  };

  const handleSaveWorkspacePath = async () => {
    if (!workspaceInput.trim()) return;
    const updated = await patchAndSync({ general: { workspace_dir: workspaceInput.trim() } });
    if (updated && onWorkspaceDirChanged) {
      onWorkspaceDirChanged(
        updated.general.workspace_dir,
        updated.general.recent_workspace_folders
      );
    }
  };

  const handleExportBackup = async () => {
    setBackupBusy(true);
    try {
      const blob = await exportBackupZip();
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `opensolen-backup-${new Date().toISOString().slice(0, 10)}.zip`;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      window.setTimeout(() => URL.revokeObjectURL(url), 30_000);
      onSaveStatus('saved');
    } catch (err) {
      onSaveStatus('error', err instanceof Error ? err.message : 'Backup export failed.');
    } finally {
      setBackupBusy(false);
    }
  };

  const handleRestoreBackup = async (file: File) => {
    setBackupBusy(true);
    try {
      await restoreBackupZip(file);
      onSaveStatus('saved');
    } catch (err) {
      onSaveStatus('error', err instanceof Error ? err.message : 'Backup restore failed.');
    } finally {
      setBackupBusy(false);
    }
  };

  const handleTestVoice = async () => {
    setTestingVoice(true);
    try {
      const audioRes = await synthesizeSpeech({
        text: 'OpenSolen offline voice is ready.',
        voice: settings.voice?.tts_default_en_voice || undefined,
      });
      const url = URL.createObjectURL(audioRes.blob);
      const audio = new Audio(url);
      audio.playbackRate = ttsRate;
      void audio.play().catch(() => {});
      window.setTimeout(() => URL.revokeObjectURL(url), 30_000);
    } catch (err) {
      onSaveStatus('error', err instanceof Error ? err.message : 'Voice test failed.');
    } finally {
      setTestingVoice(false);
    }
  };

  const lanUrl = remoteInfo?.lan_url || remoteInfo?.lan?.url || '';
  const tailscaleUrl =
    (remoteInfo?.tailscale?.serve_active ? remoteInfo?.tailscale?.https_url : '') ||
    remoteInfo?.tailscale?.ip_url ||
    remoteInfo?.tailscale_url ||
    remoteInfo?.tailscale?.https_url ||
    '';
  const activeQrUrl = qrMode === 'tailscale' ? tailscaleUrl : lanUrl;
  const qrData = activeQrUrl ? generateQrSvgData(activeQrUrl) : null;

  return (
    <div className="space-y-8" data-testid="settings-content-memory-privacy">
      {/* 1. Optional Feature Packs */}
      <SettingsSection
        title="Optional Feature Packs"
        description={
          packDisk
            ? `Verified SHA-256 offline packs · ${(packDisk.free_bytes / (1024 ** 3)).toFixed(1)} GB free on disk`
            : 'Downloadable offline voice, embedding RAG, and browser automation packs.'
        }
      >
        {packs.length === 0 ? (
          <div className="rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-l2)] px-4 py-4 text-[12.5px] text-[var(--text-secondary)]">
            No optional packs available.
          </div>
        ) : (
          packs.map((pack) => {
            const isDownloading = pack.status === 'downloading' || pack.status === 'verifying';
            const isPaused = pack.status === 'paused';
            const sizeMb = Math.round((pack.expected_bytes || 0) / (1024 * 1024));
            return (
              <SettingsSummaryRow
                key={pack.id}
                testId={`pack-row-${pack.id}`}
                icon={<Download className="w-4 h-4" />}
                title={pack.name}
                subtitle={pack.description || `${sizeMb} MB · ${pack.license}`}
                badge={
                  <span
                    className={`inline-flex items-center px-2 py-0.5 rounded-full text-[11px] font-medium ${
                      pack.installed
                        ? 'bg-[var(--accent-tint)] text-[var(--success)]'
                        : 'bg-[var(--bg-l1)] border border-[var(--border-subtle)] text-[var(--text-secondary)]'
                    }`}
                  >
                    {pack.installed
                      ? 'Installed'
                      : isDownloading
                        ? `${Math.round(pack.progress_pct || 0)}%`
                        : isPaused
                          ? 'Paused'
                          : 'Available'}
                  </span>
                }
                trailing={
                  <div className="flex items-center gap-1.5">
                    {pack.installed ? (
                      <button
                        type="button"
                        onClick={() => void handlePackAction(pack.id, 'uninstall')}
                        className="px-2.5 py-1 rounded-[8px] text-[12px] font-medium border border-[var(--border-subtle)] bg-[var(--bg-l1)] text-[var(--danger)] hover:bg-[var(--bg-l3)]"
                      >
                        Uninstall
                      </button>
                    ) : isDownloading ? (
                      <button
                        type="button"
                        onClick={() => void handlePackAction(pack.id, 'pause')}
                        aria-label={`Pause ${pack.name}`}
                        className="p-1.5 rounded-[8px] border border-[var(--border-subtle)] bg-[var(--bg-l1)] text-[var(--text-primary)]"
                      >
                        <Pause className="w-3.5 h-3.5" />
                      </button>
                    ) : isPaused ? (
                      <button
                        type="button"
                        onClick={() => void handlePackAction(pack.id, 'resume')}
                        aria-label={`Resume ${pack.name}`}
                        className="p-1.5 rounded-[8px] bg-[var(--accent-fill)] text-[var(--accent-fill-text)]"
                      >
                        <Play className="w-3.5 h-3.5" />
                      </button>
                    ) : (
                      <button
                        type="button"
                        onClick={() => void handlePackAction(pack.id, 'install')}
                        className="px-2.5 py-1 rounded-[8px] text-[12px] font-semibold bg-[var(--accent-fill)] text-[var(--accent-fill-text)] hover:brightness-110"
                      >
                        Install
                      </button>
                    )}
                  </div>
                }
                actionLabel="Model Card"
                onAction={(el) => {
                  setReturnFocusEl(el);
                  setModelCardPack(pack);
                }}
              />
            );
          })
        )}
      </SettingsSection>

      {/* 2. Memory, RAG & Offline Voice */}
      <SettingsSection
        title="Memory & Personal Intelligence"
        description="Control what OpenSolen remembers locally across conversations."
        action={
          <button
            type="button"
            onClick={onOpenMemoryDrawer}
            className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-[8px] text-[12px] font-medium border border-[var(--border-subtle)] bg-[var(--bg-l2)] text-[var(--text-primary)] hover:bg-[var(--bg-l3)]"
          >
            <BookOpen className="w-3.5 h-3.5" />
            <span>Open Memory Drawer</span>
          </button>
        }
      >
        <div
          data-testid="privacy-memory-controls-card"
          className="rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-l2)] p-4 space-y-4"
        >
          <div className="flex items-center justify-between gap-4">
            <div>
              <div className="text-[13px] font-medium text-[var(--text-primary)]">
                Cross-Chat Memory
              </div>
              <p className="text-[12px] text-[var(--text-secondary)]">
                Recall relevant facts and preferences from past local chats.
              </p>
            </div>
            <Switch
              checked={settings.privacy?.cross_chat_memory_enabled !== false}
              onCheckedChange={(checked) =>
                void patchAndSync({ privacy: { cross_chat_memory_enabled: checked } })
              }
              aria-label="Cross-Chat Memory"
            />
          </div>

          <div className="pt-3 border-t border-[var(--border-subtle)] flex items-center justify-between gap-4">
            <div>
              <div className="text-[13px] font-medium text-[var(--text-primary)]">
                Personal Intelligence
              </div>
              <p className="text-[12px] text-[var(--text-secondary)]">
                Automatically synthesize durable preferences and project context locally.
              </p>
            </div>
            <Switch
              checked={settings.privacy?.personal_intelligence_enabled !== false}
              onCheckedChange={(checked) =>
                void patchAndSync({ privacy: { personal_intelligence_enabled: checked } })
              }
              aria-label="Personal Intelligence"
            />
          </div>

          <div className="pt-3 border-t border-[var(--border-subtle)] flex items-center justify-between gap-4">
            <div>
              <div className="text-[13px] font-medium text-[var(--text-primary)]">
                Workspace-Strict Memory Isolation
              </div>
              <p className="text-[12px] text-[var(--text-secondary)]">
                Keep memories strictly scoped to the active workspace folder.
              </p>
            </div>
            <Switch
              checked={Boolean(settings.privacy?.memory_workspace_strict)}
              onCheckedChange={(checked) =>
                void patchAndSync({ privacy: { memory_workspace_strict: checked } })
              }
              aria-label="Workspace-Strict Memory"
            />
          </div>

          <div className="pt-3 border-t border-[var(--border-subtle)] flex items-center justify-between gap-4">
            <div>
              <div className="text-[13px] font-medium text-[var(--text-primary)]">
                Clear Learned Memory
              </div>
              <p className="text-[12px] text-[var(--text-secondary)]">
                Erase all synthesized personal memory facts (chat transcripts stay intact).
              </p>
            </div>
            <button
              type="button"
              data-testid="clear-learned-memory-btn"
              onClick={() => setClearMemoryModalOpen(true)}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-[8px] text-[12px] font-medium border border-[var(--border-subtle)] bg-[var(--bg-l1)] text-[var(--danger)] hover:bg-[var(--bg-l3)] shrink-0"
            >
              <Trash2 className="w-3.5 h-3.5" />
              <span>Clear Learned Memory</span>
            </button>
          </div>
        </div>
      </SettingsSection>

      {/* 3. Offline Voice & Speech */}
      <SettingsSection
        title="Offline Voice & Speech"
        description="Local neural text-to-speech (Kokoro / Piper) with zero cloud audio uploads."
      >
        <div className="rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-l2)] p-4 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-2">
              <Volume2 className="w-4 h-4 text-[var(--accent-text)]" />
              <span className="text-[13px] font-medium text-[var(--text-primary)]">
                Playback Speed ({ttsRate.toFixed(2)}×)
              </span>
            </div>
            <button
              type="button"
              disabled={testingVoice}
              onClick={() => void handleTestVoice()}
              className="px-3 py-1.5 rounded-[8px] text-[12px] font-medium border border-[var(--border-subtle)] bg-[var(--bg-l1)] text-[var(--text-primary)] hover:bg-[var(--bg-l3)] disabled:opacity-50"
            >
              {testingVoice ? 'Playing…' : 'Test Voice'}
            </button>
          </div>
          <Slider
            min={0.6}
            max={1.8}
            step={0.05}
            value={ttsRate}
            onValueChange={(val) => onSetTTSRate(Array.isArray(val) ? Number(val[0]) : Number(val))}
            aria-label="Voice playback speed"
          />
          <div className="pt-2 border-t border-[var(--border-subtle)] flex items-center justify-between gap-4">
            <span className="text-[13px] text-[var(--text-primary)]">Auto-read replies aloud</span>
            <Switch
              checked={Boolean(settings.voice?.tts_auto_read)}
              onCheckedChange={(checked) =>
                void patchAndSync({ voice: { tts_auto_read: checked } })
              }
              aria-label="Auto-read replies aloud"
            />
          </div>
        </div>
      </SettingsSection>

      {/* 4. Workspace & One-Click Backup */}
      <SettingsSection
        title="Workspace Folder & Backups"
        description="Sandboxed local folder for AI file tools plus portable encrypted-free backup archives."
      >
        <div className="rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-l2)] p-4 space-y-4">
          <div className="flex items-center gap-2">
            <input
              type="text"
              value={workspaceInput}
              onChange={(e) => setWorkspaceInput(e.target.value)}
              aria-label="Workspace folder path"
              className="flex-1 px-3 py-1.5 rounded-[8px] border border-[var(--border-subtle)] bg-[var(--bg-l1)] text-[12.5px] font-mono text-[var(--text-primary)]"
            />
            {isTauriDesktopRuntime() && (
              <button
                type="button"
                onClick={() => void handlePickWorkspace()}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-[8px] text-[12.5px] font-medium border border-[var(--border-subtle)] bg-[var(--bg-l1)] text-[var(--text-primary)] hover:bg-[var(--bg-l3)]"
              >
                <FolderOpen className="w-3.5 h-3.5" />
                <span>Browse</span>
              </button>
            )}
            <button
              type="button"
              onClick={() => void handleSaveWorkspacePath()}
              className="px-3 py-1.5 rounded-[8px] text-[12.5px] font-semibold bg-[var(--accent-fill)] text-[var(--accent-fill-text)]"
            >
              Save
            </button>
          </div>

          <div className="pt-3 border-t border-[var(--border-subtle)] flex flex-wrap items-center gap-2.5">
            <button
              type="button"
              disabled={backupBusy}
              onClick={() => void handleExportBackup()}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-[8px] text-[12.5px] font-medium border border-[var(--border-subtle)] bg-[var(--bg-l1)] text-[var(--text-primary)] hover:bg-[var(--bg-l3)] disabled:opacity-50"
            >
              <FileArchive className="w-3.5 h-3.5" />
              <span>Export Backup (.zip)</span>
            </button>
            <input
              ref={restoreInputRef}
              type="file"
              accept=".zip"
              className="hidden"
              onChange={(e) => {
                const file = e.target.files?.[0];
                if (file) void handleRestoreBackup(file);
                e.target.value = '';
              }}
            />
            <button
              type="button"
              disabled={backupBusy}
              onClick={() => restoreInputRef.current?.click()}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-[8px] text-[12.5px] font-medium border border-[var(--border-subtle)] bg-[var(--bg-l1)] text-[var(--text-primary)] hover:bg-[var(--bg-l3)] disabled:opacity-50"
            >
              <Upload className="w-3.5 h-3.5" />
              <span>Restore Backup (.zip)</span>
            </button>
          </div>
        </div>
      </SettingsSection>

      {/* 5. Privacy & Remote Access */}
      <SettingsSection
        title="Privacy & Remote Access"
        description="Local-first by default. Enable remote access to reach OpenSolen securely from your phone."
      >
        <div
          data-testid="phone-remote-access-card"
          className="rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-l2)] p-4 space-y-4"
        >
          <div className="flex items-center justify-between gap-3">
            <div className="flex items-center gap-2 text-[13px] font-medium text-[var(--text-primary)]">
              <ShieldCheck className="w-4 h-4 text-[var(--success)]" />
              <span>Telemetry Disabled</span>
            </div>
            <span className="px-2 py-0.5 rounded-full text-[11px] font-medium bg-[var(--accent-tint)] text-[var(--success)]">
              Always Off
            </span>
          </div>

          <div className="pt-3 border-t border-[var(--border-subtle)] flex items-center justify-between gap-4">
            <div>
              <div className="text-[13px] font-medium text-[var(--text-primary)]">
                Allow Phone &amp; Remote Access
              </div>
              <p className="text-[12px] text-[var(--text-secondary)]">
                Binds OpenSolen to your LAN / Tailscale interface protected by your passphrase.
              </p>
            </div>
            <Switch
              checked={Boolean(settings.privacy?.remote_access_enabled)}
              onCheckedChange={(checked) =>
                void patchAndSync({ privacy: { remote_access_enabled: checked } }).then(() =>
                  onRefreshRemoteInfo()
                )
              }
              aria-label="Allow Phone and Remote Access"
            />
          </div>

          <div className="space-y-2">
            <div className="flex items-center justify-between gap-2">
              <span className="text-[12.5px] font-medium text-[var(--text-primary)]">
                Remote Access Passphrase
              </span>
              {settings.secrets?.remote_passphrase?.configured && (
                <span
                  data-testid="passphrase-active-badge"
                  className="px-2 py-0.5 rounded-full text-[11px] font-medium bg-[var(--accent-tint)] text-[var(--success)]"
                >
                  Passphrase Active
                </span>
              )}
            </div>
            <div className="flex items-center gap-2">
              <input
                type="password"
                autoComplete="new-password"
                value={passphraseInput}
                onChange={(e) => setPassphraseInput(e.target.value)}
                placeholder={
                  settings.secrets?.remote_passphrase?.configured
                    ? 'Passphrase configured — enter new passphrase to rotate'
                    : 'Set remote access passphrase'
                }
                aria-label="Remote Access Passphrase"
                className="flex-1 px-3 py-1.5 rounded-[8px] border border-[var(--border-subtle)] bg-[var(--bg-l1)] text-[13px] text-[var(--text-primary)]"
              />
              <button
                type="button"
                data-testid="save-passphrase-inline-btn"
                disabled={!passphraseInput.trim()}
                onClick={async () => {
                  const ok = await patchAndSync({
                    secrets: { remote_passphrase: passphraseInput.trim() },
                  });
                  if (ok) setPassphraseInput('');
                }}
                className="px-3 py-1.5 rounded-[8px] text-[12.5px] font-semibold bg-[var(--accent-fill)] text-[var(--accent-fill-text)] disabled:opacity-50"
              >
                Save Passphrase
              </button>
            </div>
          </div>

          {/* Same Wi-Fi vs. Tailscale QR cleanly separated */}
          {(settings.privacy?.remote_access_enabled || remoteInfo?.remote_access_enabled) && (
            <div className="pt-3 border-t border-[var(--border-subtle)] space-y-3">
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  data-testid="phone-url-tab-wifi"
                  onClick={() => setQrModeOverride('lan')}
                  className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-[8px] text-[12px] font-medium border transition-colors ${
                    qrMode === 'lan'
                      ? 'border-[var(--accent-fill)] bg-[var(--accent-tint)] text-[var(--accent-text)]'
                      : 'border-[var(--border-subtle)] bg-[var(--bg-l1)] text-[var(--text-secondary)]'
                  }`}
                >
                  <Wifi className="w-3.5 h-3.5" />
                  <span>Same Wi-Fi (LAN)</span>
                </button>
                <button
                  type="button"
                  data-testid="phone-url-tab-tailscale"
                  onClick={() => setQrModeOverride('tailscale')}
                  className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-[8px] text-[12px] font-medium border transition-colors ${
                    qrMode === 'tailscale'
                      ? 'border-[var(--accent-fill)] bg-[var(--accent-tint)] text-[var(--accent-text)]'
                      : 'border-[var(--border-subtle)] bg-[var(--bg-l1)] text-[var(--text-secondary)]'
                  }`}
                >
                  <Smartphone className="w-3.5 h-3.5" />
                  <span>Tailscale (Anywhere)</span>
                </button>
              </div>

              {activeQrUrl && qrData ? (
                <div className="flex items-center gap-4 p-3 rounded-[8px] border border-[var(--border-subtle)] bg-[var(--bg-l1)]">
                  <svg
                    data-testid="remote-access-qr-svg"
                    viewBox={`0 0 ${qrData.size} ${qrData.size}`}
                    className="w-24 h-24 rounded-[6px] bg-white p-1.5 shrink-0"
                    aria-label={`QR code for ${activeQrUrl}`}
                  >
                    <path d={qrData.pathD} fill="#111111" />
                  </svg>
                  <div className="min-w-0 space-y-1">
                    <div className="flex items-center gap-1.5 text-[12.5px] font-medium text-[var(--text-primary)]">
                      <QrCode className="w-3.5 h-3.5 text-[var(--accent-text)]" />
                      <span>{qrMode === 'tailscale' ? 'Tailscale URL' : 'Local Wi-Fi URL'}</span>
                    </div>
                    <p
                      data-testid="remote-access-active-url"
                      className="text-[12px] font-mono text-[var(--text-secondary)] break-all"
                    >
                      {activeQrUrl}
                    </p>
                  </div>
                </div>
              ) : (
                <div
                  data-testid="remote-access-empty-hint"
                  className="flex items-center justify-between gap-3 p-3 rounded-[8px] border border-[var(--border-subtle)] bg-[var(--bg-l1)] text-[12px] text-[var(--text-secondary)]"
                >
                  <span>
                    {qrMode === 'tailscale'
                      ? remoteInfo?.tailscale?.installed
                        ? 'Tailscale Serve is not active yet.'
                        : 'Tailscale not detected on this PC.'
                      : 'Restart OpenSolen to bind to your local Wi-Fi address.'}
                  </span>
                  {qrMode === 'tailscale' && remoteInfo?.tailscale?.installed && (
                    <button
                      type="button"
                      onClick={async () => {
                        try {
                          await enableTailscaleServe();
                          await onRefreshRemoteInfo();
                          onSaveStatus('saved');
                        } catch (err) {
                          onSaveStatus(
                            'error',
                            err instanceof Error ? err.message : 'Tailscale Serve failed.'
                          );
                        }
                      }}
                      className="px-2.5 py-1 rounded-[6px] bg-[var(--accent-fill)] text-[var(--accent-fill-text)] font-semibold shrink-0"
                    >
                      Enable Tailscale Serve
                    </button>
                  )}
                </div>
              )}
            </div>
          )}

          <div className="pt-2 flex items-center justify-end">
            <button
              type="button"
              onClick={async () => {
                try {
                  await logoutAllRemoteDevices();
                  onSaveStatus('saved');
                } catch (err) {
                  onSaveStatus('error', err instanceof Error ? err.message : 'Logout failed.');
                }
              }}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-[8px] text-[12px] font-medium border border-[var(--border-subtle)] bg-[var(--bg-l1)] text-[var(--text-secondary)] hover:text-[var(--danger)]"
            >
              <Lock className="w-3.5 h-3.5" />
              <span>Sign Out All Remote Devices</span>
            </button>
          </div>
        </div>

        {/* Collapsed Advanced Bind & Port Accordion */}
        <AccordionRoot>
          <AccordionItem value="advanced-bind">
            <AccordionHeader>
              <AccordionTrigger className="text-[12.5px] font-medium text-[var(--text-secondary)]">
                <span className="inline-flex items-center gap-1.5">
                  <Shield className="w-3.5 h-3.5" />
                  <span>Advanced Bind Host, Port &amp; Catalog Sync</span>
                </span>
              </AccordionTrigger>
            </AccordionHeader>
            <AccordionPanel className="pt-3 space-y-3">
              <div className="rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-l2)] p-4 space-y-3 text-[12.5px]">
                <div className="flex items-center justify-between">
                  <span className="text-[var(--text-secondary)]">Bind Host</span>
                  <span className="font-mono text-[var(--text-primary)]">
                    {settings.privacy?.opensolen_host || '127.0.0.1'}
                  </span>
                </div>
                <div className="flex items-center justify-between">
                  <span className="text-[var(--text-secondary)]">Port</span>
                  <span className="font-mono text-[var(--text-primary)]">
                    {settings.privacy?.opensolen_port || 8080}
                  </span>
                </div>
                <div className="pt-2 border-t border-[var(--border-subtle)] flex items-center justify-between gap-4">
                  <div>
                    <div className="font-medium text-[var(--text-primary)]">
                      Disable External Model Catalog Sync
                    </div>
                    <p className="text-[11.5px] text-[var(--text-secondary)]">
                      Keep enabled (default) for strict offline/air-gapped operation.
                    </p>
                  </div>
                  <Switch
                    checked={settings.privacy?.catalog_sync_disabled !== false}
                    onCheckedChange={(checked) =>
                      void patchAndSync({ privacy: { catalog_sync_disabled: checked } })
                    }
                    aria-label="Disable External Model Catalog Sync"
                  />
                </div>
              </div>
            </AccordionPanel>
          </AccordionItem>
        </AccordionRoot>
      </SettingsSection>

      {/* Pack Model Card Drawer */}
      <SettingsSlideOverDrawer
        open={Boolean(modelCardPack)}
        title={modelCardPack ? `${modelCardPack.name} — Model Card` : 'Model Card'}
        subtitle={modelCardPack?.license ? `License: ${modelCardPack.license}` : undefined}
        onClose={() => setModelCardPack(null)}
        returnFocusTo={returnFocusEl}
        testId="pack-model-card-drawer"
      >
        {modelCardPack && (
          <div className="space-y-3 text-[13px] text-[var(--text-primary)]">
            <p className="text-[var(--text-secondary)]">{modelCardPack.description}</p>
            {modelCardPack.provenance_notice && (
              <div className="rounded-[8px] border border-[var(--border-subtle)] bg-[var(--bg-l2)] p-3 text-[12px] text-[var(--text-secondary)]">
                {modelCardPack.provenance_notice}
              </div>
            )}
            {modelCardPack.license_notice && (
              <div className="rounded-[8px] border border-[var(--border-subtle)] bg-[var(--bg-l2)] p-3 text-[12px] text-[var(--text-secondary)]">
                {modelCardPack.license_notice}
              </div>
            )}
          </div>
        )}
      </SettingsSlideOverDrawer>

      {/* Clear Learned Memory Confirmation Modal */}
      <AlertDialogRoot open={clearMemoryModalOpen} onOpenChange={setClearMemoryModalOpen}>
        <AlertDialogPortal>
          <AlertDialogBackdrop />
          <AlertDialogPopup>
            <AlertDialogTitle>Clear all learned personal memories?</AlertDialogTitle>
            <AlertDialogDescription>
              This permanently removes synthesized preferences and memory facts. Your existing chat
              history will not be deleted.
            </AlertDialogDescription>
            <div className="mt-5 flex items-center justify-end gap-2">
              <AlertDialogClose className="px-3 py-1.5 rounded-[8px] text-[12.5px] font-medium border border-[var(--border-subtle)] bg-[var(--bg-l2)] text-[var(--text-primary)]">
                Cancel
              </AlertDialogClose>
              <button
                type="button"
                data-testid="confirm-clear-learned-memory-btn"
                disabled={clearingMemory}
                onClick={() => void handleClearMemories()}
                className="px-3.5 py-1.5 rounded-[8px] text-[12.5px] font-semibold bg-[var(--danger)] text-white disabled:opacity-50"
              >
                {clearingMemory ? 'Clearing…' : 'Clear Memory'}
              </button>
            </div>
          </AlertDialogPopup>
        </AlertDialogPortal>
      </AlertDialogRoot>
    </div>
  );
};
