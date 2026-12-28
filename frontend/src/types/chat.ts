import { BarChart3, Layers, PenTool, Zap } from 'lucide-react';
import {
  AgentPlanStep,
  AppliedMemoryItem,
  AssistantProfile,
  AttachedFileMeta,
  BackendMessage,
  CapturedMemoriesSummary,
  ConversationSummary,
  ImageAttachment,
  RagSourceCitation,
  ResearchPlan,
  ResearchProgressEvent,
  ResearchReport,
  ToolActivityItem,
  WebSourceCitation,
} from '../api/opensolen';

export interface UIMessage {
  id: string;
  dbId?: number;
  parentId?: number | null;
  branchIndex?: number;
  branchCount?: number;
  siblingIds?: number[];
  role: 'user' | 'assistant';
  content: string;
  images?: ImageAttachment[];
  attachedFiles?: AttachedFileMeta[];
  reasoning?: string | null;
  routedVia?: string | null;
  servedProvider?: string | null;
  servedModel?: string | null;
  fallbackAttempts?: number;
  fallbackTrailSummary?: string | null;
  mode?: string | null;
  autoMode?: boolean;
  escalated?: boolean;
  routingTier?: string | null;
  planSteps?: AgentPlanStep[];
  researchProgress?: ResearchProgressEvent | null;
  researchPlan?: ResearchPlan | null;
  researchReport?: ResearchReport | null;
  isDeepResearch?: boolean;
  toolActivities?: ToolActivityItem[];
  memoryUpdates?: Array<{ title: string; summary: string; tool?: string }>;
  sources?: RagSourceCitation[];
  webSources?: WebSourceCitation[];
  model?: string;
  timestamp: string;
  feedback?: 'up' | 'down' | null;
  isError?: boolean;
  statusLabel?: string | null;
  autoWebSearched?: boolean;
  modelSwitched?: boolean;
  modelSwitchMessage?: string | null;
  incomplete?: boolean;
  incompleteReason?: string | null;
  resumeAvailable?: boolean;
  appliedMemories?: AppliedMemoryItem[];
  capturedMemories?: CapturedMemoriesSummary | null;
}

export interface UIConversation {
  id: string;
  title: string;
  group: 'Today' | 'Previous 7 Days' | 'Previous 7 days' | 'Older';
  updatedAt: string;
  updatedAtIso?: string | null;
  assistant: string;
  notebookId?: number | null;
  incognito?: boolean;
  messages: UIMessage[];
  loaded: boolean;
  hasMoreMessages?: boolean;
  nextBeforeId?: number | null;
}

export const DEFAULT_ASSISTANTS: AssistantProfile[] = [
  {
    id: 'auto',
    name: 'Auto',
    description: 'Automatically adapts between General, Coding, Research, and Tutor modes.',
    model: 'auto',
    temperature: 0.4,
  },
  {
    id: 'general',
    name: 'General',
    description: 'Direct, grounded personal assistant.',
    model: 'auto',
    temperature: 0.4,
  },
  {
    id: 'coding',
    name: 'Coding',
    description: 'Systems & full-stack software engineer.',
    model: 'auto',
    temperature: 0.2,
  },
  {
    id: 'research',
    name: 'Research',
    description: 'Structured analyst citing trade-offs & assumptions.',
    model: 'auto',
    temperature: 0.3,
  },
  {
    id: 'tutor',
    name: 'Tutor',
    description: 'Clear conceptual breakdowns with worked examples.',
    model: 'auto',
    temperature: 0.4,
  },
];

export const MODE_LABELS: Record<string, string> = {
  general: 'General',
  coding: 'Coding',
  research: 'Research',
  tutor: 'Tutor',
};

export const SUGGESTION_CARDS = [
  {
    category: 'Architecture',
    title: 'Design a resilient event-driven system',
    prompt:
      'Design a scalable, event-driven microservices architecture for a real-time collaborative design tool. Include key components, data flow, and trade-offs.',
    icon: Layers,
    color: 'from-blue-500/20 to-indigo-500/20 text-blue-400',
  },
  {
    category: 'Creative Writing',
    title: 'Craft a luxury brand manifesto',
    prompt:
      'Write a concise, evocative brand manifesto for a minimalist spatial computing studio called "Aether". Keep the tone refined, architectural, and visionary.',
    icon: PenTool,
    color: 'from-purple-500/20 to-fuchsia-500/20 text-purple-400',
  },
  {
    category: 'Data Analysis',
    title: 'Structure a SaaS cohort retention model',
    prompt:
      'Outline a clear SQL and Python framework to measure net dollar retention (NDR) and cohort churn for a B2B SaaS product, with a clean code example.',
    icon: BarChart3,
    color: 'from-sky-500/20 to-cyan-500/20 text-sky-400',
  },
  {
    category: 'Rapid Prototyping',
    title: 'Build a smooth React spring hook',
    prompt:
      'Write a clean, dependency-free TypeScript React hook for smooth damped spring animations using requestAnimationFrame, and explain how to use it.',
    icon: Zap,
    color: 'from-indigo-500/20 to-violet-500/20 text-indigo-400',
  },
];

export function formatTime(iso?: string | null): string {
  if (!iso) {
    return new Date().toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' });
  }
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) {
    return new Date().toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' });
  }
  return date.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' });
}

export function classifyDateGroup(iso?: string | null): 'Today' | 'Previous 7 Days' | 'Older' {
  if (!iso) return 'Today';
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return 'Today';
  const now = new Date();
  const startOfToday = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  if (date >= startOfToday) return 'Today';
  const sevenDaysAgo = new Date(startOfToday.getTime() - 7 * 24 * 60 * 60 * 1000);
  if (date >= sevenDaysAgo) return 'Previous 7 Days';
  return 'Older';
}

export function splitThinkingTags(raw: string): { content: string; reasoning: string | null } {
  if (!raw) return { content: '', reasoning: null };
  // Handle completed <thinking>...</thinking> or <think>...</think> blocks
  const closedMatch = raw.match(/<(think|thinking)>([\s\S]*?)<\/\1>/i);
  if (closedMatch) {
    const reasoning = closedMatch[2].trim() || null;
    const content = raw.replace(/<(think|thinking)>[\s\S]*?<\/\1>/i, '').trimStart();
    return { content, reasoning };
  }
  // Handle in-progress unclosed <thinking> or <think> while streaming so raw CoT never leaks into the bubble
  const openMatch = raw.match(/<(think|thinking)>([\s\S]*)$/i);
  if (openMatch) {
    const before = raw.slice(0, openMatch.index ?? 0).trim();
    const reasoning = openMatch[2].trim() || null;
    return { content: before, reasoning };
  }
  return { content: raw, reasoning: null };
}

export function mapBackendMessages(raw: BackendMessage[]): UIMessage[] {
  const result: UIMessage[] = [];
  let pendingTools: ToolActivityItem[] = [];
  let pendingPlanSteps: AgentPlanStep[] = [];
  let pendingBranchMeta: {
    branchIndex?: number;
    branchCount?: number;
    siblingIds?: number[];
  } | null = null;

  for (const m of raw) {
    if (m.role === 'user') {
      pendingTools = [];
      pendingPlanSteps = [];
      pendingBranchMeta = null;
      const metaAttached = Array.isArray(m.attached_files)
        ? m.attached_files
        : Array.isArray((m.metadata as { attached_files?: AttachedFileMeta[] } | undefined)?.attached_files)
        ? ((m.metadata as { attached_files?: AttachedFileMeta[] }).attached_files || [])
        : [];
      const capturedMeta = (m.captured_memories ?? (m.metadata as { captured_memories?: CapturedMemoriesSummary } | undefined)?.captured_memories ?? null) as CapturedMemoriesSummary | null;
      result.push({
        id: `db-${m.id}`,
        dbId: m.id,
        parentId: m.parent_id ?? null,
        branchIndex: m.branch_index,
        branchCount: m.branch_count,
        siblingIds: m.sibling_ids,
        role: 'user',
        content: m.content || '',
        images: m.images && m.images.length > 0 ? m.images : undefined,
        attachedFiles: metaAttached.length > 0 ? metaAttached : undefined,
        capturedMemories: capturedMeta,
        timestamp: formatTime(m.created_at),
      });
    } else if (m.role === 'assistant' && m.tool_calls_json) {
      if (!pendingBranchMeta && (m.branch_count ?? 1) > 1) {
        pendingBranchMeta = {
          branchIndex: m.branch_index,
          branchCount: m.branch_count,
          siblingIds: m.sibling_ids,
        };
      }
      try {
        const calls = JSON.parse(m.tool_calls_json) as Array<{
          id?: string;
          function?: { name?: string; arguments?: string };
        }>;
        for (const call of calls) {
          const fnName = call.function?.name || 'tool';
          let args: Record<string, unknown> = {};
          if (call.function?.arguments) {
            try {
              args = JSON.parse(call.function.arguments);
            } catch {
              args = { raw: call.function.arguments };
            }
          }
          if (fnName === 'opensolen_update_plan' || fnName.endsWith('__opensolen_update_plan')) {
            if (Array.isArray(args.steps)) {
              pendingPlanSteps = args.steps as AgentPlanStep[];
            }
            continue;
          }
          pendingTools.push({
            id: call.id || `tool-${m.id}-${pendingTools.length}`,
            name: fnName,
            arguments: args,
            status: 'done',
          });
        }
      } catch {
        // Ignore malformed tool_calls_json
      }
    } else if (m.role === 'tool') {
      if (m.name === 'opensolen_update_plan' || m.name?.endsWith('__opensolen_update_plan')) {
        continue;
      }
      const target = pendingTools.find((t) => t.id === m.tool_call_id);
      const summary = (m.content || '').slice(0, 240);
      if (target) {
        target.summary = summary;
        target.status = 'done';
      } else {
        pendingTools.push({
          id: m.tool_call_id || `tool-${m.id}`,
          name: m.name || 'tool',
          arguments: {},
          status: 'done',
          summary,
        });
      }
    } else if (m.role === 'assistant') {
      const parsed = splitThinkingTags(m.content || '');
      const useInherited = (m.branch_count ?? 1) <= 1 && pendingBranchMeta != null;
      const meta = (m.metadata && typeof m.metadata === 'object' ? m.metadata : {}) as Record<string, unknown>;
      const webSources = Array.isArray(m.web_sources)
        ? m.web_sources
        : Array.isArray(meta.web_sources)
        ? (meta.web_sources as WebSourceCitation[])
        : undefined;
      const researchPlan = (m.research_plan ?? (meta.research_plan as ResearchPlan | undefined) ?? null) as ResearchPlan | null;
      const researchReport = (m.research_report ?? (meta.research_report as ResearchReport | undefined) ?? null) as ResearchReport | null;
      const metaToolCalls: ToolActivityItem[] = Array.isArray(meta.tool_calls)
        ? (meta.tool_calls as Array<Record<string, unknown>>).map((tc, tcIdx) => ({
            id: String(tc.id || `tool-meta-${m.id}-${tcIdx}`),
            name: String(tc.name || 'tool'),
            arguments:
              tc.arguments && typeof tc.arguments === 'object'
                ? (tc.arguments as Record<string, unknown>)
                : {},
            status:
              tc.status === 'running' || tc.status === 'error' || tc.status === 'done'
                ? tc.status
                : 'done',
            summary: typeof tc.summary === 'string' ? tc.summary : undefined,
          }))
        : [];
      const hydratedTools = pendingTools.length > 0 ? pendingTools : metaToolCalls;
      result.push({
        id: `db-${m.id}`,
        dbId: m.id,
        parentId: m.parent_id ?? null,
        branchIndex: useInherited ? pendingBranchMeta?.branchIndex : m.branch_index,
        branchCount: useInherited ? pendingBranchMeta?.branchCount : m.branch_count,
        siblingIds: useInherited ? pendingBranchMeta?.siblingIds : m.sibling_ids,
        role: 'assistant',
        content: parsed.content,
        images: m.images && m.images.length > 0 ? m.images : undefined,
        reasoning: parsed.reasoning,
        routedVia: m.routed_via || null,
        servedProvider: typeof meta.served_provider === 'string' ? meta.served_provider : null,
        servedModel: typeof meta.served_model === 'string' ? meta.served_model : null,
        fallbackAttempts: typeof meta.fallback_attempts === 'number' ? meta.fallback_attempts : 0,
        fallbackTrailSummary: typeof meta.fallback_trail_summary === 'string' ? meta.fallback_trail_summary : null,
        planSteps: pendingPlanSteps.length > 0 ? pendingPlanSteps : undefined,
        toolActivities: hydratedTools.length > 0 ? hydratedTools : undefined,
        webSources: webSources && webSources.length > 0 ? webSources : undefined,
        researchPlan,
        researchReport,
        isDeepResearch: Boolean(researchPlan || researchReport),
        appliedMemories: Array.isArray(m.applied_memories)
          ? m.applied_memories
          : Array.isArray(meta.applied_memories)
          ? (meta.applied_memories as AppliedMemoryItem[])
          : undefined,
        model: 'OpenSolen',
        timestamp: formatTime(m.created_at),
        feedback: null,
        incomplete: Boolean(m.incomplete),
        incompleteReason: m.incomplete_reason ?? null,
        resumeAvailable: Boolean(m.resume_available ?? m.incomplete),
      });
      pendingTools = [];
      pendingPlanSteps = [];
      pendingBranchMeta = null;
    }
  }
  return result;
}

const PLACEHOLDER_CONVERSATION_TITLES = new Set([
  'new conversation',
  'new chat',
  'untitled',
  'untitled conversation',
]);

export function isPlaceholderConversationTitle(title?: string | null): boolean {
  const normalized = (title || '').trim().toLowerCase();
  return !normalized || PLACEHOLDER_CONVERSATION_TITLES.has(normalized);
}

/**
 * Preserve an existing non-placeholder/optimistic sidebar title when an
 * intermediate refresh or SSE event still carries a generic placeholder title.
 */
export function mergeConversationTitle(
  existingTitle: string | undefined,
  incomingTitle: string | undefined
): string {
  const existing = (existingTitle || '').trim();
  const incoming = (incomingTitle || '').trim();
  if (!isPlaceholderConversationTitle(existing) && isPlaceholderConversationTitle(incoming)) {
    return existing;
  }
  return incoming || existing || 'New Conversation';
}

export function mapSummary(c: ConversationSummary): UIConversation {
  const refTime = c.last_activity_at || c.updated_at || c.created_at;
  return {
    id: c.id,
    title: c.title || 'New Conversation',
    group: classifyDateGroup(refTime),
    updatedAt: formatTime(refTime),
    updatedAtIso: refTime || null,
    assistant: c.assistant || 'auto',
    notebookId: c.notebook_id ?? null,
    incognito: Boolean(c.incognito),
    messages: [],
    loaded: false,
  };
}
