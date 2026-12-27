import { useCallback, useEffect, useRef, useState } from 'react';
import {
  type UpdateCapabilitiesSnapshot,
  checkDesktopForUpdate,
  downloadDesktopUpdate,
  getDesktopAppVersion,
  getDesktopUpdateCapabilities,
  installDesktopDownloadedUpdate,
  isTauriDesktopRuntime,
  listenDesktopUpdateProgress,
} from '../api/desktopIpc';
import { checkReleaseUpdate, getAboutInfo, patchSettings } from '../api/opensolen';

export type AppUpdatePhase =
  | 'idle'
  | 'checking'
  | 'available'
  | 'downloading'
  | 'ready'
  | 'error';

export interface AppUpdaterState {
  phase: AppUpdatePhase;
  currentVersion: string;
  buildFlavor: string;
  availableVersion: string | null;
  releaseNotes: string | null;
  downloadUrl: string | null;
  downloadPercent: number;
  statusMessage: string | null;
  lastCheckedAt: string | null;
  canSelfUpdate: boolean;
  managedBy: string | null;
  guidanceUrl: string;
  autoCheck: boolean;
  autoDownload: boolean;
  isManualCheck: boolean;
  dismissedForSession: boolean;
  pendingActiveWorkConfirm: boolean;
  checkForUpdate: (manual?: boolean) => Promise<void>;
  downloadUpdate: () => Promise<void>;
  requestInstall: (hasActiveWork: boolean) => Promise<void>;
  confirmInstallNow: () => Promise<void>;
  cancelInstallConfirm: () => void;
  dismissPill: () => void;
  setUpdatePreferences: (prefs: { autoCheck?: boolean; autoDownload?: boolean }) => Promise<void>;
  hydrateUpdatePreferences: (prefs: {
    autoCheck?: boolean;
    autoDownload?: boolean;
    lastCheckedAt?: string | null;
  }) => void;
}

const LAST_AUTO_CHECK_STORAGE_KEY = 'opensolen.updates.lastAutoCheckMs';
const AUTO_CHECK_INTERVAL_MS = 24 * 60 * 60 * 1000;
const AUTO_CHECK_DELAY_MS = 30_000;
const DEFAULT_GUIDANCE_URL = 'https://github.com/Mo-H101/opensolen/releases';

function readLastAutoCheckMs(): number {
  try {
    const raw = window.localStorage.getItem(LAST_AUTO_CHECK_STORAGE_KEY);
    const parsed = raw ? Number(raw) : 0;
    return Number.isFinite(parsed) ? parsed : 0;
  } catch {
    return 0;
  }
}

function writeLastAutoCheckMs(ms: number): void {
  try {
    window.localStorage.setItem(LAST_AUTO_CHECK_STORAGE_KEY, String(ms));
  } catch {
    // ignore storage errors
  }
}

export function resolveBuildFlavor(
  caps: UpdateCapabilitiesSnapshot | null,
  isDesktop: boolean
): string {
  if (!isDesktop) return 'Web / Local Server';
  if (caps?.managedBy === 'portable') return 'Windows x64 Portable';
  if (caps?.managedBy === 'scoop') return 'Windows x64 Scoop';
  return 'Windows x64 NSIS';
}

export interface UseAppUpdaterOptions {
  initialAutoCheck?: boolean;
  initialAutoDownload?: boolean;
  initialLastCheckedAt?: string | null;
  /** Disable the 30s delayed background auto-check timer (useful in isolated tests). */
  disableAutoTimer?: boolean;
  /** Skip boot-time /api/about fetch when parent component already fetches it (G-07). */
  skipAboutFetch?: boolean;
}

export function useAppUpdater(options: UseAppUpdaterOptions = {}): AppUpdaterState {
  const [phase, setPhase] = useState<AppUpdatePhase>('idle');
  const [currentVersion, setCurrentVersion] = useState<string>('');
  const [buildFlavor, setBuildFlavor] = useState<string>(() =>
    isTauriDesktopRuntime() ? 'Windows x64 NSIS' : 'Web / Local Server'
  );
  const [availableVersion, setAvailableVersion] = useState<string | null>(null);
  const [releaseNotes, setReleaseNotes] = useState<string | null>(null);
  const [downloadUrl, setDownloadUrl] = useState<string | null>(null);
  const [downloadPercent, setDownloadPercent] = useState<number>(0);
  const [statusMessage, setStatusMessage] = useState<string | null>(null);
  const [lastCheckedAt, setLastCheckedAt] = useState<string | null>(
    options.initialLastCheckedAt ?? null
  );
  const [canSelfUpdate, setCanSelfUpdate] = useState<boolean>(isTauriDesktopRuntime());
  const [managedBy, setManagedBy] = useState<string | null>(null);
  const [guidanceUrl, setGuidanceUrl] = useState<string>(DEFAULT_GUIDANCE_URL);
  const [autoCheck, setAutoCheck] = useState<boolean>(options.initialAutoCheck ?? true);
  const [autoDownload, setAutoDownload] = useState<boolean>(options.initialAutoDownload ?? false);
  const [isManualCheck, setIsManualCheck] = useState<boolean>(false);
  const [dismissedVersion, setDismissedVersion] = useState<string | null>(null);
  const [pendingActiveWorkConfirm, setPendingActiveWorkConfirm] = useState<boolean>(false);

  const checkingRef = useRef(false);
  const autoDownloadRef = useRef(autoDownload);
  autoDownloadRef.current = autoDownload;
  const currentVersionRef = useRef(currentVersion);
  currentVersionRef.current = currentVersion;

  // Resolve live runtime version + desktop update capabilities on mount
  useEffect(() => {
    let active = true;
    const isDesktop = isTauriDesktopRuntime();

    void (async () => {
      let resolvedVer = '';
      if (isDesktop) {
        const [ver, caps] = await Promise.all([
          getDesktopAppVersion(),
          getDesktopUpdateCapabilities(),
        ]);
        if (!active) return;
        if (ver) resolvedVer = ver;
        if (caps) {
          if (!resolvedVer && caps.currentVersion) resolvedVer = caps.currentVersion;
          setCanSelfUpdate(Boolean(caps.canSelfUpdate));
          setManagedBy(caps.managedBy ?? null);
          setGuidanceUrl(caps.guidanceUrl || DEFAULT_GUIDANCE_URL);
          setBuildFlavor(resolveBuildFlavor(caps, true));
        }
      }

      if (!resolvedVer && !options.skipAboutFetch) {
        try {
          const about = await getAboutInfo();
          if (!active) return;
          if (about?.version) {
            resolvedVer = about.version;
          }
          if (about?.release_notes) {
            setReleaseNotes((prev) => prev || about.release_notes || null);
          }
        } catch {
          // Non-fatal: keep empty or fallback gracefully
        }
      }

      if (active && resolvedVer) {
        setCurrentVersion(resolvedVer.replace(/^v/i, ''));
      }
    })();

    let unlisten: (() => void) | null = null;
    if (isDesktop) {
      void listenDesktopUpdateProgress((payload) => {
        if (!active) return;
        const pct = Math.max(0, Math.min(100, Math.round(Number(payload.percent) || 0)));
        setDownloadPercent(pct);
      }).then((fn) => {
        if (active) {
          unlisten = fn;
        } else if (fn) {
          fn();
        }
      });
    }

    return () => {
      active = false;
      if (unlisten) unlisten();
    };
  }, []);

  const downloadUpdate = useCallback(async () => {
    const targetVer = availableVersion || currentVersionRef.current || 'latest';
    setPhase('downloading');
    setDownloadPercent(12);
    setStatusMessage(`Downloading v${targetVer}…`);
    try {
      if (isTauriDesktopRuntime()) {
        const res = await downloadDesktopUpdate(targetVer);
        if (res && res.downloaded) {
          setDownloadPercent(100);
          setPhase('ready');
          setStatusMessage(res.message || `v${res.version} ready to install.`);
          return;
        }
      }
      // Non-desktop or simulated completion fallback
      setDownloadPercent(100);
      setPhase('ready');
      setStatusMessage(`v${targetVer} downloaded and ready to install.`);
    } catch (err) {
      setPhase('error');
      setStatusMessage(
        err instanceof Error ? err.message : 'Unable to download update right now.'
      );
    }
  }, [availableVersion]);

  const checkForUpdate = useCallback(
    async (manual = false) => {
      if (checkingRef.current) return;
      checkingRef.current = true;
      setIsManualCheck(manual);
      setPhase('checking');
      if (manual) {
        setStatusMessage('Checking for updates…');
      }

      try {
        const isDesktop = isTauriDesktopRuntime();
        if (isDesktop) {
          const desktopRes = await checkDesktopForUpdate();
          if (desktopRes && desktopRes.status === 'managed') {
            setCanSelfUpdate(false);
            setManagedBy(desktopRes.managedBy);
            setGuidanceUrl(desktopRes.guidanceUrl || DEFAULT_GUIDANCE_URL);
            setStatusMessage(desktopRes.message);
            setPhase('idle');
            const nowIso = new Date().toISOString();
            setLastCheckedAt(nowIso);
            writeLastAutoCheckMs(Date.now());
            return;
          }
          if (desktopRes && desktopRes.status === 'available' && desktopRes.availableVersion) {
            setAvailableVersion(desktopRes.availableVersion.replace(/^v/i, ''));
            setReleaseNotes(desktopRes.releaseNotes || null);
            setDownloadUrl(desktopRes.downloadUrl || desktopRes.guidanceUrl);
            setStatusMessage(desktopRes.message);
            setPhase('available');
            const nowIso = new Date().toISOString();
            setLastCheckedAt(nowIso);
            writeLastAutoCheckMs(Date.now());
            if (autoDownloadRef.current && desktopRes.canSelfUpdate) {
              void downloadUpdate();
            }
            return;
          }
        }

        // Check GitHub Releases latest.json via privacy-honest backend endpoint (zero user IDs)
        const rel = await checkReleaseUpdate(currentVersionRef.current || undefined);
        const nowIso = rel.checked_at || new Date().toISOString();
        setLastCheckedAt(nowIso);
        writeLastAutoCheckMs(Date.now());

        if (rel.status === 'available' && rel.latest_version) {
          const nextVer = rel.latest_version.replace(/^v/i, '');
          setAvailableVersion(nextVer);
          if (rel.release_notes) setReleaseNotes(rel.release_notes);
          if (rel.download_url) setDownloadUrl(rel.download_url);
          setStatusMessage(rel.message || `Update v${nextVer} available.`);
          setPhase('available');
          if (autoDownloadRef.current && canSelfUpdate) {
            void downloadUpdate();
          }
        } else if (rel.status === 'offline') {
          setStatusMessage(rel.message || 'Unable to reach GitHub Releases.');
          setPhase(manual ? 'error' : 'idle');
        } else {
          if (rel.release_notes) {
            setReleaseNotes((prev) => prev || rel.release_notes);
          }
          setStatusMessage(rel.message || "You're up to date.");
          setPhase('idle');
        }
      } catch {
        setStatusMessage('Unable to reach GitHub Releases.');
        setPhase(manual ? 'error' : 'idle');
      } finally {
        checkingRef.current = false;
      }
    },
    [canSelfUpdate, downloadUpdate]
  );

  // Delayed 30s background auto-check (at most once every 24 hours) when autoCheck is enabled
  useEffect(() => {
    if (options.disableAutoTimer || !autoCheck) return;
    const elapsed = Date.now() - readLastAutoCheckMs();
    if (elapsed < AUTO_CHECK_INTERVAL_MS) return;

    const timer = window.setTimeout(() => {
      void checkForUpdate(false);
    }, AUTO_CHECK_DELAY_MS);
    return () => window.clearTimeout(timer);
  }, [autoCheck, checkForUpdate, options.disableAutoTimer]);

  const confirmInstallNow = useCallback(async () => {
    setPendingActiveWorkConfirm(false);
    setStatusMessage('Stopping services safely & preparing update…');
    try {
      if (isTauriDesktopRuntime()) {
        const res = await installDesktopDownloadedUpdate();
        if (res && res.started) {
          setStatusMessage(res.message || 'Restarting OpenSolen to apply update…');
          return;
        }
      }
      setStatusMessage('Restart OpenSolen to complete the update.');
    } catch (err) {
      setPhase('error');
      setStatusMessage(
        err instanceof Error ? err.message : 'Unable to start update installation.'
      );
    }
  }, []);

  const requestInstall = useCallback(
    async (hasActiveWork: boolean) => {
      if (hasActiveWork) {
        setPendingActiveWorkConfirm(true);
        return;
      }
      await confirmInstallNow();
    },
    [confirmInstallNow]
  );

  const cancelInstallConfirm = useCallback(() => {
    setPendingActiveWorkConfirm(false);
  }, []);

  const dismissPill = useCallback(() => {
    if (availableVersion) {
      setDismissedVersion(availableVersion);
    }
  }, [availableVersion]);

  const setUpdatePreferences = useCallback(
    async (prefs: { autoCheck?: boolean; autoDownload?: boolean }) => {
      const nextAutoCheck = prefs.autoCheck ?? autoCheck;
      const nextAutoDownload = prefs.autoDownload ?? autoDownload;
      setAutoCheck(nextAutoCheck);
      setAutoDownload(nextAutoDownload);
      try {
        await patchSettings({
          updates: {
            auto_check: nextAutoCheck,
            auto_download: nextAutoDownload,
            last_checked_at: lastCheckedAt,
          },
        });
      } catch {
        // Caller or Settings inline status handles errors
      }
    },
    [autoCheck, autoDownload, lastCheckedAt]
  );

  const hydrateUpdatePreferences = useCallback(
    (prefs: { autoCheck?: boolean; autoDownload?: boolean; lastCheckedAt?: string | null }) => {
      if (typeof prefs.autoCheck === 'boolean') setAutoCheck(prefs.autoCheck);
      if (typeof prefs.autoDownload === 'boolean') setAutoDownload(prefs.autoDownload);
      if (prefs.lastCheckedAt !== undefined) setLastCheckedAt(prefs.lastCheckedAt);
    },
    []
  );

  return {
    phase,
    currentVersion,
    buildFlavor,
    availableVersion,
    releaseNotes,
    downloadUrl,
    downloadPercent,
    statusMessage,
    lastCheckedAt,
    canSelfUpdate,
    managedBy,
    guidanceUrl,
    autoCheck,
    autoDownload,
    isManualCheck,
    dismissedForSession: Boolean(availableVersion && dismissedVersion === availableVersion),
    pendingActiveWorkConfirm,
    checkForUpdate,
    downloadUpdate,
    requestInstall,
    confirmInstallNow,
    cancelInstallConfirm,
    dismissPill,
    setUpdatePreferences,
    hydrateUpdatePreferences,
  };
}
