import React, { useState } from 'react';
import {
  AlertTriangle,
  BookOpen,
  Bug,
  Check,
  Copy,
  Download,
  ExternalLink,
  FileCode2,
  FolderOpen,
  Github,
  Loader2,
  MessageSquare,
  RefreshCw,
  ShieldCheck,
  Sparkles,
} from 'lucide-react';
import {
  isTauriDesktopRuntime,
  openDesktopLogsFolder,
  restartDesktopServices,
} from '../../api/desktopIpc';
import {
  type AboutInfoResponse,
  type SettingsPayload,
  getDiagnosticsBundle,
} from '../../api/opensolen';
import { BRAND } from '../../config/brand';
import type { AppUpdaterState } from '../../hooks/useAppUpdater';
import {
  OPENSOLEN_DISCUSSIONS_URL,
  OPENSOLEN_REPO_URL,
  buildGitHubBugReportUrl,
  buildSafeEnvironmentSummary,
} from '../../utils/bugReport';
import { handleExternalLinkClick, openExternalUrl } from '../../utils/externalLinks';
import { OpenSolenLogo } from '../OpenSolenLogo';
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
} from './SettingsPrimitives';

interface LicenseEntry {
  name: string;
  version?: string;
  license?: string;
  ecosystem?: string;
  homepage?: string;
}

export interface AboutUpdatesTabProps {
  about: AboutInfoResponse | null;
  settings: SettingsPayload | null;
  updater: AppUpdaterState;
  hasActiveWork: boolean;
  developerMode: boolean;
  onSetDeveloperMode: (val: boolean) => void;
  activeProviderSlugs: string[];
  installedPackIds: string[];
  onSaveStatus: (state: 'saving' | 'saved' | 'error', error?: string) => void;
}

export const AboutUpdatesTab: React.FC<AboutUpdatesTabProps> = ({
  about,
  updater,
  hasActiveWork,
  developerMode,
  onSetDeveloperMode,
  activeProviderSlugs,
  installedPackIds,
  onSaveStatus,
}) => {
  const [releaseNotesOpen, setReleaseNotesOpen] = useState(false);
  const [releaseNotesReturnEl, setReleaseNotesReturnEl] = useState<HTMLElement | null>(null);

  const [licensesOpen, setLicensesOpen] = useState(false);
  const [licensesReturnEl, setLicensesReturnEl] = useState<HTMLElement | null>(null);
  const [licensesList, setLicensesList] = useState<LicenseEntry[] | null>(null);
  const [licensesFilter, setLicensesFilter] = useState('');
  const [loadingLicenses, setLoadingLicenses] = useState(false);

  const [copiedSummary, setCopiedSummary] = useState(false);
  const [bugReportHint, setBugReportHint] = useState<string | null>(null);
  const [exportingDiag, setExportingDiag] = useState(false);
  const [restarting, setRestarting] = useState(false);

  const liveVersion = (updater.currentVersion || about?.version || BRAND.version).replace(/^v/i, '');
  const buildFlavor = updater.buildFlavor || (isTauriDesktopRuntime() ? 'Windows x64 NSIS' : 'Web / Local Server');
  const repoUrl = about?.repo_url || OPENSOLEN_REPO_URL;
  const discussionsUrl = about?.discussions_url || OPENSOLEN_DISCUSSIONS_URL;
  const creator = about?.creator || 'Mo-H101';
  const releaseNotesMarkdown =
    updater.releaseNotes ||
    about?.release_notes ||
    'OpenSolen local AI assistant. See GitHub Releases for the full changelog.';

  const envInput = {
    version: liveVersion,
    buildFlavor,
    activeProviders: activeProviderSlugs,
    installedPacks: installedPackIds,
  };

  const handleCopySafeSummary = async () => {
    const summary = buildSafeEnvironmentSummary(envInput);
    try {
      if (navigator?.clipboard?.writeText) {
        await navigator.clipboard.writeText(summary);
      }
      setCopiedSummary(true);
      window.setTimeout(() => setCopiedSummary(false), 1800);
    } catch {
      onSaveStatus('error', 'Clipboard access unavailable.');
    }
  };

  const handleReportBug = async (e: React.MouseEvent<HTMLAnchorElement>) => {
    e.preventDefault();
    const { url, truncated, clipboardBody } = buildGitHubBugReportUrl(envInput);
    if (truncated) {
      try {
        if (navigator?.clipboard?.writeText) {
          await navigator.clipboard.writeText(clipboardBody);
        }
      } catch {
        // ignore clipboard failure
      }
      setBugReportHint('Copied environment info — paste into the issue');
    } else {
      setBugReportHint(null);
    }
    await openExternalUrl(url);
  };

  const handleExportDiagnostics = async () => {
    setExportingDiag(true);
    try {
      const bundle = await getDiagnosticsBundle();
      const blob = new Blob([JSON.stringify(bundle, null, 2)], {
        type: 'application/json;charset=utf-8',
      });
      const blobUrl = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = blobUrl;
      a.download = `opensolen-diagnostics-v${liveVersion}.json`;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      window.setTimeout(() => URL.revokeObjectURL(blobUrl), 30_000);
      onSaveStatus('saved');
    } catch (err) {
      onSaveStatus('error', err instanceof Error ? err.message : 'Diagnostics export failed.');
    } finally {
      setExportingDiag(false);
    }
  };

  const handleOpenLicenses = async (triggerEl: HTMLElement | null) => {
    setLicensesReturnEl(triggerEl);
    setLicensesOpen(true);
    if (licensesList !== null) return;
    setLoadingLicenses(true);
    try {
      const mod = await import('../../generated/licenses.json');
      const raw = (mod.default ?? mod) as unknown;
      if (Array.isArray(raw)) {
        setLicensesList(raw as LicenseEntry[]);
      } else {
        setLicensesList([]);
      }
    } catch {
      setLicensesList([]);
    } finally {
      setLoadingLicenses(false);
    }
  };

  const handleRestartServices = async () => {
    setRestarting(true);
    try {
      const res = await restartDesktopServices();
      onSaveStatus(res.restarted ? 'saved' : 'error', res.message);
    } catch (err) {
      onSaveStatus('error', err instanceof Error ? err.message : 'Restart failed.');
    } finally {
      setRestarting(false);
    }
  };

  const filteredLicenses = (licensesList || []).filter((item) => {
    const q = licensesFilter.trim().toLowerCase();
    if (!q) return true;
    return (
      (item.name || '').toLowerCase().includes(q) ||
      (item.license || '').toLowerCase().includes(q) ||
      (item.ecosystem || '').toLowerCase().includes(q)
    );
  });

  const bugReportPreview = buildGitHubBugReportUrl(envInput);

  return (
    <div className="space-y-8" data-testid="settings-content-about">
      {/* 1. App Identity & Live Update Card */}
      <SettingsSection title="OpenSolen Identity & Updates">
        <div className="rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-l2)] p-5 space-y-4">
          <div className="flex flex-wrap items-start justify-between gap-4">
            <div className="flex items-center gap-3.5">
              <OpenSolenLogo size={40} />
              <div>
                <div className="flex items-center gap-2 flex-wrap">
                  <h4 className="text-[16px] font-semibold text-[var(--text-primary)]">
                    OpenSolen
                  </h4>
                  <span
                    data-testid="about-live-version"
                    className="px-2 py-0.5 rounded-full text-[11.5px] font-mono bg-[var(--bg-l1)] border border-[var(--border-subtle)] text-[var(--text-primary)]"
                  >
                    v{liveVersion}
                  </span>
                  <span className="px-2 py-0.5 rounded-full text-[11px] font-medium bg-[var(--accent-tint)] text-[var(--accent-text)]">
                    Apache-2.0
                  </span>
                </div>
                <p className="text-[12.5px] text-[var(--text-secondary)] mt-0.5">
                  OpenSolen v{liveVersion} · {buildFlavor}
                </p>
              </div>
            </div>

            <div className="flex items-center gap-2">
              {updater.phase === 'available' && updater.availableVersion ? (
                <button
                  type="button"
                  onClick={() => void updater.downloadUpdate()}
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-[8px] text-[12.5px] font-semibold bg-[var(--accent-fill)] text-[var(--accent-fill-text)] hover:brightness-110 transition-all duration-150"
                >
                  <Download className="w-3.5 h-3.5" />
                  <span>Download v{updater.availableVersion}</span>
                </button>
              ) : updater.phase === 'ready' && updater.availableVersion ? (
                <button
                  type="button"
                  onClick={() => void updater.requestInstall(hasActiveWork)}
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-[8px] text-[12.5px] font-semibold bg-[var(--accent-fill)] text-[var(--accent-fill-text)] hover:brightness-110 transition-all duration-150"
                >
                  <RefreshCw className="w-3.5 h-3.5" />
                  <span>Restart &amp; Update (v{updater.availableVersion})</span>
                </button>
              ) : (
                <button
                  type="button"
                  disabled={updater.phase === 'checking' || updater.phase === 'downloading'}
                  onClick={() => void updater.checkForUpdate(true)}
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-[8px] text-[12.5px] font-medium border border-[var(--border-subtle)] bg-[var(--bg-l1)] text-[var(--text-primary)] hover:bg-[var(--bg-l3)] transition-colors duration-150 disabled:opacity-60"
                >
                  {updater.phase === 'checking' ? (
                    <Loader2 className="w-3.5 h-3.5 animate-spin" />
                  ) : (
                    <RefreshCw className="w-3.5 h-3.5" />
                  )}
                  <span>{updater.phase === 'checking' ? 'Checking…' : 'Check for Updates'}</span>
                </button>
              )}
            </div>
          </div>

          {updater.phase === 'downloading' && (
            <div className="space-y-1.5">
              <div className="flex items-center justify-between text-[12px] text-[var(--text-secondary)]">
                <span>Downloading v{updater.availableVersion}…</span>
                <span className="font-mono">{updater.downloadPercent}%</span>
              </div>
              <div className="h-1.5 w-full rounded-full bg-[var(--bg-l3)] overflow-hidden">
                <div
                  className="h-full rounded-full bg-[var(--accent-fill)] transition-[width] duration-150"
                  style={{ width: `${updater.downloadPercent}%` }}
                />
              </div>
            </div>
          )}

          {updater.pendingActiveWorkConfirm && (
            <div className="rounded-[8px] border border-[var(--border-subtle)] bg-[var(--bg-l1)] p-3 flex flex-wrap items-center justify-between gap-3 text-[12.5px]">
              <span className="text-[var(--text-primary)]">
                A response is still running. Wait to finish, or restart now?
              </span>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={updater.cancelInstallConfirm}
                  className="px-2.5 py-1 rounded-[8px] border border-[var(--border-subtle)] bg-[var(--bg-l2)] text-[var(--text-primary)]"
                >
                  Wait
                </button>
                <button
                  type="button"
                  onClick={() => void updater.confirmInstallNow()}
                  className="px-2.5 py-1 rounded-[8px] bg-[var(--accent-fill)] text-[var(--accent-fill-text)] font-semibold"
                >
                  Restart now
                </button>
              </div>
            </div>
          )}

          {updater.statusMessage && (
            <p className="text-[12.5px] text-[var(--text-secondary)]">{updater.statusMessage}</p>
          )}

          {/* Privacy-honest Auto-Update Toggles */}
          <div className="pt-3 border-t border-[var(--border-subtle)] space-y-3">
            <div className="flex items-start justify-between gap-4">
              <div>
                <div className="text-[13px] font-medium text-[var(--text-primary)]">
                  Check for updates automatically
                </div>
                <p className="text-[12px] text-[var(--text-secondary)] mt-0.5">
                  Checks GitHub for signed release updates at most once every 24 hours, delayed 30s
                  after launch. Sends zero user IDs or telemetry. Turn off for 100% air-gapped
                  operation.
                </p>
              </div>
              <Switch
                checked={updater.autoCheck}
                onCheckedChange={(checked) => {
                  onSaveStatus('saving');
                  void updater
                    .setUpdatePreferences({ autoCheck: checked })
                    .then(() => onSaveStatus('saved'))
                    .catch(() => onSaveStatus('error'));
                }}
                aria-label="Check for updates automatically"
              />
            </div>

            <div className="flex items-start justify-between gap-4">
              <div>
                <div className="text-[13px] font-medium text-[var(--text-primary)]">
                  Download updates in background
                </div>
                <p className="text-[12px] text-[var(--text-secondary)] mt-0.5">
                  Automatically download verified updates in the background and prompt to restart.
                </p>
              </div>
              <Switch
                checked={updater.autoDownload}
                disabled={!updater.canSelfUpdate}
                onCheckedChange={(checked) => {
                  onSaveStatus('saving');
                  void updater
                    .setUpdatePreferences({ autoDownload: checked })
                    .then(() => onSaveStatus('saved'))
                    .catch(() => onSaveStatus('error'));
                }}
                aria-label="Download updates in background"
              />
            </div>
          </div>

          {/* Creator & Maintainer Attribution */}
          <div className="pt-3 border-t border-[var(--border-subtle)] flex flex-wrap items-center justify-between gap-3 text-[12.5px]">
            <div className="flex items-center gap-2 text-[var(--text-secondary)]">
              <ShieldCheck className="w-4 h-4 text-[var(--success)] shrink-0" />
              <span>
                Created &amp; maintained by <strong className="text-[var(--text-primary)]">{creator}</strong> · Zero Telemetry
              </span>
            </div>
            <a
              href={repoUrl}
              target="_blank"
              rel="noopener noreferrer"
              onClick={(e) => handleExternalLinkClick(e, repoUrl)}
              className="inline-flex items-center gap-1.5 text-[var(--accent-text)] hover:underline font-medium"
            >
              <Github className="w-3.5 h-3.5" />
              <span>GitHub Repository</span>
              <ExternalLink className="w-3 h-3" />
            </a>
          </div>
        </div>
      </SettingsSection>

      {/* 2. Support, Feedback & Release Notes */}
      <SettingsSection
        title="Support, Feedback & Release Notes"
        description="External links open in your system browser. Bug reports automatically strip API keys and local usernames."
      >
        <div className="min-h-[56px] flex items-center justify-between gap-3 px-4 py-3 rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-l2)] hover:bg-[var(--bg-l3)] transition-colors duration-150">
          <div className="flex items-center gap-3 min-w-0">
            <div className="w-8 h-8 rounded-[8px] bg-[var(--bg-l1)] border border-[var(--border-subtle)] flex items-center justify-center shrink-0 text-[var(--accent-text)]">
              <Bug className="w-4 h-4" />
            </div>
            <div className="min-w-0">
              <div className="text-[13.5px] font-medium text-[var(--text-primary)]">
                Report a Bug
              </div>
              <p className="text-[12px] text-[var(--text-secondary)] truncate">
                {bugReportHint || 'Pre-fills redacted version & environment info on GitHub Issues'}
              </p>
            </div>
          </div>
          <a
            href={bugReportPreview.url}
            target="_blank"
            rel="noopener noreferrer"
            data-testid="about-report-bug-link"
            onClick={(e) => void handleReportBug(e)}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-[8px] text-[12.5px] font-medium bg-[var(--bg-l1)] border border-[var(--border-subtle)] text-[var(--accent-text)] hover:border-[var(--border-interactive)] transition-colors duration-150 shrink-0"
          >
            <span>Open Issue</span>
            <ExternalLink className="w-3.5 h-3.5" />
          </a>
        </div>

        <div className="min-h-[56px] flex items-center justify-between gap-3 px-4 py-3 rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-l2)] hover:bg-[var(--bg-l3)] transition-colors duration-150">
          <div className="flex items-center gap-3 min-w-0">
            <div className="w-8 h-8 rounded-[8px] bg-[var(--bg-l1)] border border-[var(--border-subtle)] flex items-center justify-center shrink-0 text-[var(--accent-text)]">
              <MessageSquare className="w-4 h-4" />
            </div>
            <div className="min-w-0">
              <div className="text-[13.5px] font-medium text-[var(--text-primary)]">
                Feedback &amp; Discussions
              </div>
              <p className="text-[12px] text-[var(--text-secondary)] truncate">
                Share ideas, workflows, and feature requests with the community
              </p>
            </div>
          </div>
          <a
            href={discussionsUrl}
            target="_blank"
            rel="noopener noreferrer"
            data-testid="about-discussions-link"
            onClick={(e) => handleExternalLinkClick(e, discussionsUrl)}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-[8px] text-[12.5px] font-medium bg-[var(--bg-l1)] border border-[var(--border-subtle)] text-[var(--accent-text)] hover:border-[var(--border-interactive)] transition-colors duration-150 shrink-0"
          >
            <span>Discussions</span>
            <ExternalLink className="w-3.5 h-3.5" />
          </a>
        </div>

        <SettingsSummaryRow
          icon={<Sparkles className="w-4 h-4" />}
          title="What's New / Release Notes"
          subtitle={`Cached offline highlights for v${liveVersion}`}
          actionLabel="Read"
          onAction={(el) => {
            setReleaseNotesReturnEl(el);
            setReleaseNotesOpen(true);
          }}
          testId="about-release-notes-row"
        />
      </SettingsSection>

      {/* 3. Redacted Diagnostics */}
      <SettingsSection
        title="Redacted Diagnostics"
        description="Safe to share in bug reports — strips API keys, bearer tokens, and Windows usernames."
      >
        <div className="flex flex-wrap items-center gap-2.5">
          <button
            type="button"
            data-testid="about-copy-safe-summary"
            onClick={() => void handleCopySafeSummary()}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-[8px] text-[12.5px] font-medium border border-[var(--border-subtle)] bg-[var(--bg-l2)] text-[var(--text-primary)] hover:bg-[var(--bg-l3)] transition-colors duration-150"
          >
            {copiedSummary ? (
              <>
                <Check className="w-3.5 h-3.5 text-[var(--success)]" />
                <span className="text-[var(--success)]">Copied Safe Summary</span>
              </>
            ) : (
              <>
                <Copy className="w-3.5 h-3.5 text-[var(--text-secondary)]" />
                <span>Copy Safe Summary</span>
              </>
            )}
          </button>

          <button
            type="button"
            disabled={exportingDiag}
            data-testid="about-export-diagnostics"
            onClick={() => void handleExportDiagnostics()}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-[8px] text-[12.5px] font-medium border border-[var(--border-subtle)] bg-[var(--bg-l2)] text-[var(--text-primary)] hover:bg-[var(--bg-l3)] transition-colors duration-150 disabled:opacity-60"
          >
            {exportingDiag ? (
              <Loader2 className="w-3.5 h-3.5 animate-spin" />
            ) : (
              <Download className="w-3.5 h-3.5 text-[var(--text-secondary)]" />
            )}
            <span>Export Diagnostics</span>
          </button>
        </div>
      </SettingsSection>

      {/* 4. Collapsed Accordions: Open-Source Licenses, Advanced Runtime & Danger Zone */}
      <AccordionRoot className="space-y-2">
        <AccordionItem value="licenses">
          <AccordionHeader>
            <AccordionTrigger className="text-[13px] font-medium text-[var(--text-primary)]">
              <span className="inline-flex items-center gap-2">
                <BookOpen className="w-4 h-4 text-[var(--text-secondary)]" />
                <span>Open-Source Licenses</span>
              </span>
            </AccordionTrigger>
          </AccordionHeader>
          <AccordionPanel className="pt-3 space-y-3">
            <p className="text-[12.5px] text-[var(--text-secondary)]">
              {about?.licenses_summary?.core ||
                'Apache-2.0 (100% permissive Python & Node core; zero in-process copyleft dependencies).'}
            </p>
            <SettingsSummaryRow
              icon={<FileCode2 className="w-4 h-4" />}
              title="Third-Party Dependency Notices"
              subtitle="Lazy-loaded offline license registry (licenses.json)"
              actionLabel="Browse"
              onAction={(el) => void handleOpenLicenses(el)}
            />
          </AccordionPanel>
        </AccordionItem>

        <AccordionItem value="advanced-runtime">
          <AccordionHeader>
            <AccordionTrigger className="text-[13px] font-medium text-[var(--text-primary)]">
              Advanced Runtime &amp; Logs
            </AccordionTrigger>
          </AccordionHeader>
          <AccordionPanel className="pt-3 space-y-3">
            <div className="flex items-center justify-between gap-4">
              <div>
                <div className="text-[13px] font-medium text-[var(--text-primary)]">
                  Developer Mode
                </div>
                <p className="text-[12px] text-[var(--text-secondary)]">
                  Show advanced routing overrides, raw tool payloads, and diagnostic metadata.
                </p>
              </div>
              <Switch
                checked={developerMode}
                onCheckedChange={onSetDeveloperMode}
                aria-label="Developer Mode"
              />
            </div>

            <div className="flex flex-wrap items-center gap-2 pt-1">
              {isTauriDesktopRuntime() && (
                <button
                  type="button"
                  onClick={() => void openDesktopLogsFolder()}
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-[8px] text-[12.5px] font-medium border border-[var(--border-subtle)] bg-[var(--bg-l2)] text-[var(--text-primary)] hover:bg-[var(--bg-l3)]"
                >
                  <FolderOpen className="w-3.5 h-3.5" />
                  <span>Open Logs Folder</span>
                </button>
              )}
              <button
                type="button"
                disabled={restarting}
                onClick={() => void handleRestartServices()}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-[8px] text-[12.5px] font-medium border border-[var(--border-subtle)] bg-[var(--bg-l2)] text-[var(--text-primary)] hover:bg-[var(--bg-l3)] disabled:opacity-60"
              >
                <RefreshCw className={`w-3.5 h-3.5 ${restarting ? 'animate-spin' : ''}`} />
                <span>{restarting ? 'Restarting…' : 'Restart Services'}</span>
              </button>
            </div>
          </AccordionPanel>
        </AccordionItem>

        <AccordionItem value="danger-zone">
          <AccordionHeader>
            <AccordionTrigger className="text-[13px] font-medium text-[var(--danger)]">
              <span className="inline-flex items-center gap-2">
                <AlertTriangle className="w-4 h-4" />
                <span>Danger Zone</span>
              </span>
            </AccordionTrigger>
          </AccordionHeader>
          <AccordionPanel className="pt-3 space-y-2 text-[12.5px] text-[var(--text-secondary)]">
            <p>
              Destructive data actions (clearing learned memories or revoking remote sessions) are
              available under <strong>Memory, Packs &amp; Privacy</strong> with explicit
              confirmation prompts.
            </p>
          </AccordionPanel>
        </AccordionItem>
      </AccordionRoot>

      {/* In-App Release Notes Drawer */}
      <SettingsSlideOverDrawer
        open={releaseNotesOpen}
        title={`What's New in OpenSolen v${liveVersion}`}
        subtitle="Cached locally for offline viewing"
        onClose={() => setReleaseNotesOpen(false)}
        returnFocusTo={releaseNotesReturnEl}
        testId="release-notes-drawer"
      >
        <div className="space-y-3 text-[13px] text-[var(--text-primary)] leading-relaxed whitespace-pre-wrap">
          {releaseNotesMarkdown}
        </div>
      </SettingsSlideOverDrawer>

      {/* Lazy-Loaded Open-Source Licenses Viewer Drawer */}
      <SettingsSlideOverDrawer
        open={licensesOpen}
        title="Open-Source Licenses"
        subtitle={
          licensesList ? `${licensesList.length} packages` : 'Loading local license registry…'
        }
        onClose={() => setLicensesOpen(false)}
        returnFocusTo={licensesReturnEl}
        testId="licenses-viewer-drawer"
      >
        <div className="space-y-3">
          <input
            type="search"
            value={licensesFilter}
            onChange={(e) => setLicensesFilter(e.target.value)}
            placeholder="Filter packages or licenses…"
            aria-label="Filter open-source licenses"
            className="w-full px-3 py-2 rounded-[8px] border border-[var(--border-subtle)] bg-[var(--bg-l2)] text-[13px] text-[var(--text-primary)] placeholder:text-[var(--text-muted)]"
          />
          {loadingLicenses ? (
            <div className="py-8 flex items-center justify-center gap-2 text-[13px] text-[var(--text-secondary)]">
              <Loader2 className="w-4 h-4 animate-spin" />
              <span>Loading licenses…</span>
            </div>
          ) : filteredLicenses.length === 0 ? (
            <p className="py-6 text-center text-[12.5px] text-[var(--text-secondary)]">
              No matching packages found.
            </p>
          ) : (
            <div className="space-y-1.5">
              {filteredLicenses.slice(0, 150).map((entry, idx) => (
                <div
                  key={`${entry.name}-${entry.version || idx}`}
                  className="flex items-center justify-between gap-2 px-3 py-2 rounded-[8px] border border-[var(--border-subtle)] bg-[var(--bg-l2)] text-[12px]"
                >
                  <div className="min-w-0">
                    <div className="font-medium text-[var(--text-primary)] truncate">
                      {entry.name}
                      {entry.version ? ` ${entry.version}` : ''}
                    </div>
                    {entry.ecosystem && (
                      <div className="text-[11px] text-[var(--text-muted)]">{entry.ecosystem}</div>
                    )}
                  </div>
                  <span className="px-2 py-0.5 rounded-full bg-[var(--bg-l1)] border border-[var(--border-subtle)] text-[11px] font-mono text-[var(--text-secondary)] shrink-0">
                    {entry.license || 'Permissive'}
                  </span>
                </div>
              ))}
            </div>
          )}
        </div>
      </SettingsSlideOverDrawer>
    </div>
  );
};
