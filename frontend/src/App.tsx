import React, { Suspense, lazy, useState, useEffect, useRef, useMemo, useCallback } from 'react';
import { BRAND } from './config/brand';
import {
  AssistantProfile,
  AuthStatus,
  BrowserLiveState,
  ConversationBrowserState,
  ImageAttachment,
  KnowledgeSource,
  MemoryStatus,
  ModelItem,
  NotebookSummary,
  PackItem,
  PersonaItem,
  TaskItem,
  TerminalIsolationStatus,
  ResearchReport,
  ToolApprovalRequest,
  ToolServerInfo,
  cancelPack,
  approvePersonalDirective,
  cancelTaskRun,
  createNotebook,
  createTask,
  deleteConversation,
  deleteKnowledgeSource,
  deleteNotebook,
  deletePersonalDirective,
  deletePersonalFact,
  deleteTask,
  dismissPersonalDirective,
  fetchActiveStreamIds,
  fetchAssistants,
  fetchAuthStatus,
  fetchConversation,
  fetchConversationBrowserState,
  fetchConversationExportHtml,
  fetchConversationMessagesPage,
  fetchConversations,
  fetchKnowledgeSources,
  fetchMemoryStatus,
  fetchModels,
  fetchNotebookExportHtml,
  fetchNotebooks,
  fetchRetentionStatus,
  fetchTaskPendingApprovals,
  fetchTasks,
  fetchTerminalStatus,
  fetchToolServers,
  getConversationExportUrl,
  getNotebookExportUrl,
  getOnboardingStatus,
  getSettings,
  linkKnowledgeSourceToNotebook,
  listPacks,
  listPersonas,
  logoutSession,
  moveConversationToNotebook,
  onAuthUnauthorized,
  patchSettings,
  pausePack,
  reconnectToolServer,
  renameConversation,
  resolveApiUrl,
  respondToToolApproval,
  resumePack,
  runTaskNow,
  saveConversationBrowserState,
  saveResearchToNotebook,
  selectConversationBranch,
  sendBrowserInput,
  suppressMemoryForConversation,
  toggleToolServer,
  updateNotebook,
  updateTask,
  uploadImageFile,
  uploadKnowledgeFile,
  uploadNotebookKnowledgeFile,
} from './api/opensolen';
import { Upload } from 'lucide-react';
import {
  closeEmbeddedBrowser,
  exportHtmlToDesktopPdf,
  getDesktopStartupStatus,
  getLastDesktopBootstrapError,
  initDesktopBootstrap,
  isTauriDesktop,
  isTauriDesktopRuntime,
  listenDesktopServicesRestarted,
  pickDesktopWorkspaceFolder,
  reinitDesktopBootstrap,
  retryDesktopServices,
  setEmbeddedBrowserVisible,
  syncDesktopActiveWork,
} from './api/desktopIpc';
import type { ArtifactPayload } from './components/ArtifactPreviewPane';
import { ChatHeader } from './components/ChatHeader';
import { ChatTranscript } from './components/ChatTranscript';
import { Composer, ComposerSurfaceMode } from './components/Composer';
import {
  GracefulDegradationBanner,
  TerminalRecoveryCard,
} from './components/GracefulDegradationBanner';
import type { SettingsTabId } from './components/SettingsView';
import { Sidebar } from './components/Sidebar';
import {
  SplitPaneResizer,
  clampRightPaneWidth,
  loadStoredRightPaneWidth,
  saveStoredRightPaneWidth,
} from './components/SplitPaneResizer';
import { showAppToast } from './components/ui/Toast';
import { OpenSolenLogo } from './components/OpenSolenLogo';
import { useChatStream } from './hooks/useChatStream';
import { useGlobalShortcuts } from './hooks/useGlobalShortcuts';
import { useLocalTTS } from './hooks/useLocalTTS';
import { useThemeManager } from './hooks/useThemeManager';
import {
  DEFAULT_ASSISTANTS,
  UIConversation,
  mapBackendMessages,
  mapSummary,
  mergeConversationTitle,
} from './types/chat';
import {
  canAutoFocusComposer,
  clearDraftForConversation,
  getDraftForConversation,
  groupConversationsByDate,
  loadStickyComposerPrefs,
  saveDraftForConversation,
  saveStickyComposerPrefs,
} from './utils/chatHelpers';
import { copyTextToClipboard } from './utils/clipboard';
import { useAppUpdater } from './hooks/useAppUpdater';

const ArtifactPreviewPane = lazy(() => import('./components/ArtifactPreviewPane'));
const ResearchReportPane = lazy(() => import('./components/ResearchReportPane'));
const LiveBrowserPane = lazy(() => import('./components/LiveBrowserPane'));
const FirstRunWizard = lazy(() => import('./components/FirstRunWizard'));
const SettingsView = lazy(() => import('./components/SettingsView'));
const AuthLockScreen = lazy(() =>
  import('./components/AuthLockScreen').then((m) => ({ default: m.AuthLockScreen }))
);
const CommandPalette = lazy(() =>
  import('./components/CommandPalette').then((m) => ({ default: m.CommandPalette }))
);
const ConnectorsDrawer = lazy(() =>
  import('./components/ConnectorsDrawer').then((m) => ({ default: m.ConnectorsDrawer }))
);
const DashboardView = lazy(() =>
  import('./components/DashboardView').then((m) => ({ default: m.DashboardView }))
);
const KnowledgeDrawer = lazy(() =>
  import('./components/KnowledgeDrawer').then((m) => ({ default: m.KnowledgeDrawer }))
);
const MemoryDrawer = lazy(() =>
  import('./components/MemoryDrawer').then((m) => ({ default: m.MemoryDrawer }))
);
const MemoryExtractModal = lazy(() =>
  import('./components/MemoryExtractModal').then((m) => ({ default: m.MemoryExtractModal }))
);
const NotebookModal = lazy(() =>
  import('./components/NotebookModal').then((m) => ({ default: m.NotebookModal }))
);
const ShortcutsModal = lazy(() =>
  import('./components/ShortcutsModal').then((m) => ({ default: m.ShortcutsModal }))
);
const TasksDrawer = lazy(() =>
  import('./components/TasksDrawer').then((m) => ({ default: m.TasksDrawer }))
);

const MAX_IMAGES_PER_MESSAGE = 4;
const MAX_IMAGE_SIZE_BYTES = 5 * 1024 * 1024;
const ALLOWED_IMAGE_TYPES = new Set(['image/png', 'image/jpeg', 'image/webp', 'image/gif']);
const RECENT_WORKSPACE_FOLDERS_STORAGE_KEY = 'opensolen.recent_workspace_folders';

function mergeRecentWorkspaceFolders(existing: string[], activePath?: string, maxItems = 6): string[] {
  const merged: string[] = [];
  const seen = new Set<string>();
  const candidates = [activePath || '', ...existing];
  for (const raw of candidates) {
    const trimmed = (raw || '').trim();
    if (!trimmed) continue;
    const key = trimmed.toLowerCase();
    if (seen.has(key)) continue;
    seen.add(key);
    merged.push(trimmed);
    if (merged.length >= maxItems) break;
  }
  return merged;
}

function loadStoredRecentFolders(): string[] {
  try {
    const raw = window.localStorage.getItem(RECENT_WORKSPACE_FOLDERS_STORAGE_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    return Array.isArray(parsed) ? parsed.filter((x): x is string => typeof x === 'string' && Boolean(x.trim())) : [];
  } catch {
    return [];
  }
}

function saveStoredRecentFolders(folders: string[]): void {
  try {
    window.localStorage.setItem(RECENT_WORKSPACE_FOLDERS_STORAGE_KEY, JSON.stringify(folders.slice(0, 6)));
  } catch {
    // Ignore storage quota errors
  }
}

export function getTimeOfDayGreeting(hour: number = new Date().getHours()): 'morning' | 'afternoon' | 'evening' {
  if (hour < 12) return 'morning';
  if (hour < 18) return 'afternoon';
  return 'evening';
}

export function buildNewChatGreeting(
  composerMode: 'chat' | 'task',
  userDisplayName: string,
  greetingIndex: number = 0,
  hour?: number
): string {
  const cleanName = (userDisplayName || '').trim();
  if (composerMode === 'task') {
    return cleanName ? `What can I tackle for you, ${cleanName}?` : 'What can I tackle for you?';
  }
  const idx = Math.abs(Math.floor(greetingIndex));
  if (cleanName) {
    const timeOfDay = getTimeOfDayGreeting(hour);
    const namedPool = [
      `What can I help you with, ${cleanName}?`,
      `Good ${timeOfDay}, ${cleanName}.`,
      `Where should we start, ${cleanName}?`,
      `What's on your mind, ${cleanName}?`,
      `Ready when you are, ${cleanName}.`,
    ];
    return namedPool[idx % namedPool.length];
  }
  const anonymousPool = [
    'What can I help you with?',
    'Where should we start?',
    "What's on your mind today?",
    'Ready when you are.',
  ];
  return anonymousPool[idx % anonymousPool.length];
}

export default function App() {
  const {
    theme,
    isDark,
    palette,
    density,
    setTheme,
    toggleTheme,
    setPalette,
    setDensity,
  } = useThemeManager();
  const appUpdater = useAppUpdater();

  // v1.6 Auth Gate state
  const [authStatus, setAuthStatus] = useState<AuthStatus | null>(null);
  const [authChecked, setAuthChecked] = useState(false);
  const [reconnectingDesktop, setReconnectingDesktop] = useState(false);
  const [desktopReconnectFailed, setDesktopReconnectFailed] = useState(false);
  const [desktopReconnectError, setDesktopReconnectError] = useState<string | null>(null);
  const [authRevision, setAuthRevision] = useState(0);
  const desktopReauthInFlightRef = useRef<Promise<boolean> | null>(null);
  const retryDesktopReauthRef = useRef<
    ((options?: { triggerRecovery?: boolean }) => Promise<boolean>) | null
  >(null);

  // Core navigation & layout state
  const [conversations, setConversations] = useState<UIConversation[]>([]);
  const [activeConvId, setActiveConvId] = useState<string | null>(null);
  const hasRestoredInitialConvRef = useRef(false);
  const [activeStreamIds, setActiveStreamIds] = useState<string[]>([]);
  const [sidebarOpen, setSidebarOpen] = useState(true);
  const [mobileDrawerOpen, setMobileDrawerOpen] = useState(false);
  const [searchQuery, setSearchQuery] = useState('');
  const [commandPaletteOpen, setCommandPaletteOpen] = useState(false);
  const [shortcutsModalOpen, setShortcutsModalOpen] = useState(false);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [settingsInitialTab, setSettingsInitialTab] = useState<SettingsTabId>('general');
  const [wizardOpen, setWizardOpen] = useState(false);
  const [simplifyChatControls, setSimplifyChatControls] = useState(true);
  const [developerMode, setDeveloperMode] = useState(false);
  const [rtlMode, setRtlMode] = useState<'auto' | 'ltr' | 'rtl'>('auto');
  const [packs, setPacks] = useState<PackItem[]>([]);
  const [personas, setPersonas] = useState<PersonaItem[]>([]);
  const [terminalStatus, setTerminalStatus] = useState<TerminalIsolationStatus | null>(null);
  const [reprobingTerminal, setReprobingTerminal] = useState(false);
  const [degradationBanner, setDegradationBanner] = useState<{
    kind: 'pdf_direct_read' | 'tts_browser_fallback' | 'tts_runtime_error';
    detail?: string;
    packInstalled?: boolean;
  } | null>(null);
  const [dismissedTerminalRecovery, setDismissedTerminalRecovery] = useState(false);
  const [politeAnnouncement, setPoliteAnnouncement] = useState('');
  const [assertiveAnnouncement, setAssertiveAnnouncement] = useState('');

  const [notebooksSectionOpen, setNotebooksSectionOpen] = useState<boolean>(() => {
    try {
      const saved = window.localStorage.getItem('opensolen.sidebar.notebooksOpen');
      return saved === null ? true : saved === 'true';
    } catch {
      return true;
    }
  });
  const [chatsSectionOpen, setChatsSectionOpen] = useState<boolean>(() => {
    try {
      const saved = window.localStorage.getItem('opensolen.sidebar.chatsOpen');
      return saved === null ? true : saved === 'true';
    } catch {
      return true;
    }
  });

  const toggleNotebooksSection = useCallback(() => {
    setNotebooksSectionOpen((prev) => {
      const next = !prev;
      try {
        window.localStorage.setItem('opensolen.sidebar.notebooksOpen', String(next));
      } catch {
        // Ignore storage quota errors
      }
      return next;
    });
  }, []);

  const toggleChatsSection = useCallback(() => {
    setChatsSectionOpen((prev) => {
      const next = !prev;
      try {
        window.localStorage.setItem('opensolen.sidebar.chatsOpen', String(next));
      } catch {
        // Ignore storage quota errors
      }
      return next;
    });
  }, []);

  // Model, Mode, Agent & Escalate state (with sticky composer preferences)
  const stickyPrefs = useMemo(() => loadStickyComposerPrefs(), []);
  const [models, setModels] = useState<ModelItem[]>([{ id: 'auto', owned_by: 'Model Router' }]);
  const [selectedModelId, setSelectedModelId] = useState<string>(
    stickyPrefs.selectedModelId || 'auto'
  );
  const [routerOnline, setRouterOnline] = useState<boolean>(true);
  const [assistants, setAssistants] = useState<AssistantProfile[]>(DEFAULT_ASSISTANTS);
  const [selectedAssistant, setSelectedAssistant] = useState<string>('auto');
  const [composerMode, setComposerMode] = useState<ComposerSurfaceMode>('chat');
  const [agentMode, setAgentMode] = useState(false);
  const [webSearch, setWebSearch] = useState<boolean>(Boolean(stickyPrefs.webSearch));
  const [deepResearch, setDeepResearch] = useState<boolean>(false);
  const [deepThink, setDeepThink] = useState(false);
  const [escalate, setEscalate] = useState(false);
  const [incognitoMode, setIncognitoMode] = useState(false);
  const [input, setInput] = useState<string>(() => getDraftForConversation(null));
  const [showDashboard, setShowDashboard] = useState(false);
  const [loadingMoreMessages, setLoadingMoreMessages] = useState(false);
  const [workspaceDir, setWorkspaceDir] = useState<string>('');
  const [userDisplayName, setUserDisplayName] = useState<string>('');
  const [greetingIndex, setGreetingIndex] = useState<number>(0);
  const [recentWorkspaceFolders, setRecentWorkspaceFolders] = useState<string[]>(() =>
    loadStoredRecentFolders()
  );
  const [savingWorkspaceFolder, setSavingWorkspaceFolder] = useState(false);
  const [isCanvasDraggingFiles, setIsCanvasDraggingFiles] = useState(false);
  const canvasDragDepthRef = useRef(0);
  const workspaceSplitRef = useRef<HTMLDivElement | null>(null);
  const [rightPaneWidthPct, setRightPaneWidthPct] = useState<number>(() =>
    loadStoredRightPaneWidth()
  );
  const [isResizingRightPane, setIsResizingRightPane] = useState(false);
  const [isDesktopSplitViewport, setIsDesktopSplitViewport] = useState<boolean>(() =>
    typeof window !== 'undefined' ? window.innerWidth >= 1024 : true
  );

  useEffect(() => {
    const handleViewportResize = () => {
      setIsDesktopSplitViewport(window.innerWidth >= 1024);
    };
    window.addEventListener('resize', handleViewportResize);
    return () => window.removeEventListener('resize', handleViewportResize);
  }, []);

  const handleChangeRightPaneWidth = useCallback((nextPct: number) => {
    const clamped = clampRightPaneWidth(nextPct);
    setRightPaneWidthPct(clamped);
    saveStoredRightPaneWidth(clamped);
  }, []);

  // Drawers & Workspace state
  const [memoryDrawerOpen, setMemoryDrawerOpen] = useState(false);
  const [memoryStatus, setMemoryStatus] = useState<MemoryStatus | null>(null);

  const [knowledgeDrawerOpen, setKnowledgeDrawerOpen] = useState(false);
  const [knowledgeSources, setKnowledgeSources] = useState<KnowledgeSource[]>([]);
  const [attachedSourceIds, setAttachedSourceIds] = useState<string[]>([]);
  const [searchAllDocs, setSearchAllDocs] = useState(false);
  const [uploadingKnowledge, setUploadingKnowledge] = useState(false);
  const [ttlDays, setTtlDays] = useState<number>(7);

  const [connectorsDrawerOpen, setConnectorsDrawerOpen] = useState(false);
  const [toolServers, setToolServers] = useState<ToolServerInfo[]>([]);
  const [loadingToolServers, setLoadingToolServers] = useState(false);

  const [notebooks, setNotebooks] = useState<NotebookSummary[]>([]);
  const [activeNotebookId, setActiveNotebookId] = useState<number | null>(null);
  const [notebookModalOpen, setNotebookModalOpen] = useState(false);
  const [editingNotebook, setEditingNotebook] = useState<NotebookSummary | null>(null);
  const [uploadingNotebookFile, setUploadingNotebookFile] = useState(false);

  const [tasksDrawerOpen, setTasksDrawerOpen] = useState(false);
  const [tasks, setTasks] = useState<TaskItem[]>([]);
  const [taskPendingApprovals, setTaskPendingApprovals] = useState<ToolApprovalRequest[]>([]);
  const [loadingTasks, setLoadingTasks] = useState(false);

  // Phase 9: Vision images, Live Artifact Preview, Local TTS, Memory Extract
  const [pendingImages, setPendingImages] = useState<ImageAttachment[]>([]);
  const [uploadingImages, setUploadingImages] = useState(false);
  const [activeArtifact, setActiveArtifact] = useState<ArtifactPayload | null>(null);
  const [memoryExtractModalOpen, setMemoryExtractModalOpen] = useState(false);
  const [memoryRefreshKey, setMemoryRefreshKey] = useState(0);
  const {
    isSupported: ttsSupported,
    speakingMsgId,
    loadingId: ttsLoadingMsgId,
    activeEngine: ttsActiveEngine,
    lastError: ttsLastError,
    ttsProvider,
    modelsReady: ttsModelsReady,
    voice: ttsVoice,
    setVoice: setTTSVoice,
    rate: ttsRate,
    setRate: setTTSRate,
    voices: ttsVoices,
    refreshVoices,
    toggleSpeak,
    stop: stopSpeaking,
  } = useLocalTTS();

  const [copiedMsgId, setCopiedMsgId] = useState<string | null>(null);

  const textareaRef = useRef<HTMLTextAreaElement | null>(null);
  const copiedTimerRef = useRef<number | null>(null);

  const activeConversation = useMemo(
    () => conversations.find((c) => c.id === activeConvId) || null,
    [conversations, activeConvId]
  );

  const currentNotebookId = activeConversation?.notebookId ?? activeNotebookId;
  const currentNotebook = useMemo(
    () =>
      currentNotebookId != null
        ? notebooks.find((n) => n.id === currentNotebookId) || null
        : null,
    [notebooks, currentNotebookId]
  );
  const currentNotebookSources = useMemo(
    () =>
      currentNotebookId != null
        ? knowledgeSources.filter((s) => s.notebook_id === currentNotebookId)
        : [],
    [knowledgeSources, currentNotebookId]
  );

  const showToast = useCallback((message: string) => {
    showAppToast(message);
  }, []);

  const clearPendingImages = useCallback(() => {
    setPendingImages([]);
  }, []);

  const handleUploadImages = useCallback(
    async (files: File[]) => {
      if (files.length === 0) return;
      const remainingSlots = MAX_IMAGES_PER_MESSAGE - pendingImages.length;
      if (remainingSlots <= 0) {
        showToast(`Maximum ${MAX_IMAGES_PER_MESSAGE} images per message`);
        return;
      }
      const toProcess = files.slice(0, remainingSlots);
      if (files.length > remainingSlots) {
        showToast(`Only attaching the first ${remainingSlots} image(s) (max ${MAX_IMAGES_PER_MESSAGE})`);
      }
      setUploadingImages(true);
      try {
        for (const file of toProcess) {
          if (!ALLOWED_IMAGE_TYPES.has(file.type)) {
            showToast(`Unsupported image type (${file.name}). Use PNG, JPEG, WebP, or GIF.`);
            continue;
          }
          if (file.size > MAX_IMAGE_SIZE_BYTES) {
            showToast(`${file.name} exceeds the 5 MB image limit.`);
            continue;
          }
          try {
            const uploaded = await uploadImageFile(file);
            setPendingImages((prev) => {
              if (prev.length >= MAX_IMAGES_PER_MESSAGE) return prev;
              if (prev.some((img) => img.file_id === uploaded.file_id)) return prev;
              return [...prev, uploaded];
            });
          } catch (err) {
            showToast(`Image upload failed: ${(err as Error).message}`);
          }
        }
      } finally {
        setUploadingImages(false);
      }
    },
    [pendingImages.length, showToast]
  );

  const handleRemoveImage = useCallback((fileId: string) => {
    setPendingImages((prev) => prev.filter((img) => img.file_id !== fileId));
  }, []);

  const handleMemoryExtractedSaved = useCallback(() => {
    setMemoryRefreshKey((k) => k + 1);
    fetchMemoryStatus().then(setMemoryStatus).catch(() => {});
  }, []);

  const handleSaveResearchToNotebook = useCallback(
    async (payload: {
      title: string;
      content: string;
      notebook_id?: number | null;
      new_notebook_name?: string | null;
    }) => {
      try {
        const res = await saveResearchToNotebook(payload);
        showToast(`Saved report to Notebook '${res.notebook_name}'`);
        fetchNotebooks().then(setNotebooks).catch(() => {});
        fetchKnowledgeSources().then(setKnowledgeSources).catch(() => {});
      } catch (err) {
        showToast(
          err instanceof Error ? err.message : 'Failed to save report to Notebook'
        );
      }
    },
    [showToast]
  );

  const [activeResearchReport, setActiveResearchReport] = useState<ResearchReport | null>(null);
  const [activeLiveBrowser, setActiveLiveBrowser] = useState<BrowserLiveState | null>(null);
  const [isAgentBrowsing, setIsAgentBrowsing] = useState<boolean>(false);
  const prevConvIdRef = useRef<string | null>(activeConvId);
  const savedBrowserStatesRef = useRef<Map<string, ConversationBrowserState>>(new Map());

  // Scope right-side panes strictly to the active conversation and restore any persisted
  // Live Browser state (active URL, history stack, and open/closed state) when switching
  // chats or restarting OpenSolen.
  useEffect(() => {
    const prevId = prevConvIdRef.current;
    prevConvIdRef.current = activeConvId;
    const isTempPromotion =
      (prevId === null || prevId.startsWith('temp-')) && Boolean(activeConvId);
    if (prevId !== activeConvId && !isTempPromotion) {
      setActiveResearchReport(null);
      setActiveArtifact(null);
      setActiveLiveBrowser(null);
      setIsAgentBrowsing(false);
      if (isTauriDesktop()) {
        void setEmbeddedBrowserVisible(false).catch(() => {});
        void closeEmbeddedBrowser().catch(() => {});
      }
    }
    if (!activeConvId || activeConvId.startsWith('temp-')) return;
    if (typeof fetchConversationBrowserState !== 'function') return;
    const controller = new AbortController();
    let cancelled = false;
    void fetchConversationBrowserState(activeConvId, controller.signal)
      .then((saved) => {
        if (cancelled || !saved) return;
        savedBrowserStatesRef.current.set(activeConvId, saved);
        if (saved.is_open && saved.current_url) {
          setActiveArtifact(null);
          setActiveResearchReport(null);
          setIsAgentBrowsing(false);
          setActiveLiveBrowser((prev) =>
            prev && prev.conversation_id === activeConvId
              ? {
                  ...prev,
                  url: prev.url || saved.current_url,
                  title: prev.title || saved.current_title || 'Live Browser',
                  history: saved.history,
                  history_index: saved.history_index,
                  is_open: true,
                }
              : {
                  conversation_id: activeConvId,
                  active: true,
                  url: saved.current_url,
                  title: saved.current_title || 'Live Browser',
                  viewport_width: 1280,
                  viewport_height: 720,
                  control_mode: 'user',
                  status: 'idle',
                  agent_browsing: false,
                  status_text: '',
                  updated_at: saved.updated_at || new Date().toISOString(),
                  history: saved.history,
                  history_index: saved.history_index,
                  is_open: true,
                }
          );
        }
      })
      .catch(() => {
        // Ignore if backend is offline or conversation has no saved browser state
      });
    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [activeConvId]);

  const handleOpenResearchReport = useCallback((report: ResearchReport) => {
    setActiveArtifact(null);
    setActiveLiveBrowser(null);
    setIsAgentBrowsing(false);
    setActiveResearchReport(report);
  }, []);

  const handleResearchReportReady = useCallback((report: ResearchReport) => {
    if (typeof window !== 'undefined' && window.innerWidth >= 1024) {
      setActiveArtifact(null);
      setActiveLiveBrowser(null);
      setIsAgentBrowsing(false);
      setActiveResearchReport(report);
    }
  }, []);

  const handleBrowserStateUpdate = useCallback((state: BrowserLiveState) => {
    if (!state) return;
    const isIdle =
      state.status === 'idle' || state.agent_browsing === false;
    if (isIdle) {
      setIsAgentBrowsing(false);
      setActiveLiveBrowser((prev) =>
        prev
          ? {
              ...prev,
              ...state,
              control_mode: 'user',
              status: 'idle',
              agent_browsing: false,
              status_text: '',
              last_frame_b64: state.last_frame_b64 ?? prev.last_frame_b64,
            }
          : prev
      );
      return;
    }
    if (!state.active) return;
    setIsAgentBrowsing(true);
    setActiveArtifact(null);
    setActiveResearchReport(null);
    setActiveLiveBrowser((prev) =>
      prev && prev.conversation_id === state.conversation_id
        ? { ...prev, ...state, last_frame_b64: state.last_frame_b64 ?? prev.last_frame_b64 }
        : state
    );
  }, []);

  const handleOpenInSideBrowser = useCallback(
    (url: string, title?: string) => {
      const convId = activeConvId || 'standalone-browser';
      setActiveArtifact(null);
      setActiveResearchReport(null);
      setIsAgentBrowsing(false);
      setActiveLiveBrowser({
        conversation_id: convId,
        active: true,
        url,
        title: title || '',
        viewport_width: 1280,
        viewport_height: 720,
        control_mode: 'user',
        status: 'idle',
        agent_browsing: false,
        status_text: '',
        updated_at: new Date().toISOString(),
      });
      if (!isTauriDesktop()) {
        void sendBrowserInput({
          conversation_id: convId,
          action: 'navigate',
          url,
          standalone: true,
        })
          .then((res) => {
            if (res.state) {
              setActiveLiveBrowser({
                ...res.state,
                control_mode: 'user',
                status: 'idle',
                agent_browsing: false,
              });
            }
          })
          .catch((err) => {
            showToast(err instanceof Error ? err.message : 'Failed to open URL in side browser');
          });
      }
    },
    [activeConvId, showToast]
  );

  const {
    isGenerating,
    streamStatus,
    streamingConvId,
    pendingApproval,
    editingMsgId,
    editingMsgDraft,
    setEditingMsgDraft,
    handleStopGenerating,
    handleToolApprovalDecision,
    handleStartEditMessage,
    handleCancelEditMessage,
    handleSwitchBranch,
    handleSendMessage,
    handleRegenerate,
    handleSubmitEditMessage,
    handleContinueMessage,
    handleResumeStream,
    handleStartResearchPlan,
  } = useChatStream({
    activeConvId,
    activeConversation,
    activeNotebookId,
    selectedModelId,
    selectedAssistant,
    deepThink,
    agentMode,
    webSearch,
    deepResearch,
    incognito: incognitoMode,
    escalate,
    attachedSourceIds,
    knowledgeSources,
    clearAttachedSources: () => setAttachedSourceIds([]),
    searchAllDocs,
    pendingImages,
    clearPendingImages,
    input,
    setInput,
    setConversations,
    setActiveConvId,
    setNotebooks,
    setMemoryStatus,
    onResearchReportReady: handleResearchReportReady,
    onBrowserState: handleBrowserStateUpdate,
    onUserDisplayNameDetected: setUserDisplayName,
    showToast,
    browserOpen: Boolean(activeLiveBrowser),
    browserUrl: activeLiveBrowser?.url || '',
  });

  // Return browser cleanly to free user browsing whenever the agent turn finishes, errors, or is stopped
  const prevIsGeneratingRef = useRef<boolean>(isGenerating);
  useEffect(() => {
    const wasGenerating = prevIsGeneratingRef.current;
    prevIsGeneratingRef.current = isGenerating;
    if (wasGenerating && !isGenerating) {
      setIsAgentBrowsing(false);
      setActiveLiveBrowser((prev) =>
        prev
          ? {
              ...prev,
              control_mode: 'user',
              status: 'idle',
              agent_browsing: false,
              status_text: '',
            }
          : prev
      );
    }
  }, [isGenerating]);

  // Clean up timers on unmount
  useEffect(() => {
    return () => {
      if (copiedTimerRef.current !== null) window.clearTimeout(copiedTimerRef.current);
    };
  }, []);

  // Check authentication status on mount & listen for 401 session expiry.
  // In Tauri desktop mode, NEVER render AuthLockScreen: automatically re-run the silent
  // desktop IPC handshake with backoff (up to 30s) on unauthenticated responses or
  // opensolen-services-restarted events, falling back to a Retry Connection card.
  useEffect(() => {
    let cancelled = false;
    let unlistenServicesRestarted: (() => void) | null = null;

    const attemptDesktopAutoReauth = async (
      options?: { triggerRecovery?: boolean }
    ): Promise<boolean> => {
      if (!isTauriDesktop()) return false;
      if (desktopReauthInFlightRef.current) {
        return desktopReauthInFlightRef.current;
      }
      const run = (async () => {
        if (!cancelled) {
          setDesktopReconnectFailed(false);
          setDesktopReconnectError(null);
          setReconnectingDesktop(true);
        }
        let lastDiagnostic: string | null = null;

        if (options?.triggerRecovery) {
          try {
            const startupSnap = await getDesktopStartupStatus();
            const backendState = startupSnap?.backend?.state;
            const needsRespawn =
              !startupSnap ||
              !startupSnap.backend_ready ||
              backendState === 'failed' ||
              backendState === 'skipped' ||
              backendState === 'stopped' ||
              backendState === 'not_started';
            if (needsRespawn) {
              if (startupSnap?.error) {
                lastDiagnostic = `StartupStatus: ${backendState || 'failed'} (${startupSnap.error})`;
              }
              await retryDesktopServices();
            }
          } catch (err) {
            const detail = err instanceof Error ? err.message : String(err);
            lastDiagnostic = `retry_services failed: ${detail}`;
          }
        }

        const deadline = Date.now() + 30_000;
        let delayMs = 250;
        while (!cancelled && Date.now() < deadline) {
          try {
            const bootOk = await reinitDesktopBootstrap();
            const bootErr = getLastDesktopBootstrapError();
            if (bootErr) {
              lastDiagnostic = bootErr;
            }
            const status = await fetchAuthStatus();
            if (status.authenticated || !status.auth_enabled) {
              if (!cancelled) {
                setAuthStatus(status);
                setAuthChecked(true);
                setReconnectingDesktop(false);
                setDesktopReconnectFailed(false);
                setDesktopReconnectError(null);
                setAuthRevision((r) => r + 1);
              }
              return true;
            }
            if (!bootOk && !lastDiagnostic) {
              lastDiagnostic = 'auth/status returned authenticated: false';
            }
          } catch (err) {
            const bootErr = getLastDesktopBootstrapError();
            const detail = err instanceof Error ? err.message : String(err);
            lastDiagnostic = bootErr || detail || 'Backend unreachable';
          }
          const remaining = deadline - Date.now();
          if (remaining <= 0) break;
          await new Promise((resolve) => window.setTimeout(resolve, Math.min(delayMs, remaining)));
          delayMs = Math.min(delayMs + 250, 1000);
        }

        try {
          const finalSnap = await getDesktopStartupStatus();
          if (finalSnap && (!finalSnap.backend_ready || finalSnap.error || finalSnap.backend?.state === 'failed')) {
            const stateLabel = finalSnap.backend?.state || 'failed';
            const detail = finalSnap.error || finalSnap.backend?.detail || `port :${finalSnap.backend?.port ?? 8080} not ready`;
            lastDiagnostic = `StartupStatus: ${stateLabel} (${detail})`;
          }
        } catch {
          // Keep existing diagnostic
        }

        desktopReauthInFlightRef.current = null;
        if (!cancelled) {
          setReconnectingDesktop(false);
          setDesktopReconnectFailed(true);
          setDesktopReconnectError(lastDiagnostic || 'Backend unreachable');
          setAuthChecked(true);
        }
        return false;
      })();
      desktopReauthInFlightRef.current = run;
      try {
        return await run;
      } finally {
        if (desktopReauthInFlightRef.current === run) {
          desktopReauthInFlightRef.current = null;
        }
      }
    };
    retryDesktopReauthRef.current = attemptDesktopAutoReauth;

    if (isTauriDesktop()) {
      void listenDesktopServicesRestarted(() => {
        if (!cancelled) {
          void attemptDesktopAutoReauth();
        }
      }).then((unlisten) => {
        if (cancelled) {
          unlisten?.();
        } else {
          unlistenServicesRestarted = unlisten;
        }
      });
    }

    const checkAuth = async () => {
      try {
        if (isTauriDesktopRuntime()) {
          await initDesktopBootstrap();
        }
        const status = await fetchAuthStatus();
        if (isTauriDesktop() && status.auth_enabled && !status.authenticated) {
          const recovered = await attemptDesktopAutoReauth();
          if (recovered || cancelled) return;
          return;
        }
        if (!cancelled) {
          setAuthStatus(status);
          setAuthChecked(true);
        }
      } catch {
        if (isTauriDesktop()) {
          const recovered = await attemptDesktopAutoReauth();
          if (recovered || cancelled) return;
          return;
        }
        if (!cancelled) {
          setAuthStatus({
            auth_enabled: false,
            authenticated: true,
            localhost_bypass: false,
          });
          setAuthChecked(true);
        }
      }
    };
    void checkAuth();

    const unsubscribe = onAuthUnauthorized(() => {
      if (isTauriDesktop()) {
        void attemptDesktopAutoReauth();
        return;
      }
      setMobileDrawerOpen(false);
      setAuthStatus({
        auth_enabled: true,
        authenticated: false,
        localhost_bypass: false,
      });
    });
    return () => {
      cancelled = true;
      retryDesktopReauthRef.current = null;
      unlistenServicesRestarted?.();
      unsubscribe();
    };
  }, []);

  const isDesktopRuntime = isTauriDesktop();
  const isLocked = Boolean(
    !isDesktopRuntime &&
      authChecked &&
      !reconnectingDesktop &&
      authStatus?.auth_enabled &&
      !authStatus.authenticated
  );

  const handleAuthUnlocked = useCallback(() => {
    setAuthStatus({
      auth_enabled: true,
      authenticated: true,
      localhost_bypass: false,
    });
    setAuthRevision((r) => r + 1);
  }, []);

  const handleLogout = useCallback(async () => {
    try {
      await logoutSession();
    } catch {
      // Proceed to lock UI even if network fails
    }
    setMobileDrawerOpen(false);
    setConversations([]);
    setActiveConvId(null);
    setActiveArtifact(null);
    setAuthStatus({
      auth_enabled: true,
      authenticated: false,
      localhost_bypass: false,
    });
  }, []);

  const refreshModels = useCallback(async (refresh = false) => {
    try {
      const modelResp = await fetchModels(refresh);
      setModels(
        modelResp.models.length > 0
          ? modelResp.models
          : [{ id: 'auto', owned_by: 'Model Router' }]
      );
      setSelectedModelId((prev) => {
        if (prev && prev !== 'auto') return prev;
        return modelResp.default || 'auto';
      });
      setRouterOnline(modelResp.online);
    } catch {
      setRouterOnline(false);
    }
  }, []);

  const handleModelsRefresh = useCallback(() => refreshModels(true), [refreshModels]);

  const handleTerminalStatusChange = useCallback((st: TerminalIsolationStatus) => {
    setTerminalStatus(st);
    if (!st.recovery_required) setDismissedTerminalRecovery(false);
  }, []);

  // Subscribe to out-of-band /api/events SSE stream for async title_updated notifications
  useEffect(() => {
    if (!authChecked || isLocked || reconnectingDesktop || desktopReconnectFailed) return;
    if (typeof EventSource === 'undefined') return;
    let es: EventSource | null = null;
    try {
      es = new EventSource(resolveApiUrl('/api/events'));
      es.addEventListener('title_updated', (ev) => {
        try {
          const data = JSON.parse((ev as MessageEvent).data || '{}');
          const cid = typeof data?.conversation_id === 'string' ? data.conversation_id : '';
          const nextTitle = typeof data?.title === 'string' ? data.title.trim() : '';
          if (!cid || !nextTitle) return;
          setConversations((prev) =>
            prev.map((c) => (c.id === cid ? { ...c, title: nextTitle } : c))
          );
        } catch {
          // ignore malformed SSE payload
        }
      });
    } catch {
      // Non-fatal in test/offline environments
    }
    return () => {
      es?.close();
    };
  }, [authChecked, isLocked, reconnectingDesktop, desktopReconnectFailed]);

  // Load initial data once authenticated
  useEffect(() => {
    if (!authChecked || isLocked || reconnectingDesktop || desktopReconnectFailed) return;
    let cancelled = false;
    const loadInitial = async () => {
      await refreshModels(false);
      if (cancelled) return;

      try {
        const [list, liveStreamIds] = await Promise.all([
          fetchConversations(),
          fetchActiveStreamIds(),
        ]);
        if (!cancelled) {
          const mappedList = list.map(mapSummary);
          setConversations((prev) => {
            const prevById = new Map(prev.map((c) => [c.id, c]));
            return mappedList.map((incoming) => {
              const existing = prevById.get(incoming.id);
              if (!existing) return incoming;
              return {
                ...incoming,
                title: mergeConversationTitle(existing.title, incoming.title),
                messages: existing.loaded ? existing.messages : incoming.messages,
                loaded: existing.loaded || incoming.loaded,
              };
            });
          });
          setActiveStreamIds(liveStreamIds);

          // Restore active conversation from URL (?chat=<id>) or sessionStorage on Ctrl+R refresh.
          // sessionStorage starts empty on fresh app launch so OpenSolen always opens on New Chat.
          let persistedId: string | null = null;
          try {
            window.localStorage.removeItem('opensolen.active_conversation_id');
            const urlParams = new URLSearchParams(window.location.search);
            persistedId =
              urlParams.get('chat') ||
              window.sessionStorage.getItem('opensolen.active_conversation_id');
          } catch {
            persistedId = null;
          }
          hasRestoredInitialConvRef.current = true;
          if (persistedId && mappedList.some((c) => c.id === persistedId)) {
            setActiveConvId(persistedId);
            setInput(getDraftForConversation(persistedId));
            fetchConversation(persistedId, { limit: 50 })
              .then((detail) => {
                if (cancelled) return;
                if (detail.assistant) setSelectedAssistant(detail.assistant);
                setActiveNotebookId(detail.notebook_id ?? null);
                setConversations((prev) =>
                  prev.map((c) =>
                    c.id === persistedId
                      ? {
                          ...c,
                          title: mergeConversationTitle(c.title, detail.title),
                          assistant: detail.assistant || c.assistant,
                          notebookId: detail.notebook_id ?? c.notebookId,
                          messages: mapBackendMessages(detail.messages || []),
                          loaded: true,
                          hasMoreMessages: Boolean(detail.has_more),
                          nextBeforeId: detail.next_before_id ?? null,
                        }
                      : c
                  )
                );
                if (liveStreamIds.includes(persistedId)) {
                  void handleResumeStream(persistedId);
                }
              })
              .catch(() => {});
          }
        }
      } catch {
        if (!cancelled) showToast(`Could not connect to ${BRAND.display_name} backend`);
      }

      fetchAssistants()
        .then((loaded) => {
          if (!cancelled && loaded.length > 0) setAssistants(loaded);
        })
        .catch(() => {});
      fetchMemoryStatus()
        .then((s) => {
          if (!cancelled) setMemoryStatus(s);
        })
        .catch(() => {});
      fetchKnowledgeSources()
        .then((docs) => {
          if (!cancelled) setKnowledgeSources(docs);
        })
        .catch(() => {});
      fetchToolServers()
        .then((servers) => {
          if (!cancelled) setToolServers(servers);
        })
        .catch(() => {});
      fetchNotebooks()
        .then((nbs) => {
          if (!cancelled) setNotebooks(nbs);
        })
        .catch(() => {});
      fetchRetentionStatus()
        .then((ret) => {
          if (!cancelled && typeof ret.ttl_days === 'number') setTtlDays(ret.ttl_days);
        })
        .catch(() => {});
      Promise.all([fetchTasks(), fetchTaskPendingApprovals()])
        .then(([loadedTasks, loadedApprovals]) => {
          if (!cancelled) {
            setTasks(loadedTasks);
            setTaskPendingApprovals(loadedApprovals);
          }
        })
        .catch(() => {});

      // M4.2: Check onboarding status, optional packs, personas & terminal isolation
      getOnboardingStatus()
        .then((ob) => {
          if (!cancelled && ob && ob.completed === false) {
            setWizardOpen(true);
          }
        })
        .catch(() => {});
      listPacks()
        .then((res) => {
          if (!cancelled && Array.isArray(res?.packs)) setPacks(res.packs);
        })
        .catch(() => {});
      listPersonas()
        .then((list) => {
          if (!cancelled && Array.isArray(list)) setPersonas(list);
        })
        .catch(() => {});
      fetchTerminalStatus()
        .then((st) => {
          if (!cancelled && st) setTerminalStatus(st);
        })
        .catch(() => {});
      getSettings()
        .then((cfg) => {
          if (cancelled || !cfg?.general) return;
          if (typeof cfg.general.simplify_chat_controls === 'boolean') {
            setSimplifyChatControls(cfg.general.simplify_chat_controls);
          }
          const liveName = String(
            cfg.general.user_display_name ?? cfg.user_display_name ?? ''
          ).trim();
          setUserDisplayName(liveName);
          const liveDir = (cfg.general.workspace_dir || '').trim();
          const backendRecent = Array.isArray(cfg.general.recent_workspace_folders)
            ? cfg.general.recent_workspace_folders
            : [];
          if (liveDir) setWorkspaceDir(liveDir);
          setRecentWorkspaceFolders((prev) => {
            const merged = mergeRecentWorkspaceFolders([...backendRecent, ...prev], liveDir);
            saveStoredRecentFolders(merged);
            return merged;
          });
        })
        .catch(() => {});
    };
    void loadInitial();
    return () => {
      cancelled = true;
    };
  }, [authChecked, isLocked, reconnectingDesktop, desktopReconnectFailed, authRevision, showToast]);

  // Poll packs only while 1+ pack has an active background download
  const hasActivePackDownload = useMemo(
    () =>
      packs.some((p) =>
        ['queued', 'downloading', 'verifying', 'extracting'].includes(p.status)
      ),
    [packs]
  );

  useEffect(() => {
    if (!hasActivePackDownload) return;
    const timer = window.setInterval(() => {
      listPacks()
        .then((res) => {
          if (Array.isArray(res?.packs)) setPacks(res.packs);
        })
        .catch(() => {});
    }, 2500);
    return () => window.clearInterval(timer);
  }, [hasActivePackDownload]);

  // Automatically re-fetch /api/tts/voices when a voice pack finishes installing or is uninstalled
  const prevInstalledVoicePacksRef = useRef<string | null>(null);
  useEffect(() => {
    const installedVoiceIds = packs
      .filter((p) => (p.category === 'voice' || p.id.startsWith('voice-')) && (p.installed || p.status === 'installed'))
      .map((p) => p.id)
      .sort()
      .join(',');
    if (prevInstalledVoicePacksRef.current === null) {
      prevInstalledVoicePacksRef.current = installedVoiceIds;
      return;
    }
    if (prevInstalledVoicePacksRef.current !== installedVoiceIds) {
      prevInstalledVoicePacksRef.current = installedVoiceIds;
      void refreshVoices();
      if (installedVoiceIds) {
        setDegradationBanner((prev) => (prev?.kind === 'tts_browser_fallback' ? null : prev));
      }
    }
  }, [packs, refreshVoices]);

  const handleReprobeTerminal = useCallback(async () => {
    setReprobingTerminal(true);
    try {
      const st = await fetchTerminalStatus(true);
      setTerminalStatus(st);
      if (!st.recovery_required) {
        setDismissedTerminalRecovery(false);
        showToast(`Terminal isolation ready (${st.effective_mode}).`);
      }
    } catch {
      showToast('Could not re-check terminal isolation status.');
    } finally {
      setReprobingTerminal(false);
    }
  }, [showToast]);

  const handleSwitchTerminalToAuto = useCallback(async () => {
    try {
      await patchSettings({ connectors: { terminal_isolation_mode: 'auto' } });
      const st = await fetchTerminalStatus(true);
      setTerminalStatus(st);
      setDismissedTerminalRecovery(false);
      showToast('Switched Terminal Isolation mode to Auto.');
    } catch (err) {
      showToast(err instanceof Error ? err.message : 'Failed to switch terminal mode.');
    }
  }, [showToast]);

  // Sync explicit RTL/LTR preference to document root
  useEffect(() => {
    if (rtlMode === 'ltr' || rtlMode === 'rtl') {
      document.documentElement.dir = rtlMode;
    } else {
      document.documentElement.removeAttribute('dir');
    }
  }, [rtlMode]);

  // Show soft fallback banner (or real runtime error when a voice pack IS installed)
  useEffect(() => {
    if (ttsActiveEngine === 'browser' && speakingMsgId) {
      const hasInstalledVoicePack = Boolean(ttsModelsReady?.kokoro || ttsModelsReady?.piper_fa);
      if (hasInstalledVoicePack) {
        setDegradationBanner({
          kind: 'tts_runtime_error',
          packInstalled: true,
          detail: ttsLastError || 'An installed offline neural voice pack failed during synthesis — temporarily using browser speech.',
        });
      } else {
        setDegradationBanner({ kind: 'tts_browser_fallback', packInstalled: false });
      }
    }
  }, [ttsActiveEngine, speakingMsgId, ttsModelsReady, ttsLastError]);

  // Report active SSE stream & TTS playback transitions to Tauri power manager
  // so WebView2 TrySuspend() never interrupts live streams or spoken audio.
  useEffect(() => {
    void syncDesktopActiveWork(isGenerating ? 1 : 0, Boolean(speakingMsgId || ttsLoadingMsgId));
  }, [isGenerating, speakingMsgId, ttsLoadingMsgId]);

  // Decoupled streaming screen-reader milestone announcements (SPEC_03 §4)
  const prevGeneratingRef = useRef(false);
  const prevApprovalIdRef = useRef<string | null>(null);
  const prevRunningToolRef = useRef<string | null>(null);

  useEffect(() => {
    const wasGenerating = prevGeneratingRef.current;
    if (!wasGenerating && isGenerating) {
      setPoliteAnnouncement('Generating response…');
    } else if (wasGenerating && !isGenerating) {
      setPoliteAnnouncement('Response complete. Press Alt+L to jump to the latest reply.');
    }
    prevGeneratingRef.current = isGenerating;
  }, [isGenerating]);

  useEffect(() => {
    const currentId = pendingApproval?.approval_id ?? null;
    if (currentId && currentId !== prevApprovalIdRef.current) {
      setAssertiveAnnouncement('Action approval required. Press Alt+A to review.');
    } else if (!currentId && prevApprovalIdRef.current) {
      setAssertiveAnnouncement('');
    }
    prevApprovalIdRef.current = currentId;
  }, [pendingApproval]);

  useEffect(() => {
    const msgs = activeConversation?.messages ?? [];
    const lastMsg = msgs.length > 0 ? msgs[msgs.length - 1] : null;
    const runningTool = lastMsg?.toolActivities?.find((t) => t.status === 'running');
    const toolKey = runningTool ? `${runningTool.id}:${runningTool.name}` : null;
    if (toolKey && toolKey !== prevRunningToolRef.current) {
      setPoliteAnnouncement(`Running tool: ${runningTool?.name ?? 'tool'}…`);
    }
    prevRunningToolRef.current = toolKey;
  }, [activeConversation]);

  // Persist sticky composer preferences
  const handleSelectModel = useCallback((modelId: string) => {
    setSelectedModelId(modelId);
    saveStickyComposerPrefs({ selectedModelId: modelId });
  }, []);

  const handleToggleWebSearch = useCallback(() => {
    setWebSearch((prev) => {
      const next = !prev;
      saveStickyComposerPrefs({ webSearch: next });
      return next;
    });
  }, []);

  const handleToggleDeepResearch = useCallback(() => {
    setDeepResearch((prev) => !prev);
  }, []);

  const handleChangeComposerMode = useCallback((nextMode: ComposerSurfaceMode) => {
    setComposerMode(nextMode);
    if (nextMode === 'task') {
      setAgentMode(true);
      setDeepResearch(false);
    } else {
      setAgentMode(false);
    }
  }, []);

  // Persist unsent composer drafts per conversation ID
  const handleInputChange = useCallback(
    (nextVal: string) => {
      setInput(nextVal);
      saveDraftForConversation(activeConvId, nextVal);
    },
    [activeConvId]
  );

  // Safe universal composer auto-focus on New Chat & conversation switch
  const hasOpenOverlay =
    wizardOpen ||
    settingsOpen ||
    shortcutsModalOpen ||
    commandPaletteOpen ||
    memoryExtractModalOpen ||
    memoryDrawerOpen ||
    knowledgeDrawerOpen ||
    connectorsDrawerOpen ||
    tasksDrawerOpen ||
    notebookModalOpen ||
    mobileDrawerOpen;

  const [hasDomPopoverOverlay, setHasDomPopoverOverlay] = useState(false);
  const embeddedBrowserObscured = hasOpenOverlay || hasDomPopoverOverlay;

  // Always hide/close the native child WebView2 on page reload (Ctrl+R) or unload.
  useEffect(() => {
    if (!isTauriDesktop()) return;
    const handleBeforeUnload = () => {
      void closeEmbeddedBrowser().catch(() => {});
    };
    window.addEventListener('beforeunload', handleBeforeUnload);
    return () => window.removeEventListener('beforeunload', handleBeforeUnload);
  }, []);

  // Native child WebView2 renders above HTML overlays: hide whenever any modal, drawer,
  // or dropdown/popover menu (Export/Model/Applied Memories/etc.) opens, and restore cleanly when closed.
  useEffect(() => {
    if (!activeLiveBrowser || !isTauriDesktop()) {
      setHasDomPopoverOverlay(false);
      return;
    }
    const POPOVER_SELECTOR =
      '[role="dialog"][data-open], [role="alertdialog"][data-open], [role="menu"][data-open], [role="listbox"][data-open], [data-radix-popper-content-wrapper], [data-native-overlay="true"]';
    const checkDomOverlays = () => {
      setHasDomPopoverOverlay(Boolean(document.querySelector(POPOVER_SELECTOR)));
    };
    checkDomOverlays();
    const observer = new MutationObserver(checkDomOverlays);
    observer.observe(document.body, {
      childList: true,
      subtree: true,
      attributes: true,
      attributeFilter: ['data-open', 'aria-expanded', 'data-native-overlay'],
    });
    return () => observer.disconnect();
  }, [activeLiveBrowser]);

  useEffect(() => {
    if (!isTauriDesktop()) return;
    if (!activeLiveBrowser) {
      void setEmbeddedBrowserVisible(false).catch(() => {});
    }
  }, [activeLiveBrowser]);

  const focusComposerIfSafe = useCallback(() => {
    if (
      canAutoFocusComposer({
        hasOpenOverlay,
        hasPendingApproval: Boolean(pendingApproval),
        composerElement: textareaRef.current,
      })
    ) {
      textareaRef.current?.focus();
    }
  }, [hasOpenOverlay, pendingApproval]);

  // Persist activeConvId to sessionStorage and URL (?chat=<id>) for Ctrl+R refresh resilience
  // while ensuring a fresh app launch always starts on a clean New Chat screen.
  // Guarded by hasRestoredInitialConvRef so initial mount (activeConvId === null)
  // NEVER wipes the saved conversation ID before loadInitial() restores it.
  useEffect(() => {
    try {
      if (activeConvId && !activeConvId.startsWith('temp-')) {
        window.sessionStorage.setItem('opensolen.active_conversation_id', activeConvId);
        window.localStorage.removeItem('opensolen.active_conversation_id');
        const url = new URL(window.location.href);
        if (url.searchParams.get('chat') !== activeConvId) {
          url.searchParams.set('chat', activeConvId);
          window.history.replaceState(null, '', `${url.pathname}${url.search}${url.hash}`);
        }
      } else if (activeConvId === null && hasRestoredInitialConvRef.current) {
        window.localStorage.removeItem('opensolen.active_conversation_id');
        window.sessionStorage.removeItem('opensolen.active_conversation_id');
        const url = new URL(window.location.href);
        if (url.searchParams.has('chat')) {
          url.searchParams.delete('chat');
          window.history.replaceState(null, '', `${url.pathname}${url.search}${url.hash}`);
        }
      }
    } catch {
      // Ignore storage/history restrictions
    }
  }, [activeConvId]);

  // Keep sidebar activeStreamIds synced with local streamingConvId
  useEffect(() => {
    if (streamingConvId) {
      setActiveStreamIds((prev) =>
        prev.includes(streamingConvId) ? prev : [...prev, streamingConvId]
      );
    } else {
      void fetchActiveStreamIds().then(setActiveStreamIds).catch(() => {});
    }
  }, [streamingConvId]);

  useEffect(() => {
    if (!authChecked || isLocked || showDashboard) return;
    const timer = window.setTimeout(() => focusComposerIfSafe(), 40);
    return () => window.clearTimeout(timer);
  }, [activeConvId, authChecked, isLocked, showDashboard, focusComposerIfSafe]);

  // Auto-resize composer textarea
  useEffect(() => {
    const el = textareaRef.current;
    if (!el) return;
    el.style.height = 'auto';
    el.style.height = `${Math.min(el.scrollHeight, 180)}px`;
  }, [input]);

  const handleSelectConversation = useCallback(
    async (convId: string, targetMessageId?: number) => {
      stopSpeaking();
      if (convId !== activeConvId) {
        setActiveResearchReport(null);
        setActiveArtifact(null);
        setActiveLiveBrowser(null);
      }
      setShowDashboard(false);
      setActiveConvId(convId);
      setInput(getDraftForConversation(convId));
      setMobileDrawerOpen(false);

      const existing = conversations.find((c) => c.id === convId);
      if (existing?.assistant) {
        setSelectedAssistant(existing.assistant);
      }
      if (existing?.notebookId !== undefined) {
        setActiveNotebookId(existing.notebookId ?? null);
      }
      const isTaskConv = Boolean(existing?.title?.startsWith('[Task]'));
      if (existing?.loaded && !isTaskConv && targetMessageId == null) {
        void handleResumeStream(convId);
        return;
      }

      try {
        if (targetMessageId != null) {
          await selectConversationBranch(convId, targetMessageId).catch(() => {});
        }
        const detail = await fetchConversation(
          convId,
          targetMessageId != null ? undefined : { limit: 50 }
        );
        if (detail.assistant) setSelectedAssistant(detail.assistant);
        setActiveNotebookId(detail.notebook_id ?? null);
        setConversations((prev) => {
          const has = prev.some((c) => c.id === convId);
          if (!has) {
            return [
              {
                ...mapSummary(detail),
                messages: mapBackendMessages(detail.messages || []),
                loaded: true,
                hasMoreMessages: Boolean(detail.has_more),
                nextBeforeId: detail.next_before_id ?? null,
              },
              ...prev,
            ];
          }
          return prev.map((c) =>
            c.id === convId
              ? {
                  ...c,
                  title: mergeConversationTitle(c.title, detail.title),
                  assistant: detail.assistant || c.assistant,
                  notebookId: detail.notebook_id ?? c.notebookId,
                  messages: mapBackendMessages(detail.messages || []),
                  loaded: true,
                  hasMoreMessages: Boolean(detail.has_more),
                  nextBeforeId: detail.next_before_id ?? null,
                }
              : c
          );
        });
        void handleResumeStream(convId);
      } catch {
        showToast('Failed to load conversation history');
      }
    },
    [activeConvId, conversations, handleResumeStream, showToast, stopSpeaking]
  );

  const handleLoadEarlierMessages = useCallback(async () => {
    if (
      !activeConversation ||
      !activeConversation.hasMoreMessages ||
      activeConversation.nextBeforeId == null ||
      loadingMoreMessages
    ) {
      return;
    }
    setLoadingMoreMessages(true);
    try {
      const page = await fetchConversationMessagesPage(activeConversation.id, {
        beforeId: activeConversation.nextBeforeId,
        limit: 50,
      });
      const older = mapBackendMessages(page.messages || []);
      setConversations((prev) =>
        prev.map((c) =>
          c.id === activeConversation.id
            ? {
                ...c,
                messages: [...older, ...c.messages],
                hasMoreMessages: Boolean(page.has_more),
                nextBeforeId: page.next_before_id ?? null,
              }
            : c
        )
      );
    } catch {
      showToast('Failed to load earlier messages');
    } finally {
      setLoadingMoreMessages(false);
    }
  }, [activeConversation, loadingMoreMessages, showToast]);

  const handleNewChat = useCallback(() => {
    if (isGenerating) void handleStopGenerating();
    stopSpeaking();
    setActiveResearchReport(null);
    setActiveArtifact(null);
    setActiveLiveBrowser(null);
    setShowDashboard(false);
    setActiveConvId(null);
    setGreetingIndex((prev) => prev + 1);
    setInput(getDraftForConversation(null));
    setAttachedSourceIds([]);
    setPendingImages([]);
    setMobileDrawerOpen(false);
    window.setTimeout(() => focusComposerIfSafe(), 50);
  }, [focusComposerIfSafe, handleStopGenerating, isGenerating, stopSpeaking]);

  const handleOpenDashboard = useCallback(() => {
    if (isGenerating) void handleStopGenerating();
    stopSpeaking();
    setActiveResearchReport(null);
    setActiveArtifact(null);
    setActiveLiveBrowser(null);
    setShowDashboard(true);
    setActiveConvId(null);
    setActiveNotebookId(null);
    setMobileDrawerOpen(false);
  }, [handleStopGenerating, isGenerating, stopSpeaking]);

  const handleStartAgentMode = useCallback(() => {
    setAgentMode(true);
    setDeepResearch(false);
    setTimeout(() => textareaRef.current?.focus(), 50);
  }, []);

  const handleStartDeepResearch = useCallback(() => {
    setDeepResearch(true);
    setAgentMode(false);
    setTimeout(() => textareaRef.current?.focus(), 50);
  }, []);

  const executeDeleteChat = useCallback(
    async (convId: string, deleteDerivedMemories: boolean) => {
      if (isGenerating && streamingConvId === convId) {
        await handleStopGenerating();
      }
      try {
        await deleteConversation(convId, { deleteDerivedMemories });
        setConversations((prev) => prev.filter((c) => c.id !== convId));
        if (activeConvId === convId) setActiveConvId(null);
        showToast(
          deleteDerivedMemories
            ? 'Conversation and derived memories deleted'
            : 'Conversation deleted'
        );
      } catch {
        showToast('Failed to delete conversation');
      }
    },
    [activeConvId, handleStopGenerating, isGenerating, showToast, streamingConvId]
  );

  const handleDeleteChat = useCallback(
    async (e: React.MouseEvent, convId: string) => {
      e.stopPropagation();
      await executeDeleteChat(convId, false);
    },
    [executeDeleteChat]
  );

  const handleForgetMemory = useCallback(
    async (id: string, kind: 'fact' | 'directive') => {
      try {
        if (kind === 'directive') {
          await deletePersonalDirective(id);
        } else {
          await deletePersonalFact(id);
        }
        setConversations((prev) =>
          prev.map((c) => ({
            ...c,
            messages: c.messages.map((m) => ({
              ...m,
              appliedMemories: m.appliedMemories?.filter((item) => item.id !== id),
              capturedMemories: m.capturedMemories
                ? {
                    ...m.capturedMemories,
                    captured_facts: m.capturedMemories.captured_facts.filter((f) => f.id !== id),
                    pending_directives: m.capturedMemories.pending_directives.filter((d) => d.id !== id),
                  }
                : m.capturedMemories,
            })),
          }))
        );
        showToast('Memory forgotten');
      } catch {
        showToast('Failed to forget memory');
      }
    },
    [showToast]
  );

  const handleSuppressMemory = useCallback(
    async (memoryId: string) => {
      if (!activeConvId) return;
      try {
        await suppressMemoryForConversation(activeConvId, memoryId);
        setConversations((prev) =>
          prev.map((c) =>
            c.id === activeConvId
              ? {
                  ...c,
                  messages: c.messages.map((m) => ({
                    ...m,
                    appliedMemories: m.appliedMemories?.filter((item) => item.id !== memoryId),
                  })),
                }
              : c
          )
        );
        showToast('Muted for this conversation');
      } catch {
        showToast('Failed to mute memory');
      }
    },
    [activeConvId, showToast]
  );

  const handleApproveDirectiveInline = useCallback(
    async (directiveId: string) => {
      try {
        await approvePersonalDirective(directiveId);
        setConversations((prev) =>
          prev.map((c) => ({
            ...c,
            messages: c.messages.map((m) =>
              m.capturedMemories
                ? {
                    ...m,
                    capturedMemories: {
                      ...m.capturedMemories,
                      pending_directives: m.capturedMemories.pending_directives.filter(
                        (d) => d.id !== directiveId
                      ),
                    },
                  }
                : m
            ),
          }))
        );
        showToast('Style directive approved');
      } catch {
        showToast('Failed to approve style directive');
      }
    },
    [showToast]
  );

  const handleDismissDirectiveInline = useCallback(
    async (directiveId: string) => {
      try {
        await dismissPersonalDirective(directiveId);
        setConversations((prev) =>
          prev.map((c) => ({
            ...c,
            messages: c.messages.map((m) =>
              m.capturedMemories
                ? {
                    ...m,
                    capturedMemories: {
                      ...m.capturedMemories,
                      pending_directives: m.capturedMemories.pending_directives.filter(
                        (d) => d.id !== directiveId
                      ),
                    },
                  }
                : m
            ),
          }))
        );
        showToast('Style suggestion dismissed');
      } catch {
        showToast('Failed to dismiss suggestion');
      }
    },
    [showToast]
  );

  const handleRenameConversation = useCallback(
    async (convId: string, trimmed: string) => {
      try {
        const updated = await renameConversation(convId, trimmed);
        setConversations((prev) =>
          prev.map((c) => (c.id === convId ? { ...c, title: updated.title } : c))
        );
        showToast('Conversation renamed');
      } catch {
        showToast('Failed to rename conversation');
      }
    },
    [showToast]
  );

  const triggerBackendDownload = useCallback(
    (url: string, label: string) => {
      const a = document.createElement('a');
      a.href = url;
      a.rel = 'noopener noreferrer';
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      showToast(label);
    },
    [showToast]
  );

  const handleExportChat = useCallback(
    (format: 'md' | 'pdf') => {
      if (!activeConversation || activeConversation.id.startsWith('temp-')) {
        showToast('Start a conversation to export');
        return;
      }
      if (format === 'pdf') {
        showToast('Preparing PDF export...');
        void (async () => {
          try {
            const { html, filename } = await fetchConversationExportHtml(activeConversation.id);
            const res = await exportHtmlToDesktopPdf(html, filename);
            showToast(res.message);
          } catch (err) {
            showToast(err instanceof Error ? err.message : 'PDF export failed');
          }
        })();
        return;
      }
      triggerBackendDownload(
        getConversationExportUrl(activeConversation.id, format),
        `Exporting chat as ${format.toUpperCase()}...`
      );
    },
    [activeConversation, showToast, triggerBackendDownload]
  );

  const handleExportNotebook = useCallback(
    (notebookId: number, format: 'md' | 'pdf') => {
      if (format === 'pdf') {
        showToast('Preparing notebook PDF export...');
        void (async () => {
          try {
            const { html, filename } = await fetchNotebookExportHtml(notebookId);
            const res = await exportHtmlToDesktopPdf(html, filename);
            showToast(res.message);
          } catch (err) {
            showToast(err instanceof Error ? err.message : 'Notebook PDF export failed');
          }
        })();
        return;
      }
      triggerBackendDownload(
        getNotebookExportUrl(notebookId, format),
        `Exporting notebook as ${format.toUpperCase()}...`
      );
    },
    [showToast, triggerBackendDownload]
  );

  const handleFeedback = useCallback(
    (msgId: string, type: 'up' | 'down') => {
      if (!activeConvId) return;
      setConversations((prev) =>
        prev.map((c) =>
          c.id === activeConvId
            ? {
                ...c,
                messages: c.messages.map((m) =>
                  m.id === msgId
                    ? { ...m, feedback: m.feedback === type ? null : type }
                    : m
                ),
              }
            : c
        )
      );
    },
    [activeConvId]
  );

  const handleCopyMessage = useCallback(
    (msgId: string, content: string) => {
      void (async () => {
        const ok = await copyTextToClipboard(content);
        if (!ok) {
          showToast('Copy failed');
          return;
        }
        setCopiedMsgId(msgId);
        if (copiedTimerRef.current !== null) window.clearTimeout(copiedTimerRef.current);
        copiedTimerRef.current = window.setTimeout(() => {
          setCopiedMsgId(null);
          copiedTimerRef.current = null;
        }, 1800);
        showToast('Copied to clipboard');
      })();
    },
    [showToast]
  );

  // Refresh & Drawer handlers
  const refreshKnowledgeSources = useCallback(async () => {
    try {
      setKnowledgeSources(await fetchKnowledgeSources());
    } catch {
      // Non-blocking
    }
  }, []);

  const refreshNotebooks = useCallback(async () => {
    try {
      setNotebooks(await fetchNotebooks());
    } catch {
      // Non-blocking
    }
  }, []);

  const refreshToolServers = useCallback(async () => {
    setLoadingToolServers(true);
    try {
      const servers = await fetchToolServers();
      setToolServers(servers);
      if (servers.some((s) => s.id === 'memory')) {
        fetchMemoryStatus().then(setMemoryStatus).catch(() => {});
      }
    } catch {
      // Non-blocking
    } finally {
      setLoadingToolServers(false);
    }
  }, []);

  const handleSelectWorkspaceFolder = useCallback(
    async (nextPath: string) => {
      const trimmed = nextPath.trim();
      if (!trimmed) return;
      setSavingWorkspaceFolder(true);
      try {
        const res = await patchSettings({ general: { workspace_dir: trimmed } });
        const resolvedDir = (res.settings?.general?.workspace_dir || trimmed).trim();
        const backendRecent = Array.isArray(res.settings?.general?.recent_workspace_folders)
          ? res.settings.general.recent_workspace_folders
          : [];
        setWorkspaceDir(resolvedDir);
        setRecentWorkspaceFolders((prev) => {
          const merged = mergeRecentWorkspaceFolders([...backendRecent, ...prev], resolvedDir);
          saveStoredRecentFolders(merged);
          return merged;
        });
        await refreshToolServers();
        const folderName = resolvedDir.replace(/[\\/]+$/, '').split(/[\\/]/).pop() || resolvedDir;
        showToast(`Workspace folder set to ${folderName}`);
      } catch (err) {
        showToast(err instanceof Error ? err.message : 'Failed to update workspace folder');
      } finally {
        setSavingWorkspaceFolder(false);
      }
    },
    [refreshToolServers, showToast]
  );

  const handlePickNativeWorkspaceFolder = useCallback(async (): Promise<boolean> => {
    if (!isTauriDesktopRuntime()) {
      return false;
    }
    const selected = await pickDesktopWorkspaceFolder();
    if (selected) {
      await handleSelectWorkspaceFolder(selected);
    }
    return true;
  }, [handleSelectWorkspaceFolder]);

  const handleToggleToolServer = useCallback(
    async (serverId: string, enabled: boolean) => {
      try {
        const updated = await toggleToolServer(serverId, enabled);
        setToolServers((prev) => prev.map((s) => (s.id === serverId ? updated : s)));
        if (serverId === 'memory') {
          fetchMemoryStatus().then(setMemoryStatus).catch(() => {});
        }
        showToast(
          enabled
            ? updated.connected
              ? `${updated.label || serverId} connected`
              : `${updated.label || serverId} enabled (offline)`
            : `${updated.label || serverId} disabled`
        );
      } catch (err) {
        showToast(err instanceof Error ? err.message : 'Failed to toggle connector');
      }
    },
    [showToast]
  );

  const handleReconnectToolServer = useCallback(
    async (serverId: string) => {
      try {
        const updated = await reconnectToolServer(serverId);
        setToolServers((prev) => prev.map((s) => (s.id === serverId ? updated : s)));
        if (serverId === 'memory') {
          fetchMemoryStatus().then(setMemoryStatus).catch(() => {});
        }
        showToast(
          updated.connected
            ? `${updated.label || serverId} reconnected`
            : `${updated.label || serverId} still offline`
        );
      } catch (err) {
        showToast(err instanceof Error ? err.message : 'Failed to reconnect server');
      }
    },
    [showToast]
  );

  const refreshTasks = useCallback(
    async (silent = false) => {
      if (!silent) setLoadingTasks(true);
      try {
        const [loadedTasks, loadedApprovals] = await Promise.all([
          fetchTasks(),
          fetchTaskPendingApprovals(),
        ]);
        setTasks(loadedTasks);
        setTaskPendingApprovals(loadedApprovals);
        if (activeConvId && !isGenerating) {
          const matchingTask = loadedTasks.find(
            (t) => t.latest_run?.conversation_id === activeConvId
          );
          if (matchingTask) {
            fetchConversation(activeConvId)
              .then((detail) => {
                const mapped = mapBackendMessages(detail.messages || []);
                setConversations((prev) =>
                  prev.map((c) =>
                    c.id === activeConvId ? { ...c, messages: mapped, loaded: true } : c
                  )
                );
              })
              .catch(() => {});
          }
        }
      } catch {
        // Non-blocking
      } finally {
        if (!silent) setLoadingTasks(false);
      }
    },
    [activeConvId, isGenerating]
  );

  const hasActiveBackgroundTasks = useMemo(
    () =>
      tasks.some((t) => t.status === 'running' || t.status === 'waiting_approval') ||
      taskPendingApprovals.length > 0,
    [tasks, taskPendingApprovals]
  );

  useEffect(() => {
    if (!tasksDrawerOpen && !hasActiveBackgroundTasks) return;
    const timer = window.setInterval(() => {
      void refreshTasks(true);
    }, 3000);
    return () => window.clearInterval(timer);
  }, [tasksDrawerOpen, hasActiveBackgroundTasks, refreshTasks]);

  const handleCreateTask = useCallback(
    async (payload: {
      title: string;
      prompt: string;
      notebook_id?: number | null;
      model?: string;
      agent_mode: boolean;
      schedule_type: 'once' | 'interval' | 'cron';
      schedule_expr?: string | null;
      run_immediately?: boolean;
    }) => {
      await createTask(payload);
      await refreshTasks(true);
      showToast(
        payload.schedule_type === 'once'
          ? `Launched task: ${payload.title}`
          : `Scheduled task: ${payload.title}`
      );
    },
    [refreshTasks, showToast]
  );

  const handleToggleTaskEnabled = useCallback(
    async (task: TaskItem) => {
      const nextEnabled = !task.enabled;
      await updateTask(task.id, { enabled: nextEnabled });
      await refreshTasks(true);
      showToast(nextEnabled ? `Resumed ${task.title}` : `Paused ${task.title}`);
    },
    [refreshTasks, showToast]
  );

  const handleRunTaskNow = useCallback(
    async (taskId: string) => {
      try {
        await runTaskNow(taskId);
        await refreshTasks(true);
        showToast('Task started in background');
      } catch (err) {
        showToast(err instanceof Error ? err.message : 'Could not start task');
      }
    },
    [refreshTasks, showToast]
  );

  const handleCancelTaskRun = useCallback(
    async (taskId: string) => {
      try {
        await cancelTaskRun(taskId);
        await refreshTasks(true);
        showToast('Task cancelled');
      } catch (err) {
        showToast(err instanceof Error ? err.message : 'Could not cancel task');
      }
    },
    [refreshTasks, showToast]
  );

  const handleDeleteTask = useCallback(
    async (taskId: string) => {
      try {
        await deleteTask(taskId);
        await refreshTasks(true);
        showToast('Task deleted');
      } catch (err) {
        showToast(err instanceof Error ? err.message : 'Could not delete task');
      }
    },
    [refreshTasks, showToast]
  );

  const handleTaskApprovalDecision = useCallback(
    async (approvalId: string, approved: boolean) => {
      try {
        await respondToToolApproval(approvalId, approved);
        setTaskPendingApprovals((prev) =>
          prev.filter((a) => a.approval_id !== approvalId)
        );
        await refreshTasks(true);
        showToast(approved ? 'Tool call approved' : 'Tool call denied');
      } catch (err) {
        setTaskPendingApprovals((prev) =>
          prev.filter((a) => a.approval_id !== approvalId)
        );
        showToast(err instanceof Error ? err.message : 'Approval request expired');
      }
    },
    [refreshTasks, showToast]
  );

  const handleOpenTaskConversation = useCallback(
    async (conversationId: string, notebookId?: number | null) => {
      setTasksDrawerOpen(false);
      setMobileDrawerOpen(false);
      setActiveNotebookId(notebookId ?? null);
      await handleSelectConversation(conversationId);
    },
    [handleSelectConversation]
  );

  // Notebook & Knowledge handlers
  const handleSaveNotebook = useCallback(
    async (payload: { name: string; description: string; instructions: string }) => {
      if (editingNotebook) {
        await updateNotebook(editingNotebook.id, payload);
        showToast(`Updated Notebook: ${payload.name}`);
      } else {
        const created = await createNotebook(payload);
        setActiveNotebookId(created.id);
        setActiveConvId(null);
        showToast(`Created Notebook: ${created.name}`);
      }
      await refreshNotebooks();
    },
    [editingNotebook, refreshNotebooks, showToast]
  );

  const handleDeleteNotebook = useCallback(
    async (notebookId: number) => {
      await deleteNotebook(notebookId, false);
      if (activeNotebookId === notebookId) setActiveNotebookId(null);
      setConversations((prev) =>
        prev.map((c) => (c.notebookId === notebookId ? { ...c, notebookId: null } : c))
      );
      await Promise.all([refreshNotebooks(), refreshKnowledgeSources()]);
      showToast('Notebook deleted (chats moved to standalone)');
    },
    [activeNotebookId, refreshKnowledgeSources, refreshNotebooks, showToast]
  );

  const handleNewChatInNotebook = useCallback(
    (notebookId: number) => {
      if (isGenerating) void handleStopGenerating();
      setActiveNotebookId(notebookId);
      setActiveConvId(null);
      setInput('');
      setAttachedSourceIds([]);
      setMobileDrawerOpen(false);
      setTimeout(() => textareaRef.current?.focus(), 50);
    },
    [handleStopGenerating, isGenerating]
  );

  const handleMoveConversation = useCallback(
    async (convId: string, notebookId: number | null) => {
      try {
        await moveConversationToNotebook(convId, notebookId);
        setConversations((prev) =>
          prev.map((c) => (c.id === convId ? { ...c, notebookId } : c))
        );
        await refreshNotebooks();
        const targetName =
          notebookId != null
            ? notebooks.find((n) => n.id === notebookId)?.name || 'Notebook'
            : 'Standalone Chats';
        showToast(`Moved chat to ${targetName}`);
      } catch (err) {
        showToast(`Move failed: ${(err as Error).message}`);
      }
    },
    [notebooks, refreshNotebooks, showToast]
  );

  const handleUploadNotebookFiles = useCallback(
    async (notebookId: number, fileList: FileList | File[]) => {
      const files = Array.from(fileList);
      if (files.length === 0) return;
      setUploadingNotebookFile(true);
      let uploadedCount = 0;
      try {
        for (const file of files) {
          try {
            const res = await uploadNotebookKnowledgeFile(notebookId, file);
            uploadedCount += 1;
            showToast(
              res.deduplicated
                ? `Already in Notebook: ${res.display_name}`
                : `Added permanent doc: ${res.display_name}`
            );
          } catch (err) {
            showToast(`Upload failed (${file.name}): ${(err as Error).message}`);
          }
        }
        if (uploadedCount > 0) {
          await Promise.all([refreshKnowledgeSources(), refreshNotebooks()]);
        }
      } finally {
        setUploadingNotebookFile(false);
      }
    },
    [refreshKnowledgeSources, refreshNotebooks, showToast]
  );

  const handleUploadKnowledgeFiles = useCallback(
    async (fileList: FileList | File[], forcePermanent = false) => {
      const files = Array.from(fileList);
      if (files.length === 0) return;
      setUploadingKnowledge(true);
      let uploadedCount = 0;
      const targetNbId = currentNotebookId;
      try {
        for (const file of files) {
          try {
            const res =
              targetNbId != null
                ? await uploadNotebookKnowledgeFile(targetNbId, file)
                : await uploadKnowledgeFile(file, {
                    conversation_id:
                      !forcePermanent && activeConvId && !activeConvId.startsWith('temp-')
                        ? activeConvId
                        : null,
                    retention_policy: forcePermanent ? 'permanent' : 'ephemeral',
                  });
            uploadedCount += 1;
            if (targetNbId == null) {
              setAttachedSourceIds((prev) =>
                prev.includes(res.source_id) ? prev : [...prev, res.source_id]
              );
            }
            if (res.mode === 'direct_read_fallback') {
              setDegradationBanner({
                kind: 'pdf_direct_read',
                detail: `${res.display_name} is being read directly in context (<= 12k tokens). Install the optional RAG pack for multi-document semantic search.`,
              });
            }
            showToast(
              res.deduplicated
                ? `Attached existing document: ${res.display_name}`
                : targetNbId != null
                ? `Added permanent Notebook doc: ${res.display_name}`
                : `Ready: ${res.display_name}`
            );
          } catch (err) {
            showToast(`Upload failed (${file.name}): ${(err as Error).message}`);
          }
        }
        if (uploadedCount > 0) {
          await Promise.all([refreshKnowledgeSources(), refreshNotebooks()]);
        }
      } finally {
        setUploadingKnowledge(false);
      }
    },
    [activeConvId, currentNotebookId, refreshKnowledgeSources, refreshNotebooks, showToast]
  );

  const handleLinkSourceToNotebook = useCallback(
    async (notebookId: number, sourceId: string) => {
      try {
        await linkKnowledgeSourceToNotebook(notebookId, sourceId);
        await Promise.all([refreshKnowledgeSources(), refreshNotebooks()]);
        const docName =
          knowledgeSources.find((s) => s.id === sourceId)?.display_name || 'Document';
        const nbName = notebooks.find((n) => n.id === notebookId)?.name || 'Notebook';
        showToast(`Linked ${docName} to ${nbName} (permanent)`);
      } catch (err) {
        showToast(`Link failed: ${(err as Error).message}`);
      }
    },
    [knowledgeSources, notebooks, refreshKnowledgeSources, refreshNotebooks, showToast]
  );

  const handleToggleAttachSource = useCallback(
    (sourceId: string) => {
      const doc = knowledgeSources.find((s) => s.id === sourceId);
      if (currentNotebook && doc && doc.notebook_id == null) {
        void handleLinkSourceToNotebook(currentNotebook.id, sourceId);
        return;
      }
      setAttachedSourceIds((prev) =>
        prev.includes(sourceId) ? prev.filter((id) => id !== sourceId) : [...prev, sourceId]
      );
    },
    [currentNotebook, handleLinkSourceToNotebook, knowledgeSources]
  );

  const handleDeleteKnowledgeSource = useCallback(
    async (sourceId: string) => {
      try {
        await deleteKnowledgeSource(sourceId);
        setKnowledgeSources((prev) => prev.filter((s) => s.id !== sourceId));
        setAttachedSourceIds((prev) => prev.filter((id) => id !== sourceId));
        await refreshNotebooks();
        showToast('Document removed from knowledge vault');
      } catch (err) {
        showToast(`Delete failed: ${(err as Error).message}`);
      }
    },
    [refreshNotebooks, showToast]
  );

  const resetCanvasDragState = useCallback(() => {
    canvasDragDepthRef.current = 0;
    setIsCanvasDraggingFiles(false);
  }, []);

  useEffect(() => {
    const handleWindowReset = () => resetCanvasDragState();
    const handleWindowDragLeave = (e: DragEvent) => {
      if (e.relatedTarget === null) {
        resetCanvasDragState();
      }
    };
    const handleWindowKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && isCanvasDraggingFiles) {
        resetCanvasDragState();
      }
    };
    window.addEventListener('dragend', handleWindowReset);
    window.addEventListener('blur', handleWindowReset);
    window.addEventListener('drop', handleWindowReset);
    window.addEventListener('dragleave', handleWindowDragLeave);
    window.addEventListener('keydown', handleWindowKeyDown);
    return () => {
      window.removeEventListener('dragend', handleWindowReset);
      window.removeEventListener('blur', handleWindowReset);
      window.removeEventListener('drop', handleWindowReset);
      window.removeEventListener('dragleave', handleWindowDragLeave);
      window.removeEventListener('keydown', handleWindowKeyDown);
    };
  }, [isCanvasDraggingFiles, resetCanvasDragState]);

  const handleCanvasDragEnter = useCallback((e: React.DragEvent<HTMLElement>) => {
    if (!e.dataTransfer?.types || !Array.from(e.dataTransfer.types).includes('Files')) return;
    e.preventDefault();
    canvasDragDepthRef.current += 1;
    setIsCanvasDraggingFiles(true);
  }, []);

  const handleCanvasDragOver = useCallback((e: React.DragEvent<HTMLElement>) => {
    if (!e.dataTransfer?.types || !Array.from(e.dataTransfer.types).includes('Files')) return;
    e.preventDefault();
    e.dataTransfer.dropEffect = 'copy';
    if (canvasDragDepthRef.current === 0) {
      canvasDragDepthRef.current = 1;
    }
    setIsCanvasDraggingFiles(true);
  }, []);

  const handleCanvasDragLeave = useCallback(
    (e: React.DragEvent<HTMLElement>) => {
      if (!e.dataTransfer?.types || !Array.from(e.dataTransfer.types).includes('Files')) return;
      if (
        e.relatedTarget === null ||
        !e.currentTarget.contains(e.relatedTarget as Node)
      ) {
        resetCanvasDragState();
        return;
      }
      canvasDragDepthRef.current = Math.max(0, canvasDragDepthRef.current - 1);
      if (canvasDragDepthRef.current === 0) {
        setIsCanvasDraggingFiles(false);
      }
    },
    [resetCanvasDragState]
  );

  const handleCanvasDrop = useCallback(
    (e: React.DragEvent<HTMLElement>) => {
      e.preventDefault();
      e.stopPropagation();
      try {
        resetCanvasDragState();
        const rawFiles = e.dataTransfer?.files;
        if (!rawFiles || rawFiles.length === 0) return;
        const allFiles = Array.from(rawFiles);
        const imageFiles = allFiles.filter((f) => ALLOWED_IMAGE_TYPES.has(f.type));
        const docFiles = allFiles.filter((f) => !ALLOWED_IMAGE_TYPES.has(f.type));
        if (imageFiles.length > 0) {
          void handleUploadImages(imageFiles);
        }
        if (docFiles.length > 0) {
          void handleUploadKnowledgeFiles(docFiles, false);
        }
      } finally {
        resetCanvasDragState();
      }
    },
    [handleUploadImages, handleUploadKnowledgeFiles, resetCanvasDragState]
  );

  const filteredConvs = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return conversations.filter((c) => {
      if (activeNotebookId != null) {
        if (c.notebookId !== activeNotebookId) return false;
      } else {
        if (c.notebookId != null) return false;
      }
      return q ? c.title.toLowerCase().includes(q) : true;
    });
  }, [conversations, searchQuery, activeNotebookId]);

  const groupedConvs = useMemo(
    () => groupConversationsByDate(filteredConvs),
    [filteredConvs]
  );

  const openMemoryDrawer = useCallback(() => {
    setMemoryDrawerOpen(true);
    setMobileDrawerOpen(false);
    fetchMemoryStatus().then(setMemoryStatus).catch(() => {});
  }, []);

  const openKnowledgeDrawer = useCallback(() => {
    setKnowledgeDrawerOpen(true);
    setMobileDrawerOpen(false);
    void refreshKnowledgeSources();
  }, [refreshKnowledgeSources]);

  const openConnectorsDrawer = useCallback(() => {
    setConnectorsDrawerOpen(true);
    setMobileDrawerOpen(false);
    void refreshToolServers();
  }, [refreshToolServers]);

  const openTasksDrawer = useCallback(() => {
    setTasksDrawerOpen(true);
    setMobileDrawerOpen(false);
    void refreshTasks();
  }, [refreshTasks]);

  const openSettingsAtTab = useCallback((tab: SettingsTabId = 'general') => {
    setSettingsInitialTab(tab);
    setSettingsOpen(true);
    setMobileDrawerOpen(false);
  }, []);

  const handlePausePack = useCallback(async (packId: string) => {
    try {
      await pausePack(packId);
      const res = await listPacks();
      setPacks(res.packs || []);
    } catch {
      // Non-fatal
    }
  }, []);

  const handleResumePack = useCallback(async (packId: string) => {
    try {
      await resumePack(packId);
      const res = await listPacks();
      setPacks(res.packs || []);
    } catch {
      // Non-fatal
    }
  }, []);

  const handleCancelPack = useCallback(async (packId: string) => {
    try {
      await cancelPack(packId);
      const res = await listPacks();
      setPacks(res.packs || []);
    } catch {
      // Non-fatal
    }
  }, []);

  const closeTopModalOrDrawer = useCallback(() => {
    if (wizardOpen) {
      setWizardOpen(false);
      return;
    }
    if (settingsOpen) {
      setSettingsOpen(false);
      return;
    }
    if (shortcutsModalOpen) {
      setShortcutsModalOpen(false);
      return;
    }
    if (commandPaletteOpen) {
      setCommandPaletteOpen(false);
      return;
    }
    if (notebookModalOpen) {
      setNotebookModalOpen(false);
      return;
    }
    if (memoryExtractModalOpen) {
      setMemoryExtractModalOpen(false);
      return;
    }
    if (tasksDrawerOpen) {
      setTasksDrawerOpen(false);
      return;
    }
    if (connectorsDrawerOpen) {
      setConnectorsDrawerOpen(false);
      return;
    }
    if (knowledgeDrawerOpen) {
      setKnowledgeDrawerOpen(false);
      return;
    }
    if (memoryDrawerOpen) {
      setMemoryDrawerOpen(false);
      return;
    }
    if (mobileDrawerOpen) {
      setMobileDrawerOpen(false);
    }
  }, [
    wizardOpen,
    settingsOpen,
    shortcutsModalOpen,
    commandPaletteOpen,
    notebookModalOpen,
    memoryExtractModalOpen,
    tasksDrawerOpen,
    connectorsDrawerOpen,
    knowledgeDrawerOpen,
    memoryDrawerOpen,
    mobileDrawerOpen,
  ]);

  useGlobalShortcuts({
    enabled: authChecked && !isLocked,
    hasOpenModalOrDrawer: hasOpenOverlay,
    hasOpenArtifact: Boolean(activeArtifact),
    isGenerating,
    onToggleCommandPalette: () => setCommandPaletteOpen((prev) => !prev),
    onOpenSettings: () => openSettingsAtTab('general'),
    onToggleShortcutsModal: () => setShortcutsModalOpen((prev) => !prev),
    onNewChat: handleNewChat,
    onFocusComposer: () => textareaRef.current?.focus(),
    onCloseTopModalOrDrawer: closeTopModalOrDrawer,
    onCloseArtifact: () => setActiveArtifact(null),
    onStopGenerating: () => void handleStopGenerating(),
  });

  if (!authChecked || reconnectingDesktop) {
    return (
      <div
        data-testid={reconnectingDesktop ? 'desktop-reconnecting-screen' : 'auth-boot-screen'}
        className={`h-dvh w-full flex flex-col items-center justify-center gap-3 font-sans ${
          isDark ? 'bg-[#09090B] text-zinc-100' : 'bg-[#FAF9F7] text-slate-900'
        }`}
      >
        <OpenSolenLogo size={40} variant="color" isThinking idPrefix="auth-boot" />
        {reconnectingDesktop && (
          <p className="text-xs font-medium text-[var(--text-secondary)]">
            Reconnecting to OpenSolen services…
          </p>
        )}
      </div>
    );
  }

  if (isDesktopRuntime && desktopReconnectFailed) {
    return (
      <div
        data-testid="desktop-reconnect-failed-screen"
        className={`h-dvh w-full flex flex-col items-center justify-center gap-4 p-6 text-center font-sans ${
          isDark ? 'bg-[#09090B] text-zinc-100' : 'bg-[#FAF9F7] text-slate-900'
        }`}
      >
        <OpenSolenLogo size={40} variant="color" idPrefix="desktop-reconnect-failed" />
        <div className="space-y-1.5 max-w-md">
          <h1 className="text-base font-semibold">Could not reconnect to OpenSolen backend</h1>
          <p className="text-xs text-[var(--text-secondary)]">
            OpenSolen services are taking longer than expected to respond. Make sure background services are running, then try again.
          </p>
          {desktopReconnectError && (
            <p
              data-testid="desktop-reconnect-diagnostic"
              className="font-mono text-[11px] text-[var(--text-muted)] break-words pt-1"
            >
              {desktopReconnectError}
            </p>
          )}
        </div>
        <button
          type="button"
          data-testid="desktop-retry-connection-btn"
          onClick={() => void retryDesktopReauthRef.current?.({ triggerRecovery: true })}
          className="inline-flex items-center gap-2 px-4 py-2 rounded-xl text-xs font-semibold bg-[var(--accent-fill)] text-[var(--accent-fill-text)] hover:brightness-110 transition-all focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--focus-ring)]"
        >
          Retry Connection
        </button>
      </div>
    );
  }

  if (isLocked) {
    return (
      <Suspense fallback={null}>
        <AuthLockScreen isDark={isDark} onUnlocked={handleAuthUnlocked} />
      </Suspense>
    );
  }

  return (
    <div className="h-dvh w-full flex overflow-hidden font-sans transition-colors duration-300 bg-[var(--bg-l0)] text-[var(--text-primary)]">
      {/* Persistent decoupled screen-reader live regions (mounted empty at boot) */}
      <div
        role="status"
        aria-live="polite"
        aria-atomic="true"
        data-testid="opensolen-live-status"
        className="sr-only"
      >
        {politeAnnouncement}
      </div>
      <div
        role="alert"
        aria-live="assertive"
        data-testid="opensolen-live-alert"
        className="sr-only"
      >
        {assertiveAnnouncement}
      </div>

      <Sidebar
        isDark={isDark}
        sidebarOpen={sidebarOpen}
        mobileDrawerOpen={mobileDrawerOpen}
        onOpenSidebar={() => setSidebarOpen(true)}
        onCloseSidebar={() => setSidebarOpen(false)}
        onCloseMobileDrawer={() => setMobileDrawerOpen(false)}
        isGenerating={isGenerating}
        routerOnline={routerOnline}
        onOpenDashboard={handleOpenDashboard}
        onToggleTheme={toggleTheme}
        onNewChat={handleNewChat}
        onOpenCommandPalette={() => setCommandPaletteOpen(true)}
        memoryStatus={memoryStatus}
        onOpenMemoryDrawer={openMemoryDrawer}
        knowledgeSources={knowledgeSources}
        attachedSourceIds={attachedSourceIds}
        searchAllDocs={searchAllDocs}
        onOpenKnowledgeDrawer={openKnowledgeDrawer}
        toolServers={toolServers}
        onOpenConnectorsDrawer={openConnectorsDrawer}
        tasks={tasks}
        taskPendingApprovals={taskPendingApprovals}
        hasActiveBackgroundTasks={hasActiveBackgroundTasks}
        onOpenTasksDrawer={openTasksDrawer}
        searchQuery={searchQuery}
        onSearchQueryChange={setSearchQuery}
        notebooksSectionOpen={notebooksSectionOpen}
        onToggleNotebooksSection={toggleNotebooksSection}
        chatsSectionOpen={chatsSectionOpen}
        onToggleChatsSection={toggleChatsSection}
        notebooks={notebooks}
        activeNotebookId={activeNotebookId}
        currentNotebook={currentNotebook}
        currentNotebookSources={currentNotebookSources}
        onSelectNotebook={(id) => {
          setActiveNotebookId(id);
          setActiveConvId(null);
          setMobileDrawerOpen(false);
        }}
        onCreateNotebook={() => {
          setEditingNotebook(null);
          setNotebookModalOpen(true);
        }}
        onEditNotebook={(nb) => {
          setEditingNotebook(nb);
          setNotebookModalOpen(true);
        }}
        onNewChatInNotebook={handleNewChatInNotebook}
        onExportNotebook={handleExportNotebook}
        uploadingNotebookFile={uploadingNotebookFile}
        onUploadNotebookFiles={(nbId, files) => void handleUploadNotebookFiles(nbId, files)}
        onLinkSourceToNotebook={(nbId, srcId) => void handleLinkSourceToNotebook(nbId, srcId)}
        onDeleteKnowledgeSource={(srcId) => void handleDeleteKnowledgeSource(srcId)}
        activeConvId={activeConvId}
        activeStreamIds={activeStreamIds}
        filteredConvs={filteredConvs}
        groupedConvs={groupedConvs}
        onSelectConversation={(id) => void handleSelectConversation(id)}
        onRenameConversation={handleRenameConversation}
        onDeleteConversation={(e, id) => void handleDeleteChat(e, id)}
        onMoveConversation={(convId, nbId) => void handleMoveConversation(convId, nbId)}
        showLogout={Boolean(authStatus?.auth_enabled && !authStatus.localhost_bypass)}
        onLogout={() => void handleLogout()}
        onOpenSettings={() => openSettingsAtTab('general')}
        onOpenAboutSettings={() => openSettingsAtTab('about')}
        updater={appUpdater}
        packs={packs}
        onPausePack={handlePausePack}
        onResumePack={handleResumePack}
        onCancelPack={handleCancelPack}
        onOpenPacksSettings={() => openSettingsAtTab('memory_privacy')}
        onAnnounce={setPoliteAnnouncement}
      />

      {/* Main Chat Workspace + Optional Resizable Split-Pane Right Panel */}
      <div
        ref={workspaceSplitRef}
        className={`flex-1 flex min-w-0 h-full overflow-hidden ${isResizingRightPane ? 'select-none' : ''}`}
      >
      <main
        data-testid="chat-main-canvas"
        onDragEnter={handleCanvasDragEnter}
        onDragOver={handleCanvasDragOver}
        onDragLeave={handleCanvasDragLeave}
        onDrop={handleCanvasDrop}
        className="relative flex-1 flex flex-col min-w-0 h-full"
      >
        {isCanvasDraggingFiles && (
          <div
            role="button"
            tabIndex={0}
            aria-label={`Drop files or images to attach to ${BRAND.display_name}, or click to dismiss`}
            data-testid="canvas-drop-overlay"
            onClick={resetCanvasDragState}
            onDragOver={handleCanvasDragOver}
            onDrop={handleCanvasDrop}
            onKeyDown={(e) => {
              if (e.key === 'Escape' || e.key === 'Enter' || e.key === ' ') {
                e.preventDefault();
                resetCanvasDragState();
              }
            }}
            className={`absolute inset-3 z-40 rounded-3xl border-2 border-dashed flex flex-col items-center justify-center gap-3 backdrop-blur-md transition-opacity cursor-pointer ${
              isDark
                ? 'border-[var(--accent-fill)] bg-[#0D0D11]/85 text-[var(--text-primary)]'
                : 'border-[var(--accent-fill)] bg-white/88 text-[var(--text-primary)]'
            }`}
          >
            <div className="pointer-events-none w-12 h-12 rounded-2xl bg-[var(--accent-tint)] text-[var(--accent-text)] flex items-center justify-center shadow-sm">
              <Upload className="w-6 h-6" />
            </div>
            <p className="pointer-events-none text-sm font-medium">
              Drop files or images to attach to {BRAND.display_name}
            </p>
          </div>
        )}
        {isDark && (
          <div className="pointer-events-none absolute top-0 start-1/2 -translate-x-1/2 rtl:translate-x-1/2 w-[680px] h-[340px] bg-[radial-gradient(ellipse_at_top,rgba(99,102,241,0.12),rgba(56,189,248,0.04)_45%,transparent_75%)]" />
        )}

        <ChatHeader
          isDark={isDark}
          sidebarOpen={sidebarOpen}
          onOpenSidebar={() => setSidebarOpen(true)}
          onOpenMobileDrawer={() => setMobileDrawerOpen(true)}
          routerOnline={routerOnline}
          models={models}
          selectedModelId={selectedModelId}
          onSelectModel={handleSelectModel}
          onRefreshModels={handleModelsRefresh}
          escalate={escalate}
          onToggleEscalate={() => setEscalate((prev) => !prev)}
          incognito={Boolean(activeConversation ? activeConversation.incognito : incognitoMode)}
          activeConversation={activeConversation}
          currentNotebook={currentNotebook}
          onEditNotebook={(nb) => {
            setEditingNotebook(nb);
            setNotebookModalOpen(true);
          }}
          onExportChat={handleExportChat}
          onExportNotebook={handleExportNotebook}
          onExtractMemory={() => setMemoryExtractModalOpen(true)}
          onOpenCommandPalette={() => setCommandPaletteOpen(true)}
          onNewChat={handleNewChat}
          onOpenBrowser={() => {
            const targetConvId = activeConversation?.id || 'desktop-live';
            const cached = savedBrowserStatesRef.current.get(targetConvId);
            const resumeUrl = (cached?.current_url || '').trim() || 'https://duckduckgo.com';
            const resumeTitle = (cached?.current_title || '').trim() || 'Live Browser';
            setActiveArtifact(null);
            setActiveResearchReport(null);
            setIsAgentBrowsing(false);
            setActiveLiveBrowser((prev) =>
              prev || {
                conversation_id: targetConvId,
                active: true,
                url: resumeUrl,
                title: resumeTitle,
                viewport_width: 1280,
                viewport_height: 720,
                control_mode: 'user',
                status: 'idle',
                agent_browsing: false,
                status_text: '',
                updated_at: cached?.updated_at || new Date().toISOString(),
                history: cached?.history || [],
                history_index: cached?.history_index ?? -1,
                is_open: true,
              }
            );
            if (
              targetConvId &&
              !targetConvId.startsWith('temp-') &&
              targetConvId !== 'desktop-live' &&
              typeof saveConversationBrowserState === 'function'
            ) {
              void saveConversationBrowserState(targetConvId, {
                is_open: true,
              })
                .then((saved) => {
                  if (saved) {
                    savedBrowserStatesRef.current.set(targetConvId, saved);
                  }
                })
                .catch(() => {});
            }
          }}
          ttsVoice={ttsVoice}
          ttsRate={ttsRate}
          ttsVoices={ttsVoices}
          ttsProvider={ttsProvider}
          ttsModelsReady={ttsModelsReady}
          ttsActiveEngine={ttsActiveEngine}
          onSelectTTSVoice={setTTSVoice}
          onSelectTTSRate={setTTSRate}
          onOpenTTSMenu={() => void refreshVoices()}
        />

        {/* M4.2 Graceful Degradation Inline Banners & Fail-Closed Terminal Recovery Card */}
        {degradationBanner && (
          <GracefulDegradationBanner
            kind={degradationBanner.kind}
            detail={degradationBanner.detail}
            packInstalled={degradationBanner.packInstalled}
            onInstallPack={() => openSettingsAtTab('packs')}
            onDismiss={() => setDegradationBanner(null)}
          />
        )}
        {terminalStatus?.recovery_required &&
          (terminalStatus.configured_mode === 'docker' || terminalStatus.configured_mode === 'wsl') &&
          !dismissedTerminalRecovery &&
          Boolean(activeConversation && activeConversation.messages.length > 0) && (
            <TerminalRecoveryCard
              configuredMode={terminalStatus.configured_mode}
              reason={terminalStatus.reason}
              onOpenConnectorsSettings={() => openSettingsAtTab('connectors')}
              onReprobe={() => void handleReprobeTerminal()}
              reprobing={reprobingTerminal}
              onSwitchToAuto={() => void handleSwitchTerminalToAuto()}
              onDismiss={() => setDismissedTerminalRecovery(true)}
            />
          )}

        {/* Calm Dual-State OpenChat Canvas vs Active Virtualized Transcript */}
        {!activeConversation || activeConversation.messages.length === 0 ? (
          showDashboard ? (
            <div className="flex-1 overflow-y-auto opensolen-scrollbar">
              <Suspense fallback={null}>
                <DashboardView
                  isDark={isDark}
                  refreshTrigger={
                    conversations.length +
                    notebooks.length +
                    knowledgeSources.length +
                    tasks.length +
                    taskPendingApprovals.length +
                    memoryRefreshKey
                  }
                  fallbackRouterOnline={routerOnline}
                  onStartAgentMode={() => {
                    setShowDashboard(false);
                    handleStartAgentMode();
                  }}
                  onStartDeepResearch={() => {
                    setShowDashboard(false);
                    handleStartDeepResearch();
                  }}
                  onCreateNotebook={() => {
                    setEditingNotebook(null);
                    setNotebookModalOpen(true);
                  }}
                  onOpenCommandPalette={() => setCommandPaletteOpen(true)}
                  onOpenMemoryDrawer={openMemoryDrawer}
                  onOpenKnowledgeDrawer={openKnowledgeDrawer}
                  onOpenConnectorsDrawer={openConnectorsDrawer}
                  onOpenTasksDrawer={openTasksDrawer}
                  onSelectNotebook={(nbId) => {
                    setShowDashboard(false);
                    setActiveNotebookId(nbId);
                    setActiveConvId(null);
                  }}
                  onSelectConversation={(convId) => void handleSelectConversation(convId)}
                />
              </Suspense>
            </div>
          ) : (
            <div
              data-testid="empty-chat-canvas"
              className="flex-1 flex flex-col items-center justify-center px-6 pb-12 overflow-y-auto opensolen-scrollbar"
            >
              <div className="w-full max-w-[740px] mx-auto flex flex-col items-center gap-6">
                <div className="flex flex-col items-center gap-3.5 text-center">
                  <div className="relative flex items-center justify-center">
                    <div
                      aria-hidden="true"
                      className="absolute -inset-3 rounded-full bg-[radial-gradient(circle,var(--accent-tint),transparent_72%)] blur-md opacity-90"
                    />
                    <OpenSolenLogo size={38} variant="color" idPrefix="empty-canvas" className="relative" />
                  </div>
                  <h1
                    data-testid="new-chat-greeting"
                    className="text-[26px] sm:text-[30px] font-semibold tracking-[-0.02em] text-[var(--text-primary)]"
                  >
                    {currentNotebook
                      ? currentNotebook.name
                      : buildNewChatGreeting(composerMode, userDisplayName, greetingIndex)}
                  </h1>
                  {currentNotebook?.description && (
                    <p className="text-sm text-[var(--text-secondary)] max-w-md">
                      {currentNotebook.description}
                    </p>
                  )}
                </div>

                <Composer
                  centered
                  composerMode={composerMode}
                  onChangeComposerMode={handleChangeComposerMode}
                  workspaceDir={workspaceDir}
                  recentWorkspaceFolders={recentWorkspaceFolders}
                  onSelectWorkspaceFolder={handleSelectWorkspaceFolder}
                  onPickNativeWorkspaceFolder={handlePickNativeWorkspaceFolder}
                  savingWorkspaceFolder={savingWorkspaceFolder}
                  isDark={isDark}
                  input={input}
                  onInputChange={handleInputChange}
                  textareaRef={textareaRef}
                  isGenerating={isGenerating}
                  uploadingKnowledge={uploadingKnowledge}
                  agentMode={agentMode}
                  onToggleAgentMode={() => setAgentMode((prev) => !prev)}
                  webSearch={webSearch}
                  onToggleWebSearch={handleToggleWebSearch}
                  deepResearch={deepResearch}
                  onToggleDeepResearch={handleToggleDeepResearch}
                  deepThink={deepThink}
                  onToggleDeepThink={() => setDeepThink((prev) => !prev)}
                  escalate={escalate}
                  onToggleEscalate={() => setEscalate((prev) => !prev)}
                  incognito={incognitoMode}
                  incognitoLocked={false}
                  onToggleIncognito={() => setIncognitoMode((prev) => !prev)}
                  searchAllDocs={searchAllDocs}
                  onToggleSearchAllDocs={() => setSearchAllDocs((prev) => !prev)}
                  attachedSourceIds={attachedSourceIds}
                  knowledgeSources={knowledgeSources}
                  currentNotebook={currentNotebook}
                  currentNotebookSources={currentNotebookSources}
                  ttlDays={ttlDays}
                  assistants={assistants}
                  selectedAssistant={selectedAssistant}
                  onSelectAssistant={setSelectedAssistant}
                  onToggleAttachSource={handleToggleAttachSource}
                  onUploadKnowledgeFiles={(files) => void handleUploadKnowledgeFiles(files, false)}
                  onRefreshKnowledgeSources={() => void refreshKnowledgeSources()}
                  onOpenKnowledgeDrawer={openKnowledgeDrawer}
                  pendingImages={pendingImages}
                  uploadingImages={uploadingImages}
                  onUploadImages={(files) => void handleUploadImages(files)}
                  onRemoveImage={handleRemoveImage}
                  models={models}
                  selectedModelId={selectedModelId}
                  onSelectModel={handleSelectModel}
                  personas={personas}
                  onOpenPersonasSettings={() => openSettingsAtTab('personas')}
                  simplifyChatControls={simplifyChatControls}
                  onSend={() => {
                    clearDraftForConversation(activeConvId);
                    void handleSendMessage();
                  }}
                  onStop={() => void handleStopGenerating()}
                />

                {/* Gemini-style Chat | Task Pill Toggle */}
                <div
                  role="group"
                  aria-label="Choose Chat or Task mode"
                  data-testid="chat-task-toggle"
                  className="inline-flex items-center p-1 rounded-full border border-[var(--border-subtle)] bg-[var(--bg-l1)] shadow-sm"
                >
                  <button
                    type="button"
                    aria-pressed={composerMode === 'chat'}
                    onClick={() => handleChangeComposerMode('chat')}
                    className={`px-4 py-1.5 rounded-full text-xs font-medium transition-all ${
                      composerMode === 'chat'
                        ? 'bg-[var(--bg-l3)] text-[var(--text-primary)] shadow-sm'
                        : 'text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
                    }`}
                  >
                    Chat
                  </button>
                  <button
                    type="button"
                    aria-pressed={composerMode === 'task'}
                    onClick={() => handleChangeComposerMode('task')}
                    className={`px-4 py-1.5 rounded-full text-xs font-medium transition-all ${
                      composerMode === 'task'
                        ? 'bg-[var(--accent-tint)] text-[var(--accent-text)] shadow-sm'
                        : 'text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
                    }`}
                  >
                    Task
                  </button>
                </div>

                <div
                  data-testid="empty-suggestion-chips"
                  className="flex flex-wrap items-center justify-center gap-2 pt-1"
                >
                  {(composerMode === 'task'
                    ? [
                        'Audit files in this folder',
                        'Organize and summarize project docs',
                        'Find TODOs and create a checklist',
                        'Generate a README for this workspace',
                      ]
                    : [
                        'Write & run a Python script',
                        "Search the web for today's news",
                        'Summarize a PDF document',
                        'Plan a project architecture',
                      ]
                  ).map((promptText) => (
                    <button
                      key={promptText}
                      type="button"
                      onClick={() => {
                        handleInputChange(promptText);
                        textareaRef.current?.focus();
                      }}
                      className="px-3 py-1.5 rounded-full text-xs font-medium border border-[var(--border-subtle)] bg-[var(--bg-l1)] hover:bg-[var(--bg-l2)] hover:border-[var(--border-interactive)] text-[var(--text-secondary)] hover:text-[var(--text-primary)] transition-all hover:-translate-y-0.5"
                    >
                      {promptText}
                    </button>
                  ))}
                </div>
              </div>
            </div>
          )
        ) : (
          <>
            <ChatTranscript
              messages={activeConversation.messages}
              isDark={isDark}
              isGenerating={isGenerating}
              streamStatus={streamStatus}
              agentMode={agentMode}
              deepThink={deepThink}
              pendingApproval={pendingApproval}
              copiedMsgId={copiedMsgId}
              editingMsgId={editingMsgId}
              editingMsgDraft={editingMsgDraft}
              onEditingDraftChange={setEditingMsgDraft}
              onStartEdit={handleStartEditMessage}
              onCancelEdit={handleCancelEditMessage}
              onSubmitEdit={(i) => void handleSubmitEditMessage(i)}
              onCopy={handleCopyMessage}
              onRegenerate={(i) => void handleRegenerate(i)}
              onContinue={(m) => void handleContinueMessage(m)}
              onFeedback={handleFeedback}
              onApprovalDecision={handleToolApprovalDecision}
              onPreviewArtifact={(artifact) => {
                setActiveResearchReport(null);
                setActiveLiveBrowser(null);
                setActiveArtifact(artifact);
              }}
              onStartResearch={(payload) => void handleStartResearchPlan(payload)}
              onOpenResearchReport={handleOpenResearchReport}
              onOpenInSideBrowser={handleOpenInSideBrowser}
              ttsSupported={ttsSupported}
              speakingMsgId={speakingMsgId}
              ttsLoadingMsgId={ttsLoadingMsgId}
              onToggleSpeak={toggleSpeak}
              onSwitchBranch={(messageId) => void handleSwitchBranch(messageId)}
              notebooks={notebooks}
              onSaveResearchToNotebook={handleSaveResearchToNotebook}
              artifactOpen={Boolean(activeArtifact || activeResearchReport || activeLiveBrowser)}
              hasMoreMessages={Boolean(activeConversation.hasMoreMessages)}
              loadingMoreMessages={loadingMoreMessages}
              onLoadEarlierMessages={() => void handleLoadEarlierMessages()}
              onForgetMemory={handleForgetMemory}
              onSuppressMemory={handleSuppressMemory}
              onApproveDirective={handleApproveDirectiveInline}
              onDismissDirective={handleDismissDirectiveInline}
            />

            <div className="relative shrink-0 bg-gradient-to-t from-[var(--bg-l0)] via-[var(--bg-l0)] to-transparent pt-2">
              <Composer
                composerMode={composerMode}
                onChangeComposerMode={handleChangeComposerMode}
                workspaceDir={workspaceDir}
                recentWorkspaceFolders={recentWorkspaceFolders}
                onSelectWorkspaceFolder={handleSelectWorkspaceFolder}
                onPickNativeWorkspaceFolder={handlePickNativeWorkspaceFolder}
                savingWorkspaceFolder={savingWorkspaceFolder}
                isDark={isDark}
                input={input}
                onInputChange={handleInputChange}
                textareaRef={textareaRef}
                isGenerating={isGenerating}
                uploadingKnowledge={uploadingKnowledge}
                agentMode={agentMode}
                onToggleAgentMode={() => setAgentMode((prev) => !prev)}
                webSearch={webSearch}
                onToggleWebSearch={handleToggleWebSearch}
                deepResearch={deepResearch}
                onToggleDeepResearch={handleToggleDeepResearch}
                deepThink={deepThink}
                onToggleDeepThink={() => setDeepThink((prev) => !prev)}
                escalate={escalate}
                onToggleEscalate={() => setEscalate((prev) => !prev)}
                incognito={Boolean(activeConversation.incognito)}
                incognitoLocked={activeConversation.messages.length > 0}
                onToggleIncognito={() => setIncognitoMode((prev) => !prev)}
                searchAllDocs={searchAllDocs}
                onToggleSearchAllDocs={() => setSearchAllDocs((prev) => !prev)}
                attachedSourceIds={attachedSourceIds}
                knowledgeSources={knowledgeSources}
                currentNotebook={currentNotebook}
                currentNotebookSources={currentNotebookSources}
                ttlDays={ttlDays}
                assistants={assistants}
                selectedAssistant={selectedAssistant}
                onSelectAssistant={setSelectedAssistant}
                onToggleAttachSource={handleToggleAttachSource}
                onUploadKnowledgeFiles={(files) => void handleUploadKnowledgeFiles(files, false)}
                onRefreshKnowledgeSources={() => void refreshKnowledgeSources()}
                onOpenKnowledgeDrawer={openKnowledgeDrawer}
                pendingImages={pendingImages}
                uploadingImages={uploadingImages}
                onUploadImages={(files) => void handleUploadImages(files)}
                onRemoveImage={handleRemoveImage}
                models={models}
                selectedModelId={selectedModelId}
                onSelectModel={handleSelectModel}
                personas={personas}
                onOpenPersonasSettings={() => openSettingsAtTab('personas')}
                simplifyChatControls={simplifyChatControls}
                contextFillPct={Math.min(100, Math.round((activeConversation.messages.length / 40) * 100))}
                onSend={() => {
                  clearDraftForConversation(activeConvId);
                  void handleSendMessage();
                }}
                onStop={() => void handleStopGenerating()}
              />
            </div>
          </>
        )}
      </main>

      {(activeArtifact || activeResearchReport || activeLiveBrowser) && (
        <>
          <SplitPaneResizer
            widthPct={rightPaneWidthPct}
            onChangeWidthPct={handleChangeRightPaneWidth}
            onDragStateChange={setIsResizingRightPane}
            containerRef={workspaceSplitRef}
          />
          <div
            data-testid="right-pane-container"
            style={
              isDesktopSplitViewport
                ? ({
                    width: `${rightPaneWidthPct}%`,
                    '--right-pane-width': `${rightPaneWidthPct}%`,
                  } as React.CSSProperties)
                : undefined
            }
            className={`fixed inset-0 z-40 lg:static lg:z-auto ${
              isDesktopSplitViewport ? '' : 'w-full'
            } shrink-0 h-full min-w-0 flex flex-col ${
              isResizingRightPane ? 'pointer-events-none' : ''
            }`}
          >
            {activeArtifact ? (
              <Suspense
                fallback={
                  <aside
                    className={`w-full h-full border-s flex items-center justify-center text-xs ${
                      isDark
                        ? 'bg-[#0C0C10] border-white/[0.08] text-zinc-400'
                        : 'bg-white border-slate-200 text-slate-500'
                    }`}
                  >
                    Loading preview...
                  </aside>
                }
              >
                <ArtifactPreviewPane
                  artifact={activeArtifact}
                  isDark={isDark}
                  onClose={() => setActiveArtifact(null)}
                  embeddedInSplit
                />
              </Suspense>
            ) : activeResearchReport ? (
              <Suspense
                fallback={
                  <aside className="w-full h-full border-s border-[var(--border-subtle)] bg-[var(--bg-l0)] flex items-center justify-center text-xs text-[var(--text-muted)]">
                    Loading research report…
                  </aside>
                }
              >
                <ResearchReportPane
                  report={activeResearchReport}
                  isDark={isDark}
                  onClose={() => setActiveResearchReport(null)}
                  notebooks={notebooks}
                  onSaveResearchToNotebook={handleSaveResearchToNotebook}
                  onOpenInSideBrowser={handleOpenInSideBrowser}
                  embeddedInSplit
                />
              </Suspense>
            ) : activeLiveBrowser ? (
              <Suspense
                fallback={
                  <aside className="w-full h-full border-s border-[var(--border-subtle)] bg-[var(--bg-l0)] flex items-center justify-center text-xs text-[var(--text-muted)]">
                    Loading live browser…
                  </aside>
                }
              >
                <LiveBrowserPane
                  conversationId={activeLiveBrowser.conversation_id}
                  initialState={activeLiveBrowser}
                  isDark={isDark}
                  onClose={() => {
                    setIsAgentBrowsing(false);
                    setActiveLiveBrowser(null);
                  }}
                  embeddedInSplit
                  overlayObscured={embeddedBrowserObscured}
                  isResizing={isResizingRightPane}
                  rightPaneWidthPct={rightPaneWidthPct}
                  isAgentBrowsing={isAgentBrowsing}
                  onUrlChange={(nextUrl) =>
                    setActiveLiveBrowser((prev) => (prev ? { ...prev, url: nextUrl } : prev))
                  }
                  onPersistedStateChange={(saved) => {
                    savedBrowserStatesRef.current.set(saved.conversation_id, saved);
                  }}
                />
              </Suspense>
            ) : null}
          </div>
        </>
      )}
      </div>

      {commandPaletteOpen && (
        <Suspense fallback={null}>
          <CommandPalette
            isOpen={commandPaletteOpen}
            onClose={() => setCommandPaletteOpen(false)}
            isDark={isDark}
            conversations={conversations}
            notebooks={notebooks}
            activeConversation={activeConversation}
            agentMode={agentMode}
            deepResearch={deepResearch}
            escalate={escalate}
            onNewChat={handleNewChat}
            onOpenDashboard={handleOpenDashboard}
            onToggleTheme={toggleTheme}
            onToggleAgentMode={() => setAgentMode((prev) => !prev)}
            onToggleDeepResearch={() => setDeepResearch((prev) => !prev)}
            onToggleEscalate={() => setEscalate((prev) => !prev)}
            onExportChat={handleExportChat}
            onExtractMemory={() => setMemoryExtractModalOpen(true)}
            onSelectConversation={(id, msgId) => void handleSelectConversation(id, msgId)}
            onSelectNotebook={(nbId) => {
              setActiveNotebookId(nbId);
              setActiveConvId(null);
            }}
            onOpenMemoryDrawer={openMemoryDrawer}
            onOpenKnowledgeDrawer={openKnowledgeDrawer}
            onOpenConnectorsDrawer={openConnectorsDrawer}
            onOpenTasksDrawer={openTasksDrawer}
          />
        </Suspense>
      )}

      {memoryExtractModalOpen && (
        <Suspense fallback={null}>
          <MemoryExtractModal
            isOpen={memoryExtractModalOpen}
            onClose={() => setMemoryExtractModalOpen(false)}
            isDark={isDark}
            conversationId={
              activeConversation && !activeConversation.id.startsWith('temp-')
                ? activeConversation.id
                : null
            }
            conversationTitle={activeConversation?.title}
            onSaved={handleMemoryExtractedSaved}
            onToast={showToast}
          />
        </Suspense>
      )}

      {memoryDrawerOpen && (
        <Suspense fallback={null}>
          <MemoryDrawer
            isOpen={memoryDrawerOpen}
            onClose={() => setMemoryDrawerOpen(false)}
            isDark={isDark}
            memoryStatus={memoryStatus}
            onStatusChange={setMemoryStatus}
            onToast={showToast}
            onOpenPrivacySettings={() => {
              setMemoryDrawerOpen(false);
              openSettingsAtTab('privacy');
            }}
            refreshTrigger={memoryRefreshKey}
          />
        </Suspense>
      )}

      {knowledgeDrawerOpen && (
        <Suspense fallback={null}>
          <KnowledgeDrawer
            isOpen={knowledgeDrawerOpen}
            onClose={() => setKnowledgeDrawerOpen(false)}
            isDark={isDark}
            sources={knowledgeSources}
            notebooks={notebooks}
            ttlDays={ttlDays}
            attachedIds={attachedSourceIds}
            searchAllDocs={searchAllDocs}
            uploading={uploadingKnowledge}
            onToggleSearchAll={() => setSearchAllDocs((prev) => !prev)}
            onToggleAttach={handleToggleAttachSource}
            onUploadFiles={(files) => handleUploadKnowledgeFiles(files, true)}
            onDeleteSource={handleDeleteKnowledgeSource}
          />
        </Suspense>
      )}

      {connectorsDrawerOpen && (
        <Suspense fallback={null}>
          <ConnectorsDrawer
            isOpen={connectorsDrawerOpen}
            onClose={() => setConnectorsDrawerOpen(false)}
            isDark={isDark}
            servers={toolServers}
            loading={loadingToolServers}
            onToggleServer={handleToggleToolServer}
            onReconnectServer={handleReconnectToolServer}
            onRefresh={refreshToolServers}
            onChangeWorkspaceFolder={() => {
              setConnectorsDrawerOpen(false);
              openSettingsAtTab('data');
            }}
          />
        </Suspense>
      )}

      {tasksDrawerOpen && (
        <Suspense fallback={null}>
          <TasksDrawer
            isOpen={tasksDrawerOpen}
            onClose={() => setTasksDrawerOpen(false)}
            isDark={isDark}
            tasks={tasks}
            pendingApprovals={taskPendingApprovals}
            notebooks={notebooks}
            selectedModel={selectedModelId}
            loading={loadingTasks}
            onRefresh={() => refreshTasks(false)}
            onCreateTask={handleCreateTask}
            onToggleEnabled={handleToggleTaskEnabled}
            onRunNow={handleRunTaskNow}
            onCancelRun={handleCancelTaskRun}
            onDeleteTask={handleDeleteTask}
            onApprovalDecision={handleTaskApprovalDecision}
            onOpenConversation={handleOpenTaskConversation}
          />
        </Suspense>
      )}

      {notebookModalOpen && (
        <Suspense fallback={null}>
          <NotebookModal
            isOpen={notebookModalOpen}
            onClose={() => setNotebookModalOpen(false)}
            isDark={isDark}
            editingNotebook={editingNotebook}
            onSave={handleSaveNotebook}
            onDelete={handleDeleteNotebook}
          />
        </Suspense>
      )}

      {shortcutsModalOpen && (
        <Suspense fallback={null}>
          <ShortcutsModal
            isOpen={shortcutsModalOpen}
            onClose={() => setShortcutsModalOpen(false)}
          />
        </Suspense>
      )}



      {/* Lazy-Loaded 3-Step First-Run Setup Wizard (M4.2) */}
      {wizardOpen && (
        <Suspense fallback={null}>
          <FirstRunWizard
            isOpen={wizardOpen}
            onClose={() => setWizardOpen(false)}
            onCompleted={(res, selectedPackIds) => {
              if (res.default_model) {
                setSelectedModelId(res.default_model);
              }
              void refreshModels(true);
              if (selectedPackIds.length > 0) {
                listPacks()
                  .then((p) => setPacks(p.packs || []))
                  .catch(() => {});
              }
              showToast(
                res.skipped_demo
                  ? 'Entered Demo / Offline Mode.'
                  : `Setup complete — active model: ${res.default_model}`
              );
            }}
            theme={theme}
            palette={palette}
            onSetTheme={setTheme}
            onSetPalette={setPalette}
          />
        </Suspense>
      )}

      {/* Lazy-Loaded 8-Tab Settings View (Ctrl+,) (M4.2) */}
      {settingsOpen && (
        <Suspense fallback={null}>
          <SettingsView
            isOpen={settingsOpen}
            initialTab={settingsInitialTab}
            onClose={() => setSettingsOpen(false)}
            theme={theme}
            palette={palette}
            density={density}
            onSetTheme={setTheme}
            onSetPalette={setPalette}
            onSetDensity={setDensity}
            simplifyChatControls={simplifyChatControls}
            onSetSimplifyChatControls={setSimplifyChatControls}
            developerMode={developerMode}
            onSetDeveloperMode={setDeveloperMode}
            rtlMode={rtlMode}
            onSetRtlMode={setRtlMode}
            models={models}
            selectedModelId={selectedModelId}
            onSelectModel={handleSelectModel}
            onModelsRefresh={handleModelsRefresh}
            toolServers={toolServers}
            onToggleToolServer={handleToggleToolServer}
            onReconnectToolServer={handleReconnectToolServer}
            onOpenMemoryDrawer={openMemoryDrawer}
            ttsRate={ttsRate}
            onSetTTSRate={setTTSRate}
            onPersonasChanged={setPersonas}
            onPacksChanged={setPacks}
            onTerminalStatusChange={handleTerminalStatusChange}
            onUserDisplayNameChanged={(nextName) => setUserDisplayName(nextName.trim())}
            onWorkspaceDirChanged={(nextDir, nextRecent) => {
              if (nextDir) setWorkspaceDir(nextDir);
              setRecentWorkspaceFolders((prev) => {
                const merged = mergeRecentWorkspaceFolders([...(nextRecent || []), ...prev], nextDir);
                saveStoredRecentFolders(merged);
                return merged;
              });
              void refreshToolServers();
            }}
            onToast={showToast}
            updater={appUpdater}
            hasActiveWork={isGenerating || hasActiveBackgroundTasks}
          />
        </Suspense>
      )}
    </div>
  );
}
