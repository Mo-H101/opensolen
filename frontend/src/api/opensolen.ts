import {
  applyDesktopIpcHeaders,
  getDesktopApiBaseUrl,
  initDesktopBootstrap,
  isTauriDesktopRuntime,
} from './desktopIpc';

export { initDesktopBootstrap } from './desktopIpc';

export type ModelExecutionStatus = 'ready' | 'cooldown' | 'paused' | 'invalid' | 'needs_key';

export interface ModelItem {
  id: string;
  owned_by: string;
  name?: string;
  platform?: string;
  provider?: string;
  provider_label?: string;
  qualified_model_id?: string;
  source?: string;
  execution_status?: ModelExecutionStatus;
  router_model_id?: number | null;
  key_id?: number | null;
  cooldown_label?: string | null;
  loaded?: boolean;
}

export interface ModelsResponse {
  default: string;
  online: boolean;
  error: string | null;
  ready_count?: number;
  cooling_count?: number;
  invalid_count?: number;
  models: ModelItem[];
}

export type KeyCapacityStatus = 'ready' | 'paused' | 'cooldown' | 'invalid';

export interface ProviderKeyItem {
  id: number;
  platform: string;
  provider_label: string;
  label: string;
  masked_key: string;
  enabled: boolean;
  raw_status: string;
  capacity_status: KeyCapacityStatus;
  unroutable: boolean;
  resume_at: string | null;
  cooldown_label: string | null;
  last_checked_at: string | null;
  last_healthy_at: string | null;
  last_health_error: string | null;
  model_count: number | null;
  base_url?: string | null;
}

export interface ProviderKeysResponse {
  keys: ProviderKeyItem[];
  total_keys: number;
  ready_count: number;
  paused_count: number;
  cooldown_count: number;
  invalid_count: number;
  any_cooling: boolean;
  auto_check_cooldowns: boolean;
}

export interface PlatformDirectoryEntry {
  id: string;
  display_name: string;
  category: 'chat' | 'keyless' | 'search' | 'media' | 'embeddings' | 'local' | string;
  description: string;
  requires_key: boolean;
  key_url: string;
  popular: boolean;
  model_count: number;
  configured_key_count: number;
  keyless_available: boolean;
  search_engines_count: number;
  decision_models_count: number;
}

export interface PlatformDirectoryResponse {
  total: number;
  platforms: PlatformDirectoryEntry[];
}

export interface AssistantProfile {
  id: string;
  name: string;
  description: string;
  model: string;
  temperature: number;
}

export interface MemoryStatus {
  connected: boolean;
  url: string;
  tool_count: number;
  note_count: number;
}

export interface MemoryNoteSummary {
  path: string;
  title: string;
  size: number;
  updated_at: string;
}

export interface MemoryNoteDetail extends MemoryNoteSummary {
  content: string;
}

export interface AppliedMemoryItem {
  id: string;
  kind: 'fact' | 'directive' | string;
  statement: string;
  provenance: 'user_declared' | 'user_inferred' | string;
  confirmed_date?: string;
  category?: string;
  dimension?: string;
  target_persona?: string;
}

export interface PersonalMemoryFact {
  id: string;
  category: string;
  entity_key: string;
  statement: string;
  scope: 'global' | 'workspace' | string;
  workspace_id?: string | null;
  provenance: 'user_declared' | 'user_inferred' | string;
  trust_tier: number;
  confidence: number;
  evidence_quote?: string;
  is_pinned: boolean;
  importance: number;
  reinforcement_count: number;
  status: string;
  source_conversation_id?: string | null;
  has_embedding?: boolean;
  created_at: string;
  last_confirmed_at: string;
}

export interface PersonalDirective {
  id: string;
  target_persona: string;
  dimension: string;
  rule: string;
  trigger_condition?: string;
  signal_type: string;
  provenance: 'user_declared' | 'user_inferred' | string;
  confidence: number;
  evidence_quote?: string;
  reinforcement_count: number;
  status: 'active' | 'pending_approval' | 'superseded' | 'dismissed' | string;
  source_conversation_id?: string | null;
  created_at: string;
  last_confirmed_at: string;
}

export interface PersonalMemorySnapshot {
  id: string;
  label: string;
  fact_count: number;
  directive_count: number;
  created_at: string;
}

export interface PersonalMemoryState {
  facts: PersonalMemoryFact[];
  directives: PersonalDirective[];
  pending_directives: PersonalDirective[];
  snapshots: PersonalMemorySnapshot[];
  settings: {
    cross_chat_memory_enabled: boolean;
    personal_intelligence_enabled: boolean;
    memory_workspace_strict: boolean;
  };
}

export interface CapturedMemoriesSummary {
  captured_facts: PersonalMemoryFact[];
  pending_directives: PersonalDirective[];
  active_directives: PersonalDirective[];
}

export interface DerivedMemoriesResponse {
  conversation_id: string;
  facts: PersonalMemoryFact[];
  directives: PersonalDirective[];
  total_count: number;
}

export interface KnowledgeSource {
  id: string;
  file_id: string | null;
  display_name: string;
  page_count: number;
  status: string;
  created_at: string;
  notebook_id?: number | null;
  conversation_id?: string | null;
  retention_policy?: 'permanent' | 'ephemeral' | string;
  expired_at?: string | null;
}

export interface KnowledgeUploadResponse {
  file_id: string;
  source_id: string;
  display_name: string;
  page_count: number;
  chunk_count: number;
  status: string;
  created_at?: string;
  notebook_id?: number | null;
  conversation_id?: string | null;
  retention_policy?: 'permanent' | 'ephemeral' | string;
  deduplicated?: boolean;
  mode?: 'rag' | 'direct_read_fallback' | string;
}

export interface RetentionStatus {
  ttl_days: number;
  sweep_interval_minutes: number;
  ephemeral_count: number;
  permanent_count: number;
  total_count: number;
}

export interface NotebookSummary {
  id: number;
  name: string;
  slug: string;
  description: string;
  instructions: string;
  created_at: string;
  updated_at: string;
  conversation_count: number;
  file_count: number;
}

export interface NotebookDetail extends NotebookSummary {
  conversations: ConversationSummary[];
  knowledge_sources: KnowledgeSource[];
}

export interface RagSourceCitation {
  source_id: string;
  display_name: string;
  pages: number[];
  chunks: number;
}

export interface WebSourceCitation {
  index?: number;
  title: string;
  url: string;
  domain: string;
  snippet?: string;
  used?: boolean;
}

export interface ResearchBudgetSummary {
  tier: 'focused' | 'comprehensive' | 'exhaustive';
  label: string;
  description?: string;
  reason: string;
  target_sources: number;
  max_waves: number;
  queries_per_wave: number;
  max_synthesis_sources: number;
  min_output_sections?: number;
  max_output_sections: number;
  max_excerpt_pages?: number;
  max_excerpt_chars?: number;
  section_word_target_min?: number;
  section_word_target_max?: number;
  section_max_tokens?: number;
  gap_filling_wave?: boolean;
  active_providers_count: number;
  has_dedicated_search: boolean;
  has_paid_byok?: boolean;
  has_local_model?: boolean;
  recommended_tier?: 'focused' | 'comprehensive' | 'exhaustive';
}

export interface ResearchPlanStep {
  id: string;
  title: string;
  queries: string[];
}

export interface ResearchPlan {
  plan_id: string;
  conversation_id?: string | null;
  original_prompt: string;
  title: string;
  overview: string;
  steps: ResearchPlanStep[];
  budget: ResearchBudgetSummary;
  status: 'awaiting_approval' | 'running' | 'completed';
  created_at?: string;
}

export interface ResearchReportHeading {
  id: string;
  level: number;
  text: string;
}

export interface ResearchReport {
  plan_id?: string | null;
  title: string;
  summary: string;
  markdown: string;
  used_sources: WebSourceCitation[];
  browsed_sources: WebSourceCitation[];
  total_scanned?: number;
  budget?: ResearchBudgetSummary;
  completed_at?: string;
  headings: ResearchReportHeading[];
  warnings?: string[];
}

export interface ToolActivityItem {
  id: string;
  name: string;
  arguments: Record<string, unknown>;
  status: 'running' | 'done' | 'error' | 'denied';
  summary?: string;
  argsPreview?: string;
  resultPreview?: string;
  errorMessage?: string;
}

export interface ToolServerTool {
  name: string;
  full_name: string;
  description: string;
  requires_approval: boolean;
}

export interface ChainProviderStatus {
  id: string;
  label: string;
  transport: string;
  connected: boolean;
  tool_count: number;
  last_error: string | null;
}

export interface QuarantinedToolPin {
  server_id: string;
  tool_name: string;
  reason?: string;
  quarantined_at?: string;
}

export interface ToolServerInfo {
  id: string;
  label?: string;
  description?: string;
  transport: 'streamable-http' | 'stdio' | 'chain' | string;
  enabled: boolean;
  connected: boolean;
  tool_count: number;
  blocked_tool_count: number;
  quarantined_count?: number;
  quarantined_tools?: QuarantinedToolPin[];
  last_error: string | null;
  tools: ToolServerTool[];
  providers?: ChainProviderStatus[];
}

export interface ToolApprovalRequest {
  approval_id: string;
  tool_call_id: string;
  server_id: string;
  tool_name: string;
  display_name: string;
  arguments: Record<string, unknown>;
  reason: string;
  summary?: string;
  task_id?: string | null;
  run_id?: string | null;
  task_title?: string | null;
  conversation_id?: string | null;
  created_at?: string | null;
  isolation_backend?: 'docker' | 'wsl' | 'local' | 'unavailable' | string;
  docker_network?: string | null;
  degraded_to_local?: boolean;
  recovery_required?: boolean;
}

export interface AgentPlanStep {
  id: string;
  title: string;
  status: 'pending' | 'in_progress' | 'completed' | 'failed';
}

export interface TaskRun {
  id: string;
  task_id: string;
  conversation_id: string | null;
  status: 'running' | 'waiting_approval' | 'completed' | 'failed' | 'cancelled' | string;
  plan_json?: string | null;
  plan: AgentPlanStep[];
  output_summary?: string | null;
  error_message?: string | null;
  started_at: string;
  finished_at?: string | null;
}

export interface TaskItem {
  id: string;
  title: string;
  prompt: string;
  notebook_id: number | null;
  model: string;
  agent_mode: boolean;
  schedule_type: 'once' | 'interval' | 'cron' | string;
  schedule_expr: string | null;
  enabled: boolean;
  status: 'idle' | 'running' | 'waiting_approval' | 'completed' | 'failed' | 'paused' | 'cancelled' | string;
  last_run_at: string | null;
  next_run_at: string | null;
  created_at: string;
  updated_at: string;
  run_count: number;
  latest_run: TaskRun | null;
}

export interface ConversationSummary {
  id: string;
  assistant: string;
  title: string;
  created_at: string;
  updated_at?: string;
  last_activity_at?: string;
  notebook_id?: number | null;
  message_count?: number;
  incognito?: boolean;
}

export interface ImageAttachment {
  file_id: string;
  filename: string;
  mime_type: string;
  size: number;
  url: string;
  previewUrl?: string;
}

export interface AttachedFileMeta {
  file_id: string;
  source_id?: string;
  filename: string;
  size_bytes?: number;
  mime_type?: string;
}

export interface MemoryExtractionProposal {
  conversation_id: string;
  title: string;
  folder: string;
  suggested_path: string;
  path_conflict_resolved?: boolean;
  tags: string[];
  content: string;
  notebook_slug?: string | null;
}

export interface BackendMessage {
  id: number;
  conversation_id: string;
  role: 'user' | 'assistant' | 'system' | 'tool';
  content: string;
  tool_calls_json?: string | null;
  tool_call_id?: string | null;
  name?: string | null;
  routed_via?: string | null;
  created_at?: string | null;
  images?: ImageAttachment[];
  attached_files?: AttachedFileMeta[];
  parent_id?: number | null;
  branch_index?: number;
  branch_count?: number;
  sibling_ids?: number[];
  incomplete?: boolean;
  incomplete_reason?: string | null;
  resume_available?: boolean;
  web_sources?: WebSourceCitation[];
  research_plan?: ResearchPlan | null;
  research_report?: ResearchReport | null;
  applied_memories?: AppliedMemoryItem[];
  captured_memories?: CapturedMemoriesSummary | null;
  metadata?: Record<string, unknown>;
}

export interface ResearchSourceItem {
  index: number;
  title: string;
  domain?: string;
  url: string;
  snippet?: string;
}

export interface ResearchProgressEvent {
  stage: 'planning' | 'searching' | 'sources_collected' | 'synthesizing' | 'complete' | string;
  message: string;
  queries: string[];
  sources: ResearchSourceItem[];
  source_count: number;
  wave?: number;
  max_waves?: number;
  scanned_count?: number;
  warnings?: string[];
}

export interface SaveResearchResponse {
  notebook_id: number;
  notebook_name: string;
  notebook_slug: string;
  filename: string;
  file_id: string;
  source_id: string | null;
  display_name: string;
  retention_policy: string;
}

export interface BranchSelectResponse {
  conversation_id: string;
  active_leaf_id: number;
  messages: BackendMessage[];
}

export interface ConversationDetail extends ConversationSummary {
  active_leaf_id?: number | null;
  messages: BackendMessage[];
  has_more?: boolean;
  next_before_id?: number | null;
}

export interface PaginatedMessagesResponse {
  messages: BackendMessage[];
  has_more: boolean;
  next_before_id: number | null;
}

export interface SearchMessageHit {
  message_id: number;
  conversation_id: string;
  conversation_title: string;
  notebook_id: number | null;
  role: 'user' | 'assistant' | string;
  created_at: string | null;
  snippet: string;
  rank: number;
}

export interface StreamCallbacks {
  onConversation?: (data: {
    conversation_id: string;
    user_message_id: number;
    notebook_id?: number | null;
    images?: ImageAttachment[];
    attached_files?: AttachedFileMeta[];
  }) => void;
  onNewThreadCreated?: (data: {
    conversation_id: string;
    title: string;
    assistant?: string;
    notebook_id?: number | null;
  }) => void;
  onMemoryUpdated?: (data: {
    conversation_id?: string;
    tool?: string;
    title: string;
    summary: string;
  }) => void;
  onMemoryApplied?: (data: { memories: AppliedMemoryItem[]; token_estimate?: number }) => void;
  onMemoryCaptured?: (data: CapturedMemoriesSummary & { conversation_id?: string; user_message_id?: number | null }) => void;
  onSources?: (data: { sources: RagSourceCitation[]; web_sources?: WebSourceCitation[] }) => void;
  onMeta?: (data: {
    routed_via?: string | null;
    served_provider?: string | null;
    served_model?: string | null;
    fallback_attempts?: number;
    fallback_trail_summary?: string | null;
    mode?: string;
    auto_mode?: boolean;
    mode_reason?: string;
    routing_tier?: string;
    escalated?: boolean;
  }) => void;
  onDelta?: (data: { content?: string; reasoning?: string }) => void;
  onPlanUpdate?: (data: { steps: AgentPlanStep[] }) => void;
  onResearchProgress?: (data: ResearchProgressEvent) => void;
  onResearchPlan?: (data: ResearchPlan) => void;
  onResearchReport?: (data: ResearchReport) => void;
  onBrowserState?: (data: BrowserLiveState) => void;
  onToolApprovalRequired?: (data: ToolApprovalRequest) => void;
  onToolStart?: (data: {
    id: string;
    name: string;
    arguments: Record<string, unknown>;
    args_preview?: string;
  }) => void;
  onToolResult?: (data: {
    id: string;
    name: string;
    summary: string;
    ok: boolean;
    result_preview?: string;
    error_message?: string;
    denied?: boolean;
    images?: ImageAttachment[];
  }) => void;
  onStatus?: (data: {
    stage?: string;
    message?: string;
    auto_web_search?: boolean;
    source_count?: number;
  }) => void;
  onModelSwitch?: (data: {
    from_model?: string;
    to_model?: string;
    reason?: string;
    message?: string;
  }) => void;
  onPartialSaved?: (data: {
    conversation_id: string;
    message_id: number | null;
    incomplete: boolean;
    incomplete_reason?: string | null;
    resume_available?: boolean;
  }) => void;
  onTitle?: (data: { conversation_id: string; title: string }) => void;
  onDone?: (data: {
    conversation_id: string;
    message_id: number | null;
    routed_via: string | null;
    mode?: string;
    auto_mode?: boolean;
    stopped: boolean;
    incomplete?: boolean;
    incomplete_reason?: string | null;
    resume_available?: boolean;
    images?: ImageAttachment[];
  }) => void;
  onError?: (error: string) => void;
}

const RAW_API_BASE = (
  (import.meta as unknown as { env?: { VITE_API_URL?: string } }).env?.VITE_API_URL || ''
)
  .trim()
  .replace(/\/+$/, '');

export function resolveApiUrl(path: string): string {
  if (!path) return path;
  if (/^(?:https?:|data:|blob:)/i.test(path)) {
    return path;
  }
  const normalized = path.startsWith('/') ? path : `/${path}`;
  const desktopBase = getDesktopApiBaseUrl();
  const base = desktopBase || RAW_API_BASE;
  return base ? `${base}${normalized}` : normalized;
}

type UnauthorizedListener = () => void;
const unauthorizedListeners = new Set<UnauthorizedListener>();

export function onAuthUnauthorized(listener: UnauthorizedListener): () => void {
  unauthorizedListeners.add(listener);
  return () => {
    unauthorizedListeners.delete(listener);
  };
}

function notifyUnauthorized(): void {
  for (const listener of unauthorizedListeners) {
    try {
      listener();
    } catch {
      // Ignore listener errors
    }
  }
}

async function apiFetch(
  path: string,
  init?: RequestInit,
  opts?: { suppressUnauthorizedEvent?: boolean }
): Promise<Response> {
  if (isTauriDesktopRuntime()) {
    await initDesktopBootstrap();
  }
  const url = resolveApiUrl(path);
  const desktopBase = getDesktopApiBaseUrl();
  const credentials: RequestCredentials =
    init?.credentials ?? (desktopBase || RAW_API_BASE ? 'include' : 'same-origin');
  const headers = new Headers(init?.headers);
  applyDesktopIpcHeaders(headers);
  const res = await fetch(url, {
    ...init,
    headers,
    credentials,
  });
  if (res.status === 401 && !opts?.suppressUnauthorizedEvent) {
    notifyUnauthorized();
  }
  return res;
}

export interface AuthStatus {
  auth_enabled: boolean;
  authenticated: boolean;
  localhost_bypass: boolean;
}

export class AuthApiError extends Error {
  status: number;
  retryAfter?: number;

  constructor(message: string, status: number, retryAfter?: number) {
    super(message);
    this.name = 'AuthApiError';
    this.status = status;
    this.retryAfter = retryAfter;
  }
}

export async function fetchAuthStatus(): Promise<AuthStatus> {
  const res = await apiFetch('/api/auth/status', undefined, {
    suppressUnauthorizedEvent: true,
  });
  return parseJsonResponse<AuthStatus>(res);
}

export async function loginWithToken(
  token: string
): Promise<{ authenticated: boolean }> {
  const res = await apiFetch(
    '/api/auth/login',
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ token }),
    },
    { suppressUnauthorizedEvent: true }
  );
  if (!res.ok) {
    const retryHeader = res.headers.get('Retry-After');
    const retryAfter = retryHeader ? parseInt(retryHeader, 10) : undefined;
    let detail = res.status === 429 ? 'Too many failed attempts.' : 'Invalid passphrase or PIN.';
    try {
      const parsed = (await res.json()) as { detail?: string };
      if (parsed?.detail) detail = parsed.detail;
    } catch {
      // Non-JSON response
    }
    throw new AuthApiError(
      detail,
      res.status,
      Number.isFinite(retryAfter) ? retryAfter : undefined
    );
  }
  return res.json() as Promise<{ authenticated: boolean }>;
}

export async function logoutSession(): Promise<{ authenticated: boolean }> {
  const res = await apiFetch(
    '/api/auth/logout',
    { method: 'POST' },
    { suppressUnauthorizedEvent: true }
  );
  return parseJsonResponse<{ authenticated: boolean }>(res);
}

export async function logoutAllSessions(): Promise<{
  authenticated: boolean;
  revoked_all: boolean;
  cancelled_streams: number;
}> {
  const res = await apiFetch(
    '/api/auth/logout-all',
    { method: 'POST' },
    { suppressUnauthorizedEvent: true }
  );
  return parseJsonResponse<{
    authenticated: boolean;
    revoked_all: boolean;
    cancelled_streams: number;
  }>(res);
}

async function parseJsonResponse<T>(res: Response): Promise<T> {
  if (!res.ok) {
    const text = await res.text().catch(() => '');
    try {
      const parsed = JSON.parse(text) as { detail?: string };
      if (parsed && typeof parsed.detail === 'string') {
        throw new Error(parsed.detail);
      }
    } catch (err) {
      if (err instanceof Error && err.message && !text.startsWith('{')) {
        throw err;
      }
      if (err instanceof Error && text.startsWith('{') && err.message !== text) {
        throw err;
      }
    }
    throw new Error(text || `HTTP ${res.status}`);
  }
  return res.json() as Promise<T>;
}

export async function fetchModels(
  refresh = false,
  options?: { readyOnly?: boolean; hideInvalid?: boolean }
): Promise<ModelsResponse> {
  const params = new URLSearchParams();
  if (refresh) params.set('refresh', 'true');
  if (options?.readyOnly) params.set('ready_only', 'true');
  if (options?.hideInvalid) params.set('hide_invalid', 'true');
  const qs = params.toString();
  const res = await apiFetch(qs ? `/api/models?${qs}` : '/api/models');
  return parseJsonResponse<ModelsResponse>(res);
}

export async function muteRouterModel(modelDbId: number, enabled = false): Promise<{ id: number; enabled: boolean }> {
  const res = await apiFetch(`/api/models/${modelDbId}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ enabled }),
  });
  return parseJsonResponse<{ id: number; enabled: boolean }>(res);
}

export async function fetchProviderKeys(): Promise<ProviderKeysResponse> {
  const res = await apiFetch('/api/providers/keys');
  return parseJsonResponse<ProviderKeysResponse>(res);
}

export async function fetchProviderDirectory(): Promise<PlatformDirectoryResponse> {
  const res = await apiFetch('/api/providers/directory');
  return parseJsonResponse<PlatformDirectoryResponse>(res);
}

export async function addProviderKey(payload: {
  platform: string;
  key?: string;
  label?: string;
  base_url?: string;
}): Promise<Record<string, unknown>> {
  const res = await apiFetch('/api/providers/keys', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  return parseJsonResponse<Record<string, unknown>>(res);
}

export async function toggleProviderKey(keyId: number, enabled: boolean): Promise<Record<string, unknown>> {
  const res = await apiFetch(`/api/providers/keys/${keyId}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ enabled }),
  });
  return parseJsonResponse<Record<string, unknown>>(res);
}

export async function togglePlatformKeys(platform: string, enabled: boolean): Promise<Record<string, unknown>> {
  const res = await apiFetch(`/api/providers/platform/${encodeURIComponent(platform)}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ enabled }),
  });
  return parseJsonResponse<Record<string, unknown>>(res);
}

export async function deleteProviderKey(keyId: number): Promise<Record<string, unknown>> {
  const res = await apiFetch(`/api/providers/keys/${keyId}`, { method: 'DELETE' });
  return parseJsonResponse<Record<string, unknown>>(res);
}

export async function checkSingleProviderKey(keyId: number): Promise<{ keyId: number; status: string }> {
  const res = await apiFetch(`/api/providers/keys/${keyId}/check`, { method: 'POST' });
  return parseJsonResponse<{ keyId: number; status: string }>(res);
}

export async function checkAllProvidersAvailability(): Promise<ProviderKeysResponse & { ok: boolean }> {
  const res = await apiFetch('/api/providers/check-availability', { method: 'POST' });
  return parseJsonResponse<ProviderKeysResponse & { ok: boolean }>(res);
}

export async function resetAllProviderCooldowns(): Promise<{ ok: boolean }> {
  const res = await apiFetch('/api/providers/reset-cooldown', { method: 'POST' });
  return parseJsonResponse<{ ok: boolean }>(res);
}

export async function fetchAssistants(): Promise<AssistantProfile[]> {
  const res = await apiFetch('/api/assistants');
  const data = await parseJsonResponse<{ assistants: AssistantProfile[] }>(res);
  return data.assistants || [];
}

export async function fetchMemoryStatus(): Promise<MemoryStatus> {
  const res = await apiFetch('/api/memories/status');
  return parseJsonResponse<MemoryStatus>(res);
}

export async function reconnectMemoryMcp(): Promise<MemoryStatus> {
  const res = await apiFetch('/api/memories/reconnect', { method: 'POST' });
  return parseJsonResponse<MemoryStatus>(res);
}

export async function fetchMemoryNotes(q?: string): Promise<MemoryNoteSummary[]> {
  const query = q && q.trim() ? `?q=${encodeURIComponent(q.trim())}` : '';
  const res = await apiFetch(`/api/memories${query}`);
  const data = await parseJsonResponse<{ notes: MemoryNoteSummary[] }>(res);
  return data.notes || [];
}

function encodeNotePath(notePath: string): string {
  return notePath
    .split('/')
    .map((segment) => encodeURIComponent(segment))
    .join('/');
}

export async function fetchMemoryNote(notePath: string): Promise<MemoryNoteDetail> {
  const res = await apiFetch(`/api/memories/${encodeNotePath(notePath)}`);
  return parseJsonResponse<MemoryNoteDetail>(res);
}

export async function saveMemoryNote(
  notePath: string,
  content: string
): Promise<MemoryNoteDetail> {
  const res = await apiFetch(`/api/memories/${encodeNotePath(notePath)}`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ content }),
  });
  return parseJsonResponse<MemoryNoteDetail>(res);
}

export async function deleteMemoryNote(notePath: string): Promise<void> {
  const res = await apiFetch(`/api/memories/${encodeNotePath(notePath)}`, {
    method: 'DELETE',
  });
  await parseJsonResponse<{ deleted: boolean }>(res);
}

// Task Q: Personal Intelligence & Cross-Chat Memory API
export async function fetchPersonalMemories(params?: {
  q?: string;
  category?: string;
  scope?: string;
}): Promise<PersonalMemoryState> {
  const qs = new URLSearchParams();
  if (params?.q?.trim()) qs.set('q', params.q.trim());
  if (params?.category?.trim()) qs.set('category', params.category.trim());
  if (params?.scope?.trim()) qs.set('scope', params.scope.trim());
  const suffix = qs.toString() ? `?${qs.toString()}` : '';
  const res = await apiFetch(`/api/memories/personal${suffix}`);
  return parseJsonResponse<PersonalMemoryState>(res);
}

export async function createPersonalFact(payload: {
  statement: string;
  category?: string;
  entity_key?: string;
  scope?: string;
  workspace_id?: string | null;
  is_pinned?: boolean;
}): Promise<PersonalMemoryFact> {
  const res = await apiFetch('/api/memories/personal/facts', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  return parseJsonResponse<PersonalMemoryFact>(res);
}

export async function updatePersonalFact(
  factId: string,
  payload: Partial<Pick<PersonalMemoryFact, 'statement' | 'category' | 'entity_key' | 'scope' | 'is_pinned' | 'importance'>>
): Promise<PersonalMemoryFact> {
  const res = await apiFetch(`/api/memories/personal/facts/${encodeURIComponent(factId)}`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  return parseJsonResponse<PersonalMemoryFact>(res);
}

export async function deletePersonalFact(factId: string): Promise<void> {
  const res = await apiFetch(`/api/memories/personal/facts/${encodeURIComponent(factId)}`, {
    method: 'DELETE',
  });
  await parseJsonResponse<{ deleted: boolean }>(res);
}

export async function createPersonalDirective(payload: {
  rule: string;
  target_persona?: string;
  dimension?: string;
  trigger_condition?: string;
  signal_type?: string;
}): Promise<PersonalDirective> {
  const res = await apiFetch('/api/memories/personal/directives', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  return parseJsonResponse<PersonalDirective>(res);
}

export async function approvePersonalDirective(directiveId: string): Promise<PersonalDirective> {
  const res = await apiFetch(
    `/api/memories/personal/directives/${encodeURIComponent(directiveId)}/approve`,
    { method: 'POST' }
  );
  return parseJsonResponse<PersonalDirective>(res);
}

export async function dismissPersonalDirective(directiveId: string): Promise<PersonalDirective> {
  const res = await apiFetch(
    `/api/memories/personal/directives/${encodeURIComponent(directiveId)}/dismiss`,
    { method: 'POST' }
  );
  return parseJsonResponse<PersonalDirective>(res);
}

export async function updatePersonalDirective(
  directiveId: string,
  payload: Partial<Pick<PersonalDirective, 'rule' | 'target_persona' | 'dimension' | 'trigger_condition' | 'status'>>
): Promise<PersonalDirective> {
  const res = await apiFetch(`/api/memories/personal/directives/${encodeURIComponent(directiveId)}`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  return parseJsonResponse<PersonalDirective>(res);
}

export async function deletePersonalDirective(directiveId: string): Promise<void> {
  const res = await apiFetch(`/api/memories/personal/directives/${encodeURIComponent(directiveId)}`, {
    method: 'DELETE',
  });
  await parseJsonResponse<{ deleted: boolean }>(res);
}

export async function resetPersonaDirectives(targetPersona: string): Promise<{ deleted_count: number }> {
  const res = await apiFetch(
    `/api/memories/personal/personas/${encodeURIComponent(targetPersona)}/reset`,
    { method: 'POST' }
  );
  return parseJsonResponse<{ deleted_count: number }>(res);
}

export async function restorePersonalSnapshot(
  snapshotId: string
): Promise<{ restored: boolean; fact_count: number; directive_count: number }> {
  const res = await apiFetch(
    `/api/memories/personal/snapshots/restore/${encodeURIComponent(snapshotId)}`,
    { method: 'POST' }
  );
  return parseJsonResponse<{ restored: boolean; fact_count: number; directive_count: number }>(res);
}

export async function clearAllPersonalMemories(): Promise<{
  cleared: boolean;
  deleted_facts: number;
  deleted_directives: number;
}> {
  const res = await apiFetch('/api/memories/personal', { method: 'DELETE' });
  return parseJsonResponse<{ cleared: boolean; deleted_facts: number; deleted_directives: number }>(res);
}

export async function fetchDerivedMemories(conversationId: string): Promise<DerivedMemoriesResponse> {
  const res = await apiFetch(`/api/conversations/${encodeURIComponent(conversationId)}/derived-memories`);
  return parseJsonResponse<DerivedMemoriesResponse>(res);
}

export async function suppressMemoryForConversation(
  conversationId: string,
  memoryId: string
): Promise<{ suppressed_memory_ids: string[] }> {
  const res = await apiFetch(`/api/conversations/${encodeURIComponent(conversationId)}/suppress-memory`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ memory_id: memoryId }),
  });
  return parseJsonResponse<{ suppressed_memory_ids: string[] }>(res);
}

// Phase 3 & 5: Knowledge & File Vault API
export async function fetchKnowledgeSources(): Promise<KnowledgeSource[]> {
  const res = await apiFetch('/api/knowledge');
  const data = await parseJsonResponse<{ sources: KnowledgeSource[] }>(res);
  return data.sources || [];
}

export async function uploadKnowledgeFile(
  file: File,
  opts?: {
    notebook_id?: number | null;
    conversation_id?: string | null;
    retention_policy?: 'permanent' | 'ephemeral';
  }
): Promise<KnowledgeUploadResponse> {
  const formData = new FormData();
  formData.append('file', file);
  if (opts?.notebook_id != null) {
    formData.append('notebook_id', String(opts.notebook_id));
  }
  if (opts?.conversation_id) {
    formData.append('conversation_id', opts.conversation_id);
  }
  if (opts?.retention_policy) {
    formData.append('retention_policy', opts.retention_policy);
  }
  const res = await apiFetch('/api/knowledge/upload', {
    method: 'POST',
    body: formData,
  });
  return parseJsonResponse<KnowledgeUploadResponse>(res);
}

export async function deleteKnowledgeSource(sourceId: string): Promise<void> {
  const res = await apiFetch(`/api/knowledge/${encodeURIComponent(sourceId)}`, {
    method: 'DELETE',
  });
  await parseJsonResponse<{ deleted: boolean }>(res);
}

export async function fetchRetentionStatus(): Promise<RetentionStatus> {
  const res = await apiFetch('/api/files/retention');
  return parseJsonResponse<RetentionStatus>(res);
}

export async function triggerRetentionSweep(): Promise<Record<string, unknown>> {
  const res = await apiFetch('/api/files/retention/sweep', { method: 'POST' });
  return parseJsonResponse<Record<string, unknown>>(res);
}

// Phase 5: Notebooks API
export async function fetchNotebooks(): Promise<NotebookSummary[]> {
  const res = await apiFetch('/api/notebooks');
  const data = await parseJsonResponse<{ notebooks: NotebookSummary[] }>(res);
  return data.notebooks || [];
}

export async function fetchNotebook(notebookId: number): Promise<NotebookDetail> {
  const res = await apiFetch(`/api/notebooks/${notebookId}`);
  return parseJsonResponse<NotebookDetail>(res);
}

export async function createNotebook(payload: {
  name: string;
  description?: string;
  instructions?: string;
}): Promise<NotebookSummary> {
  const res = await apiFetch('/api/notebooks', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  return parseJsonResponse<NotebookSummary>(res);
}

export async function updateNotebook(
  notebookId: number,
  payload: {
    name?: string;
    description?: string;
    instructions?: string;
  }
): Promise<NotebookDetail> {
  const res = await apiFetch(`/api/notebooks/${notebookId}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  return parseJsonResponse<NotebookDetail>(res);
}

export async function deleteNotebook(
  notebookId: number,
  deleteConversations = false
): Promise<void> {
  const qs = deleteConversations ? '?delete_conversations=true' : '';
  const res = await apiFetch(`/api/notebooks/${notebookId}${qs}`, {
    method: 'DELETE',
  });
  await parseJsonResponse<{ deleted: boolean }>(res);
}

export async function moveConversationToNotebook(
  conversationId: string,
  notebookId: number | null
): Promise<ConversationSummary> {
  const nbSegment = notebookId === null ? 'null' : String(notebookId);
  const res = await apiFetch(
    `/api/notebooks/${nbSegment}/conversations/${encodeURIComponent(conversationId)}`,
    { method: 'POST' }
  );
  const data = await parseJsonResponse<{ conversation: ConversationSummary }>(res);
  return data.conversation;
}

export async function uploadNotebookKnowledgeFile(
  notebookId: number,
  file: File
): Promise<KnowledgeUploadResponse> {
  const formData = new FormData();
  formData.append('file', file);
  const res = await apiFetch(`/api/notebooks/${notebookId}/knowledge/upload`, {
    method: 'POST',
    body: formData,
  });
  return parseJsonResponse<KnowledgeUploadResponse>(res);
}

export async function linkKnowledgeSourceToNotebook(
  notebookId: number,
  sourceId: string
): Promise<KnowledgeSource> {
  const res = await apiFetch(
    `/api/notebooks/${notebookId}/knowledge/${encodeURIComponent(sourceId)}`,
    { method: 'POST' }
  );
  const data = await parseJsonResponse<{ source: KnowledgeSource }>(res);
  return data.source;
}

// Phase 4: Multi-Server MCP Connectors & Tool Approvals API
export async function fetchToolServers(): Promise<ToolServerInfo[]> {
  const res = await apiFetch('/api/tools/servers');
  const data = await parseJsonResponse<{ servers: ToolServerInfo[] }>(res);
  return data.servers || [];
}

export async function toggleToolServer(
  serverId: string,
  enabled: boolean
): Promise<ToolServerInfo> {
  const res = await apiFetch(`/api/tools/servers/${encodeURIComponent(serverId)}/toggle`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ enabled }),
  });
  const data = await parseJsonResponse<{ server: ToolServerInfo }>(res);
  return data.server;
}

export async function reconnectToolServer(
  serverId: string
): Promise<ToolServerInfo> {
  const res = await apiFetch(`/api/tools/servers/${encodeURIComponent(serverId)}/reconnect`, {
    method: 'POST',
  });
  const data = await parseJsonResponse<{ server: ToolServerInfo }>(res);
  return data.server;
}

export async function respondToToolApproval(
  approvalId: string,
  approved: boolean
): Promise<{ approval_id: string; approved: boolean; resolved: boolean }> {
  const res = await apiFetch(`/api/tools/approvals/${encodeURIComponent(approvalId)}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ approved }),
  });
  return parseJsonResponse<{ approval_id: string; approved: boolean; resolved: boolean }>(res);
}

// Phase 6: Background & Scheduled Tasks API
export async function fetchTasks(): Promise<TaskItem[]> {
  const res = await apiFetch('/api/tasks');
  const data = await parseJsonResponse<{ tasks: TaskItem[] }>(res);
  return data.tasks || [];
}

export async function createTask(payload: {
  title: string;
  prompt: string;
  notebook_id?: number | null;
  model?: string;
  agent_mode?: boolean;
  schedule_type?: 'once' | 'interval' | 'cron';
  schedule_expr?: string | null;
  enabled?: boolean;
  run_immediately?: boolean;
}): Promise<{ task: TaskItem; run: TaskRun | null }> {
  const res = await apiFetch('/api/tasks', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  return parseJsonResponse<{ task: TaskItem; run: TaskRun | null }>(res);
}

export async function updateTask(
  taskId: string,
  payload: {
    title?: string;
    prompt?: string;
    notebook_id?: number | null;
    clear_notebook?: boolean;
    model?: string;
    agent_mode?: boolean;
    schedule_type?: 'once' | 'interval' | 'cron';
    schedule_expr?: string | null;
    enabled?: boolean;
  }
): Promise<TaskItem> {
  const res = await apiFetch(`/api/tasks/${encodeURIComponent(taskId)}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  const data = await parseJsonResponse<{ task: TaskItem }>(res);
  return data.task;
}

export async function deleteTask(taskId: string): Promise<void> {
  const res = await apiFetch(`/api/tasks/${encodeURIComponent(taskId)}`, {
    method: 'DELETE',
  });
  await parseJsonResponse<{ deleted: boolean }>(res);
}

export async function runTaskNow(taskId: string): Promise<{ task: TaskItem; run: TaskRun }> {
  const res = await apiFetch(`/api/tasks/${encodeURIComponent(taskId)}/run`, {
    method: 'POST',
  });
  return parseJsonResponse<{ task: TaskItem; run: TaskRun }>(res);
}

export async function cancelTaskRun(
  taskId: string
): Promise<{ cancelled: boolean; task: TaskItem }> {
  const res = await apiFetch(`/api/tasks/${encodeURIComponent(taskId)}/cancel`, {
    method: 'POST',
  });
  return parseJsonResponse<{ cancelled: boolean; task: TaskItem }>(res);
}

export async function fetchTaskRuns(taskId: string): Promise<TaskRun[]> {
  const res = await apiFetch(`/api/tasks/${encodeURIComponent(taskId)}/runs`);
  const data = await parseJsonResponse<{ runs: TaskRun[] }>(res);
  return data.runs || [];
}

export async function fetchTaskPendingApprovals(): Promise<ToolApprovalRequest[]> {
  const res = await apiFetch('/api/tasks/pending-approvals');
  const data = await parseJsonResponse<{ approvals: ToolApprovalRequest[] }>(res);
  return data.approvals || [];
}

export interface DashboardCounts {
  conversations: number;
  notebooks: number;
  memory_notes: number;
  vault_files: number;
  active_tasks: number;
  pending_approvals: number;
}

export interface DashboardTerminalIsolation {
  configured_mode: 'local' | 'docker' | 'wsl' | 'auto' | string;
  effective_mode: 'local' | 'docker' | 'wsl' | 'unavailable' | string;
  docker_available: boolean;
  wsl_available: boolean;
}

export interface TerminalIsolationStatus extends DashboardTerminalIsolation {
  docker_image: string;
  docker_network: string;
  wsl_distro: string;
  reason: string;
  degraded_to_local?: boolean;
  recovery_required?: boolean;
}

export interface DashboardHealth {
  backend: string;
  version: string;
  router: 'online' | 'offline' | string;
  mcp_servers: {
    enabled: number;
    connected: number;
    total: number;
  };
  terminal_isolation?: DashboardTerminalIsolation;
}

export interface DashboardRecentNotebook {
  id: number;
  name: string;
  description: string;
  chat_count: number;
  file_count: number;
  updated_at: string;
}

export interface DashboardRecentConversation {
  id: string;
  title: string;
  notebook_id: number | null;
  notebook_name: string | null;
  updated_at: string;
  message_count: number;
}

export interface DashboardRecentTask {
  id: string;
  name: string;
  schedule_type: string;
  enabled: boolean;
  last_status: string;
  next_run_at: string | null;
  last_run_at: string | null;
}

export interface DashboardSummary {
  counts: DashboardCounts;
  health: DashboardHealth;
  recent_notebooks: DashboardRecentNotebook[];
  recent_conversations: DashboardRecentConversation[];
  recent_tasks: DashboardRecentTask[];
}

export async function fetchDashboardSummary(refresh = false): Promise<DashboardSummary> {
  const url = refresh ? '/api/dashboard/summary?refresh=true' : '/api/dashboard/summary';
  const res = await apiFetch(url);
  return parseJsonResponse<DashboardSummary>(res);
}

export async function fetchTerminalStatus(refresh = false): Promise<TerminalIsolationStatus> {
  const url = refresh ? '/api/terminal/status?refresh=true' : '/api/terminal/status';
  const res = await apiFetch(url);
  return parseJsonResponse<TerminalIsolationStatus>(res);
}

export async function fetchConversations(): Promise<ConversationSummary[]> {
  const res = await apiFetch('/api/conversations');
  const data = await parseJsonResponse<{ conversations: ConversationSummary[] }>(res);
  return data.conversations || [];
}

export async function fetchConversation(
  id: string,
  opts?: { beforeId?: number | null; limit?: number | null }
): Promise<ConversationDetail> {
  const params = new URLSearchParams();
  if (opts?.beforeId != null) params.set('before_id', String(opts.beforeId));
  if (opts?.limit != null) params.set('limit', String(opts.limit));
  const qs = params.toString();
  const res = await apiFetch(
    `/api/conversations/${encodeURIComponent(id)}${qs ? `?${qs}` : ''}`
  );
  return parseJsonResponse<ConversationDetail>(res);
}

export async function fetchConversationMessagesPage(
  id: string,
  opts?: { beforeId?: number | null; limit?: number }
): Promise<PaginatedMessagesResponse> {
  const params = new URLSearchParams();
  if (opts?.beforeId != null) params.set('before_id', String(opts.beforeId));
  if (opts?.limit != null) params.set('limit', String(opts.limit));
  const qs = params.toString();
  const res = await apiFetch(
    `/api/conversations/${encodeURIComponent(id)}/messages${qs ? `?${qs}` : ''}`
  );
  return parseJsonResponse<PaginatedMessagesResponse>(res);
}

export async function createConversation(
  title = 'New Conversation',
  assistant = 'auto',
  notebookId?: number | null
): Promise<ConversationDetail> {
  const res = await apiFetch('/api/conversations', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      title,
      assistant,
      notebook_id: notebookId ?? null,
    }),
  });
  return parseJsonResponse<ConversationDetail>(res);
}

export async function renameConversation(
  id: string,
  title: string
): Promise<ConversationSummary> {
  const res = await apiFetch(`/api/conversations/${encodeURIComponent(id)}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ title }),
  });
  return parseJsonResponse<ConversationSummary>(res);
}

export async function deleteConversation(
  id: string,
  opts?: { deleteDerivedMemories?: boolean }
): Promise<void> {
  const qs = opts?.deleteDerivedMemories ? '?delete_derived_memories=true' : '';
  const res = await apiFetch(`/api/conversations/${encodeURIComponent(id)}${qs}`, {
    method: 'DELETE',
  });
  await parseJsonResponse<{ deleted: boolean }>(res);
}

export async function stopGeneration(conversationId: string): Promise<void> {
  await apiFetch('/api/chat/stop', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ conversation_id: conversationId }),
  });
}

async function consumeSSE(
  res: Response,
  callbacks: StreamCallbacks
): Promise<void> {
  if (!res.ok) {
    const text = await res.text().catch(() => '');
    throw new Error(text || `HTTP ${res.status}`);
  }
  if (!res.body) {
    throw new Error('Streaming response body unavailable');
  }

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';

  const dispatchBlock = (block: string) => {
    const lines = block.split(/\r?\n/);
    let eventName = 'message';
    const dataLines: string[] = [];

    for (const line of lines) {
      if (line.startsWith('event:')) {
        eventName = line.slice(6).trim();
      } else if (line.startsWith('data:')) {
        dataLines.push(line.slice(5).trim());
      }
    }

    if (dataLines.length === 0) return;
    const rawData = dataLines.join('\n');
    let parsed: Record<string, unknown>;
    try {
      parsed = JSON.parse(rawData);
    } catch {
      return;
    }

    if (eventName === 'conversation') {
      callbacks.onConversation?.(
        parsed as {
          conversation_id: string;
          user_message_id: number;
          notebook_id?: number | null;
          images?: ImageAttachment[];
          attached_files?: AttachedFileMeta[];
        }
      );
    } else if (eventName === 'sources') {
      const ragList = Array.isArray(parsed.sources)
        ? (parsed.sources as RagSourceCitation[]).filter(
            (s) => s && typeof (s as unknown as Record<string, unknown>).source_id === 'string'
          )
        : [];
      const webList = Array.isArray(parsed.web_sources)
        ? (parsed.web_sources as WebSourceCitation[])
        : Array.isArray(parsed.sources)
        ? (parsed.sources as unknown as WebSourceCitation[]).filter(
            (s) => s && typeof s.url === 'string' && !('source_id' in s)
          )
        : [];
      callbacks.onSources?.({
        sources: ragList,
        web_sources: webList.length > 0 ? webList : undefined,
      });
    } else if (eventName === 'meta') {
      callbacks.onMeta?.({
        routed_via: typeof parsed.routed_via === 'string' ? parsed.routed_via : null,
        mode: typeof parsed.mode === 'string' ? parsed.mode : undefined,
        auto_mode: typeof parsed.auto_mode === 'boolean' ? parsed.auto_mode : undefined,
        mode_reason: typeof parsed.mode_reason === 'string' ? parsed.mode_reason : undefined,
        routing_tier: typeof parsed.routing_tier === 'string' ? parsed.routing_tier : undefined,
        escalated: typeof parsed.escalated === 'boolean' ? parsed.escalated : undefined,
      });
    } else if (eventName === 'delta') {
      callbacks.onDelta?.(parsed as { content?: string; reasoning?: string });
    } else if (eventName === 'plan_update') {
      if (Array.isArray(parsed.steps)) {
        callbacks.onPlanUpdate?.({ steps: parsed.steps as AgentPlanStep[] });
      }
    } else if (eventName === 'research_progress') {
      callbacks.onResearchProgress?.({
        stage: String(parsed.stage || 'planning'),
        message: String(parsed.message || ''),
        queries: Array.isArray(parsed.queries) ? (parsed.queries as string[]) : [],
        sources: Array.isArray(parsed.sources) ? (parsed.sources as ResearchSourceItem[]) : [],
        source_count: typeof parsed.source_count === 'number' ? parsed.source_count : 0,
        wave: typeof parsed.wave === 'number' ? parsed.wave : undefined,
        max_waves: typeof parsed.max_waves === 'number' ? parsed.max_waves : undefined,
        scanned_count: typeof parsed.scanned_count === 'number' ? parsed.scanned_count : undefined,
        warnings: Array.isArray(parsed.warnings) ? (parsed.warnings as string[]) : undefined,
      });
    } else if (eventName === 'research_plan') {
      callbacks.onResearchPlan?.(parsed as unknown as ResearchPlan);
    } else if (eventName === 'research_report') {
      callbacks.onResearchReport?.(parsed as unknown as ResearchReport);
    } else if (eventName === 'browser_state') {
      callbacks.onBrowserState?.(parsed as unknown as BrowserLiveState);
    } else if (eventName === 'memory_applied') {
      callbacks.onMemoryApplied?.({
        memories: Array.isArray(parsed.memories) ? (parsed.memories as AppliedMemoryItem[]) : [],
        token_estimate: typeof parsed.token_estimate === 'number' ? parsed.token_estimate : undefined,
      });
    } else if (eventName === 'memory_captured') {
      callbacks.onMemoryCaptured?.({
        conversation_id: typeof parsed.conversation_id === 'string' ? parsed.conversation_id : undefined,
        user_message_id: typeof parsed.user_message_id === 'number' ? parsed.user_message_id : null,
        captured_facts: Array.isArray(parsed.captured_facts)
          ? (parsed.captured_facts as CapturedMemoriesSummary['captured_facts'])
          : [],
        pending_directives: Array.isArray(parsed.pending_directives)
          ? (parsed.pending_directives as CapturedMemoriesSummary['pending_directives'])
          : [],
        active_directives: Array.isArray(parsed.active_directives)
          ? (parsed.active_directives as CapturedMemoriesSummary['active_directives'])
          : [],
      });
    } else if (eventName === 'tool_approval_required' || eventName === 'approval_required') {
      callbacks.onToolApprovalRequired?.({
        approval_id: String(parsed.approval_id || ''),
        tool_call_id: String(parsed.tool_call_id || ''),
        server_id: String(parsed.server_id || ''),
        tool_name: String(parsed.tool_name || ''),
        display_name: String(parsed.display_name || parsed.tool_name || ''),
        arguments:
          parsed.arguments && typeof parsed.arguments === 'object'
            ? (parsed.arguments as Record<string, unknown>)
            : {},
        reason: String(parsed.reason || 'Requires confirmation before executing.'),
        summary: typeof parsed.summary === 'string' ? parsed.summary : undefined,
        isolation_backend:
          typeof parsed.isolation_backend === 'string' ? parsed.isolation_backend : undefined,
        docker_network:
          typeof parsed.docker_network === 'string' ? parsed.docker_network : undefined,
      });
    } else if (eventName === 'status') {
      callbacks.onStatus?.({
        stage: typeof parsed.stage === 'string' ? parsed.stage : undefined,
        message: typeof parsed.message === 'string' ? parsed.message : undefined,
        auto_web_search: Boolean(parsed.auto_web_search),
        source_count: typeof parsed.source_count === 'number' ? parsed.source_count : undefined,
      });
    } else if (eventName === 'model_switch') {
      callbacks.onModelSwitch?.({
        from_model: typeof parsed.from_model === 'string' ? parsed.from_model : undefined,
        to_model: typeof parsed.to_model === 'string' ? parsed.to_model : undefined,
        reason: typeof parsed.reason === 'string' ? parsed.reason : undefined,
        message: typeof parsed.message === 'string' ? parsed.message : undefined,
      });
    } else if (eventName === 'partial_saved') {
      callbacks.onPartialSaved?.({
        conversation_id: String(parsed.conversation_id || ''),
        message_id: typeof parsed.message_id === 'number' ? parsed.message_id : null,
        incomplete: Boolean(parsed.incomplete),
        incomplete_reason:
          typeof parsed.incomplete_reason === 'string' ? parsed.incomplete_reason : null,
        resume_available: Boolean(parsed.resume_available ?? parsed.incomplete),
      });
    } else if (eventName === 'tool_start') {
      callbacks.onToolStart?.({
        id: String(parsed.id || ''),
        name: String(parsed.name || 'tool'),
        arguments:
          parsed.arguments && typeof parsed.arguments === 'object'
            ? (parsed.arguments as Record<string, unknown>)
            : {},
        args_preview:
          typeof parsed.args_preview === 'string' ? parsed.args_preview : undefined,
      });
    } else if (eventName === 'tool_result') {
      callbacks.onToolResult?.({
        id: String(parsed.id || ''),
        name: String(parsed.name || 'tool'),
        summary: String(parsed.summary || ''),
        ok: Boolean(parsed.ok),
        result_preview:
          typeof parsed.result_preview === 'string' ? parsed.result_preview : undefined,
        error_message:
          typeof parsed.error_message === 'string' ? parsed.error_message : undefined,
        denied: Boolean(parsed.denied),
        images: Array.isArray(parsed.images)
          ? (parsed.images as ImageAttachment[])
          : undefined,
      });
    } else if (eventName === 'new_thread_created') {
      callbacks.onNewThreadCreated?.({
        conversation_id: String(parsed.conversation_id || ''),
        title: String(parsed.title || 'New Conversation'),
        assistant: typeof parsed.assistant === 'string' ? parsed.assistant : undefined,
        notebook_id: typeof parsed.notebook_id === 'number' ? parsed.notebook_id : null,
      });
    } else if (eventName === 'memory_updated') {
      callbacks.onMemoryUpdated?.({
        conversation_id: typeof parsed.conversation_id === 'string' ? parsed.conversation_id : undefined,
        tool: typeof parsed.tool === 'string' ? parsed.tool : undefined,
        title: String(parsed.title || 'Memory'),
        summary: String(parsed.summary || ''),
      });
    } else if (eventName === 'title' || eventName === 'conversation_title') {
      callbacks.onTitle?.(
        parsed as { conversation_id: string; title: string }
      );
    } else if (eventName === 'done') {
      streamDoneReceived = true;
      callbacks.onDone?.(
        parsed as {
          conversation_id: string;
          message_id: number | null;
          routed_via: string | null;
          mode?: string;
          auto_mode?: boolean;
          stopped: boolean;
          incomplete?: boolean;
          incomplete_reason?: string | null;
          resume_available?: boolean;
          images?: ImageAttachment[];
        }
      );
    } else if (eventName === 'error') {
      callbacks.onError?.(
        typeof parsed.error === 'string' ? parsed.error : 'Stream error'
      );
    }
  };

  let streamDoneReceived = false;
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });

    let sepIndex: number;
    while ((sepIndex = buffer.search(/\r?\n\r?\n/)) !== -1) {
      const block = buffer.slice(0, sepIndex);
      const match = buffer.slice(sepIndex).match(/^\r?\n\r?\n/);
      buffer = buffer.slice(sepIndex + (match ? match[0].length : 2));
      if (block.trim()) {
        dispatchBlock(block);
        if (streamDoneReceived) {
          void reader.cancel().catch(() => {});
          return;
        }
      }
    }
  }

  if (buffer.trim() && !streamDoneReceived) {
    dispatchBlock(buffer);
  }
}

export async function fetchActiveStreamIds(): Promise<string[]> {
  try {
    const res = await apiFetch('/api/chat/streams/active');
    if (!res.ok) return [];
    const data = await parseJsonResponse<{ active_conversation_ids?: string[] }>(res);
    return Array.isArray(data.active_conversation_ids) ? data.active_conversation_ids : [];
  } catch {
    return [];
  }
}

export async function fetchConversationPendingApprovals(
  conversationId: string
): Promise<ToolApprovalRequest[]> {
  try {
    const res = await apiFetch(
      `/api/tasks/pending-approvals?conversation_id=${encodeURIComponent(conversationId)}`
    );
    if (!res.ok) return [];
    const data = await parseJsonResponse<{ approvals?: ToolApprovalRequest[] }>(res);
    return Array.isArray(data.approvals) ? data.approvals : [];
  } catch {
    return [];
  }
}

export async function streamContinueMessage(
  payload: {
    conversation_id: string;
    message_id?: number | null;
    model?: string;
    assistant?: string;
  },
  callbacks: StreamCallbacks,
  signal?: AbortSignal
): Promise<void> {
  const res = await apiFetch('/api/chat/continue', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Accept: 'text/event-stream' },
    body: JSON.stringify(payload),
    signal,
  });
  await consumeSSE(res, callbacks);
}

export async function resumeChatStream(
  conversationId: string,
  callbacks: StreamCallbacks,
  signal?: AbortSignal,
  afterSeq = 0
): Promise<boolean> {
  const qs = afterSeq > 0 ? `?after_seq=${encodeURIComponent(String(afterSeq))}` : '';
  const res = await apiFetch(
    `/api/chat/streams/${encodeURIComponent(conversationId)}${qs}`,
    {
      method: 'GET',
      headers: { Accept: 'text/event-stream' },
      signal,
    }
  );
  if (res.status === 404) {
    return false;
  }
  await consumeSSE(res, callbacks);
  return true;
}

// Phase 8: Cross-Chat FTS5 Search & Markdown/PDF Export API
export async function searchMessages(
  query: string,
  opts?: { limit?: number; notebook_id?: number | null; signal?: AbortSignal }
): Promise<SearchMessageHit[]> {
  const trimmed = query.trim();
  if (!trimmed) return [];
  const params = new URLSearchParams({ q: trimmed });
  if (opts?.limit != null) params.set('limit', String(opts.limit));
  if (opts?.notebook_id != null) params.set('notebook_id', String(opts.notebook_id));
  const res = await apiFetch(`/api/search/messages?${params.toString()}`, {
    signal: opts?.signal,
  });
  const data = await parseJsonResponse<{ results: SearchMessageHit[] }>(res);
  return data.results || [];
}

export function getConversationExportUrl(
  conversationId: string,
  format: 'md' | 'pdf'
): string {
  return resolveApiUrl(
    `/api/conversations/${encodeURIComponent(conversationId)}/export?format=${format}`
  );
}

export function getNotebookExportUrl(
  notebookId: number,
  format: 'md' | 'pdf'
): string {
  return resolveApiUrl(`/api/notebooks/${notebookId}/export?format=${format}`);
}

export async function fetchConversationExportHtml(
  conversationId: string
): Promise<{ html: string; filename: string }> {
  const res = await apiFetch(
    `/api/conversations/${encodeURIComponent(conversationId)}/export?format=pdf`
  );
  if (!res.ok) {
    throw new Error(`Failed to fetch conversation PDF export (${res.status})`);
  }
  const filename = res.headers.get('X-OpenSolen-Export-Filename') || 'opensolen-chat.pdf';
  const html = await res.text();
  return { html, filename };
}

export async function fetchNotebookExportHtml(
  notebookId: number
): Promise<{ html: string; filename: string }> {
  const res = await apiFetch(`/api/notebooks/${notebookId}/export?format=pdf`);
  if (!res.ok) {
    throw new Error(`Failed to fetch notebook PDF export (${res.status})`);
  }
  const filename = res.headers.get('X-OpenSolen-Export-Filename') || 'opensolen-notebook.pdf';
  const html = await res.text();
  return { html, filename };
}

// Phase 9: Multimodal Image Upload & One-Click Memory Extraction API
export async function uploadImageFile(file: File): Promise<ImageAttachment> {
  const formData = new FormData();
  formData.append('file', file);
  const res = await apiFetch('/api/files/upload-image', {
    method: 'POST',
    body: formData,
  });
  return parseJsonResponse<ImageAttachment>(res);
}

export async function extractConversationMemory(
  conversationId: string
): Promise<MemoryExtractionProposal> {
  const res = await apiFetch(
    `/api/conversations/${encodeURIComponent(conversationId)}/extract-memory`,
    { method: 'POST' }
  );
  return parseJsonResponse<MemoryExtractionProposal>(res);
}

// Phase 10: Message Branching & Deep Research API
export async function selectConversationBranch(
  conversationId: string,
  messageId: number
): Promise<BranchSelectResponse> {
  const res = await apiFetch(
    `/api/conversations/${encodeURIComponent(conversationId)}/branch`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ message_id: messageId }),
    }
  );
  return parseJsonResponse<BranchSelectResponse>(res);
}

export async function saveResearchToNotebook(payload: {
  title: string;
  content: string;
  notebook_id?: number | null;
  new_notebook_name?: string | null;
}): Promise<SaveResearchResponse> {
  const res = await apiFetch('/api/research/save-to-notebook', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  return parseJsonResponse<SaveResearchResponse>(res);
}

export async function streamChat(
  params: {
    conversation_id?: string | null;
    notebook_id?: number | null;
    message: string;
    model?: string;
    assistant?: string;
    deep_think?: boolean;
    agent_mode?: boolean;
    web_search?: boolean;
    deep_research?: boolean;
    deep_research_plan_only?: boolean;
    escalate?: boolean;
    knowledge_source_ids?: string[];
    attached_files?: AttachedFileMeta[];
    search_all_documents?: boolean;
    image_file_ids?: string[];
    incognito?: boolean;
    browser_open?: boolean;
    browser_url?: string;
  },
  callbacks: StreamCallbacks,
  signal?: AbortSignal
): Promise<void> {
  const res = await apiFetch('/api/chat/stream', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(params),
    signal,
  });
  await consumeSSE(res, callbacks);
}

export async function streamExecuteResearchPlan(
  payload: {
    conversation_id: string;
    plan_id: string;
    message_id?: number | null;
    steps?: ResearchPlanStep[];
    additional_instructions?: string;
    depth_tier?: 'focused' | 'comprehensive' | 'exhaustive';
    model?: string;
    escalate?: boolean;
  },
  callbacks: StreamCallbacks,
  signal?: AbortSignal
): Promise<void> {
  const res = await apiFetch('/api/research/execute', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Accept: 'text/event-stream' },
    body: JSON.stringify(payload),
    signal,
  });
  await consumeSSE(res, callbacks);
}

export async function exportResearchReport(payload: {
  title: string;
  markdown: string;
  used_sources?: WebSourceCitation[];
  browsed_sources?: WebSourceCitation[];
  completed_at?: string;
  budget?: ResearchBudgetSummary;
  format: 'md' | 'txt' | 'html';
  pdf_mode?: boolean;
}): Promise<{ content: string; filename: string; contentType: string }> {
  const res = await apiFetch('/api/research/export', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    throw new Error(`Failed to export research report (${res.status})`);
  }
  const content = await res.text();
  const fallbackExt = payload.format === 'html' ? 'pdf' : payload.format;
  const filename =
    res.headers.get('X-OpenSolen-Export-Filename') ||
    `opensolen-research-report.${fallbackExt}`;
  const contentType = res.headers.get('Content-Type') || 'text/plain; charset=utf-8';
  return { content, filename, contentType };
}

export async function streamRegenerate(
  params: {
    conversation_id: string;
    message_id?: number;
    model?: string;
    assistant?: string;
    deep_think?: boolean;
    escalate?: boolean;
    knowledge_source_ids?: string[];
    search_all_documents?: boolean;
  },
  callbacks: StreamCallbacks,
  signal?: AbortSignal
): Promise<void> {
  const res = await apiFetch('/api/chat/regenerate', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ ...params, stream: true }),
    signal,
  });
  await consumeSSE(res, callbacks);
}

export async function streamEditMessage(
  params: {
    conversation_id: string;
    message_id: number;
    content: string;
    model?: string;
    assistant?: string;
    deep_think?: boolean;
    escalate?: boolean;
    knowledge_source_ids?: string[];
    search_all_documents?: boolean;
  },
  callbacks: StreamCallbacks,
  signal?: AbortSignal
): Promise<void> {
  const res = await apiFetch('/api/chat/edit', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ ...params, stream: true }),
    signal,
  });
  await consumeSSE(res, callbacks);
}

// v1.7: 100% Offline Local Neural TTS API (Kokoro EN + Piper FA + optional Edge/Browser fallback)
export interface TTSVoiceOption {
  id: string;
  label: string;
  description: string;
  lang?: string;
  language?: string;
  gender?: string;
  engine?: string;
  available?: boolean;
}

export interface TTSModelsReady {
  kokoro: boolean;
  piper_fa: boolean;
}

export interface TTSVoicesResponse {
  provider: string;
  default_voice: string;
  default_voice_fa: string;
  models_ready?: TTSModelsReady;
  voices: TTSVoiceOption[];
}

export interface SynthesizedSpeechResult {
  blob: Blob;
  engine: string | null;
  voice: string | null;
}

export class TTSSynthesisApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.name = 'TTSSynthesisApiError';
    this.status = status;
  }
}

export async function fetchTTSVoices(signal?: AbortSignal): Promise<TTSVoicesResponse> {
  const res = await apiFetch('/api/tts/voices', { signal });
  return parseJsonResponse<TTSVoicesResponse>(res);
}

export async function synthesizeSpeech(params: {
  text: string;
  voice?: string;
  rate?: number;
  signal?: AbortSignal;
}): Promise<SynthesizedSpeechResult> {
  const res = await apiFetch('/api/tts/speak', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      text: params.text,
      voice: params.voice ?? 'auto',
      rate: params.rate ?? 1.0,
    }),
    signal: params.signal,
  });

  if (!res.ok) {
    let detail = `TTS synthesis failed (${res.status})`;
    try {
      const data = await res.json();
      if (typeof data?.detail === 'string' && data.detail.trim()) {
        detail = data.detail;
      }
    } catch {
      // Non-JSON error body
    }
    throw new TTSSynthesisApiError(detail, res.status);
  }

  const blob = await res.blob();
  const engine =
    typeof res.headers?.get === 'function' ? res.headers.get('X-OpenSolen-TTS-Engine') : null;
  const voice =
    typeof res.headers?.get === 'function' ? res.headers.get('X-TTS-Voice') : null;
  return { blob, engine, voice };
}

// ===========================================================================
// Milestone 4.2: Onboarding, Optional Packs, 8-Tab Settings, Personas, Backup & Vault
// ===========================================================================

export interface OnboardingStatus {
  completed: boolean;
  skipped_demo: boolean;
  onboarding_path: string;
  default_model: string;
  quick_model: string;
  configured_providers: string[];
}

export interface HostProbesResponse {
  recommended_path: 'local' | 'free_router' | string;
  probes: {
    ollama: { available: boolean; models: string[]; base_url: string };
    lmstudio: { available: boolean; models: string[]; base_url: string };
    docker: { available: boolean };
    wsl2: { available: boolean; default_distro: string | null };
    tailscale: { available: boolean; hostname: string | null; https_ready: boolean };
  };
  timeout_ms: number;
}

export interface ProviderPrivacyDisclosure {
  provider: string;
  label: string;
  data_locality: 'cloud' | 'local_only' | 'custom' | string;
  trains_on_free_tier: boolean;
  summary: string;
  privacy_settings_url?: string;
}

export interface ValidateKeyResponse {
  valid: boolean;
  provider: string;
  models: string[];
  policy_blocked: boolean;
  privacy_settings_url?: string;
  message: string;
  privacy_disclosure: ProviderPrivacyDisclosure;
}

export interface CompleteOnboardingPayload {
  skipped_demo?: boolean;
  onboarding_path?: string;
  active_provider?: string;
  available_models?: string[];
  default_model?: string;
  quick_model?: string;
  api_keys?: Record<string, string>;
  custom_base_url?: string;
  custom_provider_name?: string;
  theme?: string;
  density?: string;
  language?: string;
  workspace_dir?: string;
}

export interface CompleteOnboardingResponse {
  completed: boolean;
  skipped_demo: boolean;
  onboarding_path: string;
  default_model: string;
  quick_model: string;
  restart_required: boolean;
  restart_reasons: string[];
  settings: SettingsPayload;
}

export async function getOnboardingStatus(): Promise<OnboardingStatus> {
  const res = await apiFetch('/api/onboarding/status');
  return parseJsonResponse<OnboardingStatus>(res);
}

export async function getOnboardingProbes(): Promise<HostProbesResponse> {
  const res = await apiFetch('/api/onboarding/probes');
  return parseJsonResponse<HostProbesResponse>(res);
}

export async function validateProviderKey(payload: {
  api_key: string;
  provider?: string;
  base_url?: string;
}): Promise<ValidateKeyResponse> {
  const res = await apiFetch('/api/onboarding/validate-key', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  return parseJsonResponse<ValidateKeyResponse>(res);
}

export async function completeOnboarding(
  payload: CompleteOnboardingPayload
): Promise<CompleteOnboardingResponse> {
  const res = await apiFetch('/api/onboarding/complete', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  return parseJsonResponse<CompleteOnboardingResponse>(res);
}

// --- Tier 2 Optional Packs ---

export type PackStatus =
  | 'not_installed'
  | 'queued'
  | 'downloading'
  | 'paused'
  | 'verifying'
  | 'extracting'
  | 'installed'
  | 'failed'
  | 'cancelled'
  | string;

export interface PackItem {
  id: string;
  name: string;
  description: string;
  category: string;
  license: string;
  expected_bytes: number;
  unpacked_bytes?: number;
  archive_format?: string;
  download_url?: string;
  sha256?: string;
  verified_executables?: Record<string, string>;
  license_notice?: string;
  provenance_notice?: string;
  model_card?: Record<string, unknown>;
  installed: boolean;
  status: PackStatus;
  bytes_downloaded: number;
  total_bytes: number;
  progress_pct: number;
  status_detail?: string | null;
  error?: string | null;
  updated_at?: string | null;
}

export interface PackDiskStatus {
  total_bytes: number;
  used_bytes: number;
  free_bytes: number;
  reserve_bytes: number;
}

export interface PacksListResponse {
  manifest_version: number;
  packs: PackItem[];
  disk: PackDiskStatus;
}

export async function listPacks(): Promise<PacksListResponse> {
  const res = await apiFetch('/api/packs');
  return parseJsonResponse<PacksListResponse>(res);
}

export async function installPack(packId: string): Promise<Record<string, unknown>> {
  const res = await apiFetch(`/api/packs/${encodeURIComponent(packId)}/install`, {
    method: 'POST',
  });
  return parseJsonResponse<Record<string, unknown>>(res);
}

export async function pausePack(packId: string): Promise<Record<string, unknown>> {
  const res = await apiFetch(`/api/packs/${encodeURIComponent(packId)}/pause`, {
    method: 'POST',
  });
  return parseJsonResponse<Record<string, unknown>>(res);
}

export async function resumePack(packId: string): Promise<Record<string, unknown>> {
  const res = await apiFetch(`/api/packs/${encodeURIComponent(packId)}/resume`, {
    method: 'POST',
  });
  return parseJsonResponse<Record<string, unknown>>(res);
}

export async function cancelPack(packId: string): Promise<Record<string, unknown>> {
  const res = await apiFetch(`/api/packs/${encodeURIComponent(packId)}/cancel`, {
    method: 'POST',
  });
  return parseJsonResponse<Record<string, unknown>>(res);
}

export async function uninstallPack(packId: string): Promise<Record<string, unknown>> {
  const res = await apiFetch(`/api/packs/${encodeURIComponent(packId)}`, {
    method: 'DELETE',
  });
  return parseJsonResponse<Record<string, unknown>>(res);
}

export async function verifyPack(packId: string): Promise<{
  pack_id: string;
  verified: boolean;
  verified_executables: Record<string, string>;
}> {
  const res = await apiFetch(`/api/packs/${encodeURIComponent(packId)}/verify`, {
    method: 'POST',
  });
  return parseJsonResponse<{
    pack_id: string;
    verified: boolean;
    verified_executables: Record<string, string>;
  }>(res);
}

// --- 8-Tab Settings, Diagnostics, Search Test & About ---

export interface MaskedSecretStatus {
  configured: boolean;
  last4: string | null;
  key_count?: number;
}

export interface SettingsPayload {
  schema_version?: number;
  user_display_name?: string;
  general: {
    theme: 'dark' | 'light' | 'system' | string;
    palette?: 'atelier-clay' | 'doomsday-parchment' | string;
    density: 'comfortable' | 'compact' | string;
    chat_width?: 'default' | 'wide' | 'full' | string;
    font_scale?: 'sm' | 'md' | 'lg' | string;
    language: 'auto' | 'ltr' | 'rtl' | string;
    user_display_name?: string;
    simplify_chat_controls?: boolean;
    developer_mode?: boolean;
    workspace_dir: string;
    recent_workspace_folders?: string[];
    onboarding_completed: boolean;
    skipped_demo: boolean;
    onboarding_path: string;
  };
  models: {
    default_model: string;
    quick_model: string;
    model_routing_enabled: boolean;
    auto_check_cooldowns?: boolean;
    active_provider: string;
    ollama_base_url: string;
    lmstudio_base_url: string;
    custom_provider_name: string;
    custom_base_url: string;
    model_routes?: Record<string, string>;
  };
  voice: {
    tts_provider: string;
    tts_default_en_voice: string;
    tts_default_fa_voice: string;
    tts_idle_ttl_seconds: number;
    tts_auto_read: boolean;
    tts_rate?: number;
  };
  packs: {
    rag_enabled: boolean;
    rag_top_k: number;
    rag_max_distance: number;
    playwright_enabled: boolean;
    pdf_direct_read_max_tokens: number;
  };
  connectors: {
    search_provider: 'duckduckgo' | 'you' | 'searxng' | 'tavily' | 'brave' | string;
    duckduckgo_label: string;
    searxng_url: string;
    terminal_isolation_mode: 'auto' | 'docker' | 'wsl' | 'local' | string;
    terminal_docker_image: string;
    terminal_docker_network: string;
    terminal_wsl_distro: string;
    mcp_servers_readonly: boolean;
  };
  privacy: {
    remote_access_enabled: boolean;
    opensolen_host: string;
    opensolen_port: number;
    opensolen_tailscale_hostname: string;
    opensolen_lan_host: string;
    opensolen_auth_localhost_bypass: boolean;
    telemetry_enabled: boolean;
    catalog_sync_disabled: boolean;
    free_tier_reminders?: boolean;
    cross_chat_memory_enabled?: boolean;
    personal_intelligence_enabled?: boolean;
    memory_workspace_strict?: boolean;
  };
  data: {
    chat_attachment_ttl_days: number;
    memory_watcher_enabled: boolean;
    memory_vector_enabled: boolean;
    memory_auto_approve_writes: boolean;
    auto_backup_enabled: boolean;
  };
  updates?: {
    auto_check: boolean;
    auto_download: boolean;
    last_checked_at: string | null;
  };
  about: {
    catalog_sync_disabled: boolean;
    telemetry_enabled: boolean;
  };
  secrets: Record<string, MaskedSecretStatus>;
  router_sync?: {
    available: boolean;
    platforms: string[];
    platform_counts?: Record<string, number>;
  };
}

export interface ImportKeyPreviewItem {
  provider: string;
  provider_label?: string;
  masked_key: string;
  status: 'ready' | 'imported' | string;
}

export interface ImportKeysResponse {
  dry_run: boolean;
  imported_count: number;
  detected_count: number;
  providers: string[];
  items: ImportKeyPreviewItem[];
  skipped: Array<{ source: string; reason: string }>;
  router_sync?: {
    synced: boolean;
    synced_platforms?: string[];
    synced_key_counts?: Record<string, number>;
    removed_platforms?: string[];
    reason?: string;
    detail?: string;
  } | null;
  settings?: SettingsPayload;
}

export interface PatchSettingsResponse {
  saved: boolean;
  restart_required: boolean;
  restart_reasons: string[];
  settings: SettingsPayload;
  router_sync?: {
    synced: boolean;
    synced_platforms?: string[];
    synced_key_counts?: Record<string, number>;
    removed_platforms?: string[];
    reason?: string;
    detail?: string;
  };
}

export interface TestSearchResponse {
  ok: boolean;
  provider: string;
  label?: string;
  status_code?: number;
  error_code?: string;
  result_count?: number;
  message: string;
  fix_hint?: string;
}

export interface AboutInfoResponse {
  name: string;
  version: string;
  license: string;
  creator?: string;
  repo_url?: string;
  discussions_url?: string;
  issues_url?: string;
  releases_url?: string;
  release_notes?: string;
  telemetry_enabled: boolean;
  catalog_sync_disabled: boolean;
  installed_pack_model_cards: Array<{
    pack_id: string;
    name: string;
    model_card: Record<string, unknown>;
    provenance_notice?: string;
  }>;
  licenses_summary: {
    core: string;
    optional_packs: Array<{
      id: string;
      name: string;
      license: string;
      installed: boolean;
      license_notice?: string;
      provenance_notice?: string;
    }>;
  };
}

export interface ReleaseUpdateCheckResponse {
  status: 'up_to_date' | 'available' | 'offline' | string;
  current_version: string;
  latest_version: string | null;
  release_notes: string | null;
  download_url: string | null;
  checked_at: string;
  message: string;
}

export async function checkReleaseUpdate(
  currentVersion?: string
): Promise<ReleaseUpdateCheckResponse> {
  const query = currentVersion ? `?current_version=${encodeURIComponent(currentVersion)}` : '';
  const res = await apiFetch(`/api/updates/check${query}`);
  return parseJsonResponse<ReleaseUpdateCheckResponse>(res);
}

export async function getSettings(): Promise<SettingsPayload> {
  const res = await apiFetch('/api/settings');
  return parseJsonResponse<SettingsPayload>(res);
}

export async function patchSettings(
  patch: Record<string, unknown>
): Promise<PatchSettingsResponse> {
  const res = await apiFetch('/api/settings', {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(patch),
  });
  return parseJsonResponse<PatchSettingsResponse>(res);
}

export async function importKeys(
  content: string,
  dryRun = false
): Promise<ImportKeysResponse> {
  const res = await apiFetch('/api/settings/import-keys', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ content, dry_run: dryRun }),
  });
  return parseJsonResponse<ImportKeysResponse>(res);
}

export async function listQuarantinedToolPins(): Promise<{ quarantined: QuarantinedToolPin[] }> {
  const res = await apiFetch('/api/tools/pins/quarantined');
  return parseJsonResponse<{ quarantined: QuarantinedToolPin[] }>(res);
}

export async function approveToolPin(
  serverId: string,
  toolName: string
): Promise<{ approved: boolean }> {
  const res = await apiFetch('/api/tools/pins/approve', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ server_id: serverId, tool_name: toolName }),
  });
  return parseJsonResponse<{ approved: boolean }>(res);
}

export async function getDiagnosticsBundle(): Promise<Record<string, unknown>> {
  const res = await apiFetch('/api/settings/diagnostics');
  return parseJsonResponse<Record<string, unknown>>(res);
}

export async function testSearchProvider(payload: {
  provider: string;
  query?: string;
  searxng_url?: string;
  api_key?: string;
}): Promise<TestSearchResponse> {
  const res = await apiFetch('/api/settings/test-search', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  return parseJsonResponse<TestSearchResponse>(res);
}

export async function getAboutInfo(): Promise<AboutInfoResponse> {
  const res = await apiFetch('/api/about');
  return parseJsonResponse<AboutInfoResponse>(res);
}

export async function logoutAllRemoteDevices(): Promise<{ ok?: boolean; revoked?: number }> {
  const res = await apiFetch('/api/auth/logout-all', {
    method: 'POST',
  });
  return parseJsonResponse<{ ok?: boolean; revoked?: number }>(res);
}

export interface RemoteAccessNetworkInfo {
  remote_access_enabled: boolean;
  passphrase_configured: boolean;
  bind_host: string;
  active_bind_host?: string;
  configured_bind_host?: string;
  port: number;
  restart_required_for_bind: boolean;
  tailscale_ip?: string | null;
  tailscale_url?: string | null;
  lan_ip?: string | null;
  lan_url?: string | null;
  tailscale: {
    installed: boolean;
    connected: boolean;
    ip: string | null;
    ip_url: string | null;
    dns_name: string | null;
    https_url: string | null;
    serve_active: boolean;
  };
  lan: {
    ip: string | null;
    url: string | null;
  };
  primary_url: string | null;
}

export interface TailscaleServeResponse {
  ok: boolean;
  https_url: string | null;
  serve_active?: boolean;
  message: string;
  guidance?: string | null;
}

export async function fetchRemoteAccessInfo(): Promise<RemoteAccessNetworkInfo> {
  const res = await apiFetch('/api/network/remote-access');
  return parseJsonResponse<RemoteAccessNetworkInfo>(res);
}

export async function enableTailscaleServe(): Promise<TailscaleServeResponse> {
  const res = await apiFetch('/api/network/tailscale-serve', {
    method: 'POST',
  });
  return parseJsonResponse<TailscaleServeResponse>(res);
}

// --- Starter Personas & Custom Profiles ---

export interface PersonaItem {
  id: string;
  name: string;
  description: string;
  system_prompt: string;
  model: string;
  temperature: number;
  icon: string;
  tags: string[];
  builtin?: boolean;
  created_at?: string;
  updated_at?: string;
}

export async function listPersonas(): Promise<PersonaItem[]> {
  const res = await apiFetch('/api/personas');
  const data = await parseJsonResponse<{ personas: PersonaItem[] }>(res);
  return data.personas || [];
}

export async function createPersona(payload: {
  name: string;
  system_prompt: string;
  description?: string;
  model?: string;
  temperature?: number;
  icon?: string;
  tags?: string[];
  id?: string;
}): Promise<PersonaItem> {
  const res = await apiFetch('/api/personas', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  return parseJsonResponse<PersonaItem>(res);
}

export async function updatePersona(
  personaId: string,
  payload: Partial<Omit<PersonaItem, 'id' | 'builtin' | 'created_at' | 'updated_at'>>
): Promise<PersonaItem> {
  const res = await apiFetch(`/api/personas/${encodeURIComponent(personaId)}`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  return parseJsonResponse<PersonaItem>(res);
}

export async function deletePersona(personaId: string): Promise<{ deleted: boolean; id: string }> {
  const res = await apiFetch(`/api/personas/${encodeURIComponent(personaId)}`, {
    method: 'DELETE',
  });
  return parseJsonResponse<{ deleted: boolean; id: string }>(res);
}

export async function resetPersona(personaId: string): Promise<PersonaItem> {
  const res = await apiFetch(`/api/personas/${encodeURIComponent(personaId)}/reset`, {
    method: 'POST',
  });
  return parseJsonResponse<PersonaItem>(res);
}

// --- One-Click Backup & DPAPI Vault ---

export async function exportBackupZip(): Promise<Blob> {
  const res = await apiFetch('/api/backup/export', { method: 'POST' });
  if (!res.ok) {
    const text = await res.text().catch(() => '');
    throw new Error(text || `Backup export failed (${res.status})`);
  }
  return res.blob();
}

export async function restoreBackupZip(file: File): Promise<Record<string, unknown>> {
  const formData = new FormData();
  formData.append('file', file);
  const res = await apiFetch('/api/backup/restore', {
    method: 'POST',
    body: formData,
  });
  return parseJsonResponse<Record<string, unknown>>(res);
}

export interface VaultStatusResponse {
  exists: boolean;
  protector: string;
  key_epoch: number;
  key_count: number;
  keys: string[];
}

export async function getVaultStatus(): Promise<VaultStatusResponse> {
  const res = await apiFetch('/api/security/vault/status');
  return parseJsonResponse<VaultStatusResponse>(res);
}

export async function importEnvToVault(envPath?: string): Promise<Record<string, unknown>> {
  const res = await apiFetch('/api/security/vault/import-env', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(envPath ? { env_path: envPath } : {}),
  });
  return parseJsonResponse<Record<string, unknown>>(res);
}

// --- Task P: Live Resizable Playwright Browser Split-Pane ---

export type BrowserControlMode = 'agent' | 'user';

export interface BrowserHistoryEntry {
  url: string;
  title: string;
  visited_at: string;
  source: 'user' | 'agent';
}

export interface ConversationBrowserState {
  conversation_id: string;
  current_url: string;
  current_title: string;
  history: BrowserHistoryEntry[];
  history_index: number;
  is_open: boolean;
  updated_at: string;
}

export interface BrowserLiveState {
  conversation_id: string;
  active: boolean;
  url: string;
  title: string;
  viewport_width: number;
  viewport_height: number;
  control_mode: BrowserControlMode;
  status?: 'idle' | 'browsing';
  agent_browsing?: boolean;
  last_frame_b64?: string | null;
  last_frame_mime?: string;
  has_frame?: boolean;
  status_text: string;
  updated_at: string;
  history?: BrowserHistoryEntry[];
  history_index?: number;
  is_open?: boolean;
}

export interface BrowserInputPayload {
  conversation_id: string;
  action: 'navigate' | 'back' | 'forward' | 'reload' | 'click' | 'type' | 'key' | 'scroll';
  url?: string;
  x_ratio?: number;
  y_ratio?: number;
  text?: string;
  submit?: boolean;
  key?: string;
  delta_x?: number;
  delta_y?: number;
  standalone?: boolean;
}

export async function fetchConversationBrowserState(
  conversationId: string,
  signal?: AbortSignal
): Promise<ConversationBrowserState> {
  const res = await apiFetch(
    `/api/conversations/${encodeURIComponent(conversationId)}/browser-state`,
    { signal }
  );
  return parseJsonResponse<ConversationBrowserState>(res);
}

export async function saveConversationBrowserState(
  conversationId: string,
  payload: {
    current_url?: string;
    current_title?: string;
    history?: BrowserHistoryEntry[];
    history_index?: number;
    is_open?: boolean;
  }
): Promise<ConversationBrowserState> {
  const res = await apiFetch(
    `/api/conversations/${encodeURIComponent(conversationId)}/browser-state`,
    {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }
  );
  return parseJsonResponse<ConversationBrowserState>(res);
}

export async function fetchBrowserState(
  conversationId: string,
  signal?: AbortSignal
): Promise<BrowserLiveState> {
  const res = await apiFetch(
    `/api/browser/state?conversation_id=${encodeURIComponent(conversationId)}`,
    { signal }
  );
  return parseJsonResponse<BrowserLiveState>(res);
}

export async function setBrowserControl(
  conversationId: string,
  mode: BrowserControlMode
): Promise<{ ok: boolean; state: BrowserLiveState }> {
  const res = await apiFetch('/api/browser/control', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ conversation_id: conversationId, mode }),
  });
  return parseJsonResponse<{ ok: boolean; state: BrowserLiveState }>(res);
}

export async function sendBrowserInput(
  payload: BrowserInputPayload
): Promise<{ ok: boolean; message?: string; state: BrowserLiveState }> {
  const res = await apiFetch('/api/browser/input', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  return parseJsonResponse<{ ok: boolean; message?: string; state: BrowserLiveState }>(res);
}

export async function closeBrowserLive(
  conversationId: string
): Promise<{ ok: boolean; state: BrowserLiveState }> {
  const res = await apiFetch('/api/browser/close', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ conversation_id: conversationId }),
  });
  return parseJsonResponse<{ ok: boolean; state: BrowserLiveState }>(res);
}

export async function registerBrowserCdp(
  cdpUrl: string
): Promise<{ ok: boolean; cdp_url: string }> {
  const res = await apiFetch('/api/browser/register-cdp', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ cdp_url: cdpUrl }),
  });
  return parseJsonResponse<{ ok: boolean; cdp_url: string }>(res);
}

export async function streamBrowserEvents(
  conversationId: string,
  handlers: {
    onFrame?: (state: BrowserLiveState) => void;
    onControl?: (state: BrowserLiveState) => void;
    onClosed?: (state: BrowserLiveState) => void;
  },
  signal?: AbortSignal
): Promise<void> {
  const res = await apiFetch(
    `/api/browser/stream?conversation_id=${encodeURIComponent(conversationId)}`,
    {
      method: 'GET',
      headers: { Accept: 'text/event-stream' },
      signal,
    }
  );
  if (!res.ok || !res.body) {
    throw new Error(`Browser stream unavailable (${res.status})`);
  }
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';

  const dispatch = (block: string) => {
    const lines = block.split(/\r?\n/);
    let eventName = 'frame';
    const dataLines: string[] = [];
    for (const line of lines) {
      if (line.startsWith('event:')) {
        eventName = line.slice(6).trim();
      } else if (line.startsWith('data:')) {
        dataLines.push(line.slice(5).trim());
      }
    }
    if (dataLines.length === 0) return;
    try {
      const parsed = JSON.parse(dataLines.join('\n')) as BrowserLiveState;
      if (eventName === 'frame') {
        handlers.onFrame?.(parsed);
      } else if (eventName === 'control') {
        handlers.onControl?.(parsed);
      } else if (eventName === 'closed') {
        handlers.onClosed?.(parsed);
      }
    } catch {
      // Ignore malformed SSE payloads
    }
  };

  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const blocks = buffer.split(/\r?\n\r?\n/);
      buffer = blocks.pop() || '';
      for (const block of blocks) {
        if (block.trim()) dispatch(block);
      }
    }
  } finally {
    reader.releaseLock();
  }
}
