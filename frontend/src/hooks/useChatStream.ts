import { useCallback, useEffect, useRef, useState } from 'react';
import {
  AttachedFileMeta,
  BrowserLiveState,
  ImageAttachment,
  KnowledgeSource,
  MemoryStatus,
  NotebookSummary,
  ResearchPlanStep,
  ResearchReport,
  ToolActivityItem,
  ToolApprovalRequest,
  fetchConversation,
  fetchConversationPendingApprovals,
  fetchMemoryStatus,
  fetchNotebooks,
  respondToToolApproval,
  resumeChatStream,
  selectConversationBranch,
  stopGeneration,
  streamChat,
  streamContinueMessage,
  streamEditMessage,
  streamExecuteResearchPlan,
  streamRegenerate,
} from '../api/opensolen';
import type { ChatStreamStatus } from '../utils/chatHelpers';
import {
  UIConversation,
  UIMessage,
  formatTime,
  mapBackendMessages,
  mergeConversationTitle,
  splitThinkingTags,
} from '../types/chat';

function mergeImages(
  existing?: ImageAttachment[],
  incoming?: ImageAttachment[]
): ImageAttachment[] | undefined {
  if (!incoming || incoming.length === 0) return existing;
  const merged = [...(existing || [])];
  const seen = new Set(merged.map((img) => img.file_id));
  for (const img of incoming) {
    if (img?.file_id && !seen.has(img.file_id)) {
      merged.push(img);
      seen.add(img.file_id);
    }
  }
  return merged;
}

interface UseChatStreamOptions {
  activeConvId: string | null;
  activeConversation: UIConversation | null;
  activeNotebookId: number | null;
  selectedModelId: string;
  selectedAssistant: string;
  deepThink: boolean;
  agentMode: boolean;
  webSearch?: boolean;
  deepResearch?: boolean;
  incognito?: boolean;
  escalate: boolean;
  attachedSourceIds: string[];
  knowledgeSources?: KnowledgeSource[];
  clearAttachedSources?: () => void;
  searchAllDocs: boolean;
  pendingImages?: ImageAttachment[];
  clearPendingImages?: () => void;
  input: string;
  setInput: React.Dispatch<React.SetStateAction<string>>;
  setConversations: React.Dispatch<React.SetStateAction<UIConversation[]>>;
  setActiveConvId: React.Dispatch<React.SetStateAction<string | null>>;
  setNotebooks: React.Dispatch<React.SetStateAction<NotebookSummary[]>>;
  setMemoryStatus: React.Dispatch<React.SetStateAction<MemoryStatus | null>>;
  onResearchReportReady?: (report: ResearchReport) => void;
  onBrowserState?: (state: BrowserLiveState) => void;
  onUserDisplayNameDetected?: (name: string) => void;
  showToast: (msg: string) => void;
  browserOpen?: boolean;
  browserUrl?: string;
}

export function useChatStream({
  activeConvId,
  activeConversation,
  activeNotebookId,
  selectedModelId,
  selectedAssistant,
  deepThink,
  agentMode,
  webSearch = false,
  deepResearch = false,
  incognito = false,
  escalate,
  attachedSourceIds,
  knowledgeSources = [],
  clearAttachedSources,
  searchAllDocs,
  pendingImages = [],
  clearPendingImages,
  input,
  setInput,
  setConversations,
  setActiveConvId,
  setNotebooks,
  setMemoryStatus,
  onResearchReportReady,
  onBrowserState,
  onUserDisplayNameDetected,
  showToast,
  browserOpen = false,
  browserUrl = '',
}: UseChatStreamOptions) {
  const [isGenerating, setIsGenerating] = useState(false);
  const [streamStatus, setStreamStatus] = useState<ChatStreamStatus>('idle');
  const [streamingConvId, setStreamingConvId] = useState<string | null>(null);
  const [pendingApproval, setPendingApproval] = useState<ToolApprovalRequest | null>(null);
  const [editingMsgId, setEditingMsgId] = useState<string | null>(null);
  const [editingMsgDraft, setEditingMsgDraft] = useState('');
  const abortControllerRef = useRef<AbortController | null>(null);

  // Abort any in-flight SSE stream cleanly on unmount
  useEffect(() => {
    return () => {
      if (abortControllerRef.current) {
        abortControllerRef.current.abort();
        abortControllerRef.current = null;
      }
    };
  }, []);

  const handleStopGenerating = useCallback(async () => {
    setPendingApproval(null);
    if (streamingConvId) {
      stopGeneration(streamingConvId).catch(() => {});
    }
    if (abortControllerRef.current) {
      abortControllerRef.current.abort();
      abortControllerRef.current = null;
    }
    setIsGenerating(false);
    setStreamStatus('idle');
    setStreamingConvId(null);
  }, [streamingConvId]);

  const handleToolApprovalDecision = useCallback(
    async (approvalId: string, approved: boolean) => {
      try {
        await respondToToolApproval(approvalId, approved);
        setPendingApproval((prev) =>
          prev?.approval_id === approvalId ? null : prev
        );
        showToast(approved ? 'Tool call approved' : 'Tool call denied');
      } catch (err) {
        setPendingApproval((prev) =>
          prev?.approval_id === approvalId ? null : prev
        );
        showToast(
          err instanceof Error ? err.message : 'Approval request expired'
        );
      }
    },
    [showToast]
  );

  const handleStartEditMessage = useCallback(
    (msg: UIMessage) => {
      if (isGenerating || msg.dbId == null) return;
      setEditingMsgId(msg.id);
      setEditingMsgDraft(msg.content);
    },
    [isGenerating]
  );

  const handleCancelEditMessage = useCallback(() => {
    setEditingMsgId(null);
    setEditingMsgDraft('');
  }, []);

  const handleSendMessage = useCallback(
    async (overridePrompt: string | null = null) => {
      const textToSend = (overridePrompt !== null ? overridePrompt : input).trim();
      const imagesToSend = overridePrompt !== null ? [] : pendingImages;
      const sourceIdsToSend = overridePrompt !== null ? [] : attachedSourceIds;
      if ((!textToSend && imagesToSend.length === 0 && sourceIdsToSend.length === 0) || isGenerating) {
        return;
      }

      const attachedFilesToSend: AttachedFileMeta[] = sourceIdsToSend.map((sid) => {
        const doc = knowledgeSources.find((s) => s.id === sid);
        return {
          file_id: doc?.file_id || sid,
          source_id: sid,
          filename: doc?.display_name || 'Attached document',
        };
      });

      const fullUserText = textToSend;
      const imageFileIds = imagesToSend.map((img) => img.file_id);
      const nowTime = formatTime();
      const tempConvId = activeConvId || `temp-${Date.now()}`;
      const userMsgId = `u-${Date.now()}`;
      const assistantMsgId = `a-${Date.now() + 1}`;

      const userMsg: UIMessage = {
        id: userMsgId,
        role: 'user',
        content: fullUserText,
        images: imagesToSend.length > 0 ? imagesToSend : undefined,
        attachedFiles: attachedFilesToSend.length > 0 ? attachedFilesToSend : undefined,
        timestamp: nowTime,
      };

      const placeholderAiMsg: UIMessage = {
        id: assistantMsgId,
        role: 'assistant',
        model: selectedModelId === 'auto' ? 'OpenSolen' : selectedModelId,
        content: '',
        reasoning: null,
        routedVia: null,
        escalated: escalate,
        isDeepResearch: deepResearch,
        timestamp: nowTime,
        feedback: null,
      };

      const targetNbId = activeConversation?.notebookId ?? activeNotebookId ?? null;

      const nowIso = new Date().toISOString();
      if (!activeConvId) {
        const titleSeed =
          textToSend || attachedFilesToSend[0]?.filename || 'Image analysis';
        const tempTitle = titleSeed.length > 36 ? `${titleSeed.slice(0, 36)}…` : titleSeed;
        const newConv: UIConversation = {
          id: tempConvId,
          title: tempTitle,
          group: 'Today',
          updatedAt: nowTime,
          updatedAtIso: nowIso,
          assistant: selectedAssistant,
          notebookId: targetNbId,
          messages: [userMsg, placeholderAiMsg],
          loaded: true,
        };
        setConversations((prev) => [newConv, ...prev]);
        setActiveConvId(tempConvId);
      } else {
        setConversations((prev) =>
          prev.map((c) =>
            c.id === tempConvId
              ? {
                  ...c,
                  assistant: selectedAssistant,
                  messages: [...c.messages, userMsg, placeholderAiMsg],
                  updatedAt: nowTime,
                  updatedAtIso: nowIso,
                  group: 'Today',
                }
              : c
          )
        );
      }

      setInput('');
      if (imagesToSend.length > 0) {
        clearPendingImages?.();
      }
      if (sourceIdsToSend.length > 0) {
        clearAttachedSources?.();
      }
      setIsGenerating(true);
      setStreamStatus('submitted');

      const controller = new AbortController();
      abortControllerRef.current = controller;

      let resolvedConvId = activeConvId || tempConvId;
      let rawContent = '';
      let streamReasoning = '';

      try {
        await streamChat(
          {
            conversation_id: activeConvId,
            notebook_id: targetNbId,
            message: fullUserText,
            model: selectedModelId,
            assistant: selectedAssistant,
            deep_think: deepThink,
            agent_mode: agentMode,
            web_search: webSearch,
            deep_research: deepResearch,
            deep_research_plan_only: deepResearch,
            escalate,
            knowledge_source_ids: sourceIdsToSend.length > 0 ? sourceIdsToSend : undefined,
            attached_files: attachedFilesToSend.length > 0 ? attachedFilesToSend : undefined,
            search_all_documents: searchAllDocs,
            image_file_ids: imageFileIds.length > 0 ? imageFileIds : undefined,
            incognito: Boolean(activeConversation?.incognito ?? incognito),
            browser_open: browserOpen || undefined,
            browser_url: browserOpen && browserUrl ? browserUrl : undefined,
          },
          {
            onConversation: ({ conversation_id, user_message_id, notebook_id, images, attached_files }) => {
              const prevId = resolvedConvId;
              resolvedConvId = conversation_id;
              setStreamingConvId(conversation_id);
              setStreamStatus('streaming');
              const patchUserMsg = (m: UIMessage) =>
                m.id === userMsgId
                  ? {
                      ...m,
                      dbId: user_message_id,
                      images: images && images.length > 0 ? images : m.images,
                      attachedFiles:
                        attached_files && attached_files.length > 0
                          ? attached_files
                          : m.attachedFiles,
                    }
                  : m;
              if (prevId !== conversation_id) {
                setConversations((prev) =>
                  prev.map((c) =>
                    c.id === prevId
                      ? {
                          ...c,
                          id: conversation_id,
                          notebookId: notebook_id !== undefined ? notebook_id : c.notebookId,
                          messages: c.messages.map(patchUserMsg),
                        }
                      : c
                  )
                );
                setActiveConvId(conversation_id);
                if (targetNbId != null) {
                  void fetchNotebooks().then(setNotebooks).catch(() => {});
                }
              } else {
                setConversations((prev) =>
                  prev.map((c) =>
                    c.id === conversation_id
                      ? {
                          ...c,
                          messages: c.messages.map(patchUserMsg),
                        }
                      : c
                  )
                );
              }
            },
            onMemoryApplied: ({ memories }) => {
              if (!memories || memories.length === 0) return;
              setConversations((prev) =>
                prev.map((c) =>
                  c.id === resolvedConvId
                    ? {
                        ...c,
                        messages: c.messages.map((m) =>
                          m.id === assistantMsgId ? { ...m, appliedMemories: memories } : m
                        ),
                      }
                    : c
                )
              );
            },
            onMemoryCaptured: ({ user_message_id, captured_facts, pending_directives, active_directives }) => {
              const hasItems =
                (captured_facts?.length || 0) > 0 ||
                (pending_directives?.length || 0) > 0 ||
                (active_directives?.length || 0) > 0;
              if (!hasItems) return;
              setConversations((prev) =>
                prev.map((c) =>
                  c.id === resolvedConvId
                    ? {
                        ...c,
                        messages: c.messages.map((m) =>
                          m.id === userMsgId || (user_message_id != null && m.dbId === user_message_id)
                            ? {
                                ...m,
                                capturedMemories: {
                                  captured_facts: captured_facts || [],
                                  pending_directives: pending_directives || [],
                                  active_directives: active_directives || [],
                                },
                              }
                            : m
                        ),
                      }
                    : c
                )
              );
              const nameFact = (captured_facts || []).find(
                (f) => f.entity_key === 'user.name' || f.entity_key === 'user_name'
              );
              if (nameFact?.statement && onUserDisplayNameDetected) {
                const match = nameFact.statement.match(/name is\s+([^.,!?;:]+)/i);
                if (match?.[1]?.trim()) {
                  onUserDisplayNameDetected(match[1].trim());
                }
              }
            },
            onNewThreadCreated: ({ conversation_id, title, assistant, notebook_id }) => {
              if (!conversation_id) return;
              setConversations((prev) => {
                const existing = prev.find((c) => c.id === conversation_id);
                if (existing) {
                  const nextTitle = mergeConversationTitle(existing.title, title);
                  if (nextTitle === existing.title) return prev;
                  return prev.map((c) =>
                    c.id === conversation_id ? { ...c, title: nextTitle } : c
                  );
                }
                return [
                  {
                    id: conversation_id,
                    title: title || 'New Conversation',
                    group: 'Today',
                    updatedAt: formatTime(),
                    updatedAtIso: new Date().toISOString(),
                    assistant: assistant || selectedAssistant,
                    notebookId: notebook_id ?? targetNbId,
                    messages: [],
                    loaded: true,
                  },
                  ...prev,
                ];
              });
            },
            onMemoryUpdated: ({ title, summary, tool }) => {
              setConversations((prev) =>
                prev.map((c) =>
                  c.id === resolvedConvId
                    ? {
                        ...c,
                        messages: c.messages.map((m) =>
                          m.id === assistantMsgId
                            ? {
                                ...m,
                                memoryUpdates: [
                                  ...(m.memoryUpdates || []),
                                  { title, summary, tool },
                                ],
                              }
                            : m
                        ),
                      }
                    : c
                )
              );
              fetchMemoryStatus().then(setMemoryStatus).catch(() => {});
            },
            onSources: ({ sources, web_sources }) => {
              setConversations((prev) =>
                prev.map((c) =>
                  c.id === resolvedConvId
                    ? {
                        ...c,
                        messages: c.messages.map((m) =>
                          m.id === assistantMsgId
                            ? {
                                ...m,
                                sources: sources && sources.length > 0 ? sources : m.sources,
                                webSources:
                                  web_sources && web_sources.length > 0
                                    ? web_sources
                                    : m.webSources,
                              }
                            : m
                        ),
                      }
                    : c
                )
              );
            },
            onMeta: ({
              routed_via,
              served_provider,
              served_model,
              fallback_attempts,
              fallback_trail_summary,
              mode,
              auto_mode,
              routing_tier,
              escalated,
            }) => {
              setConversations((prev) =>
                prev.map((c) =>
                  c.id === resolvedConvId
                    ? {
                        ...c,
                        messages: c.messages.map((m) =>
                          m.id === assistantMsgId
                            ? {
                                ...m,
                                routedVia: routed_via ?? m.routedVia,
                                servedProvider: served_provider ?? m.servedProvider,
                                servedModel: served_model ?? m.servedModel,
                                fallbackAttempts:
                                  typeof fallback_attempts === 'number'
                                    ? fallback_attempts
                                    : m.fallbackAttempts,
                                fallbackTrailSummary:
                                  fallback_trail_summary ?? m.fallbackTrailSummary,
                                mode: mode ?? m.mode,
                                autoMode: auto_mode !== undefined ? auto_mode : m.autoMode,
                                routingTier: routing_tier ?? m.routingTier,
                                escalated: escalated !== undefined ? escalated : m.escalated,
                              }
                            : m
                        ),
                      }
                    : c
                )
              );
            },
            onPlanUpdate: ({ steps }) => {
              setConversations((prev) =>
                prev.map((c) =>
                  c.id === resolvedConvId
                    ? {
                        ...c,
                        messages: c.messages.map((m) =>
                          m.id === assistantMsgId ? { ...m, planSteps: steps } : m
                        ),
                      }
                    : c
                )
              );
            },
            onResearchProgress: (progress) => {
              setConversations((prev) =>
                prev.map((c) =>
                  c.id === resolvedConvId
                    ? {
                        ...c,
                        messages: c.messages.map((m) =>
                          m.id === assistantMsgId
                            ? { ...m, researchProgress: progress, isDeepResearch: true }
                            : m
                        ),
                      }
                    : c
                )
              );
            },
            onResearchPlan: (plan) => {
              setConversations((prev) =>
                prev.map((c) =>
                  c.id === resolvedConvId
                    ? {
                        ...c,
                        messages: c.messages.map((m) =>
                          m.id === assistantMsgId
                            ? {
                                ...m,
                                researchPlan: plan,
                                researchProgress: null,
                                content: plan.overview || m.content,
                                statusLabel: null,
                                isDeepResearch: true,
                              }
                            : m
                        ),
                      }
                    : c
                )
              );
            },
            onResearchReport: (report) => {
              setConversations((prev) =>
                prev.map((c) =>
                  c.id === resolvedConvId
                    ? {
                        ...c,
                        messages: c.messages.map((m) =>
                          m.id === assistantMsgId
                            ? {
                                ...m,
                                researchReport: report,
                                webSources: report.used_sources || m.webSources,
                                content: report.summary || m.content,
                                statusLabel: null,
                                isDeepResearch: true,
                              }
                            : m
                        ),
                      }
                    : c
                )
              );
              onResearchReportReady?.(report);
            },
            onBrowserState: (browserState) => {
              onBrowserState?.(browserState);
            },
            onToolApprovalRequired: (approval) => {
              setPendingApproval(approval);
            },
            onToolStart: ({ id, name, arguments: args, args_preview }) => {
              setPendingApproval((prev) => (prev?.tool_call_id === id ? null : prev));
              setConversations((prev) =>
                prev.map((c) =>
                  c.id === resolvedConvId
                    ? {
                        ...c,
                        messages: c.messages.map((m) =>
                          m.id === assistantMsgId
                            ? {
                                ...m,
                                toolActivities: [
                                  ...(m.toolActivities || []),
                                  {
                                    id,
                                    name,
                                    arguments: args,
                                    argsPreview: args_preview,
                                    status: 'running',
                                  },
                                ],
                              }
                            : m
                        ),
                      }
                    : c
                )
              );
            },
            onToolResult: ({ id, name, summary, ok, result_preview, error_message, denied, images }) => {
              const nextStatus: ToolActivityItem['status'] = ok
                ? 'done'
                : denied
                ? 'denied'
                : 'error';
              setPendingApproval((prev) => (prev?.tool_call_id === id ? null : prev));
              setConversations((prev) =>
                prev.map((c) =>
                  c.id === resolvedConvId
                    ? {
                        ...c,
                        messages: c.messages.map((m) => {
                          if (m.id !== assistantMsgId) return m;
                          const existing = m.toolActivities || [];
                          const hasItem = existing.some((t) => t.id === id);
                          const nextActivities: ToolActivityItem[] = hasItem
                            ? existing.map((t) =>
                                t.id === id
                                  ? {
                                      ...t,
                                      name,
                                      summary,
                                      resultPreview: result_preview ?? t.resultPreview,
                                      errorMessage: error_message ?? t.errorMessage,
                                      status: nextStatus,
                                    }
                                  : t
                              )
                            : [
                                ...existing,
                                {
                                  id,
                                  name,
                                  arguments: {},
                                  summary,
                                  resultPreview: result_preview,
                                  errorMessage: error_message,
                                  status: nextStatus,
                                },
                              ];
                          return {
                            ...m,
                            toolActivities: nextActivities,
                            images: mergeImages(m.images, images),
                          };
                        }),
                      }
                    : c
                )
              );
              fetchMemoryStatus()
                .then((s) => setMemoryStatus(s))
                .catch(() => {});
            },
            onStatus: ({ stage, message, auto_web_search }) => {
              setConversations((prev) =>
                prev.map((c) =>
                  c.id === resolvedConvId
                    ? {
                        ...c,
                        messages: c.messages.map((m) =>
                          m.id === assistantMsgId
                            ? {
                                ...m,
                                statusLabel:
                                  stage === 'web_search_done' ? null : (message || m.statusLabel),
                                autoWebSearched:
                                  stage === 'web_search_done' || auto_web_search
                                    ? true
                                    : m.autoWebSearched,
                              }
                            : m
                        ),
                      }
                    : c
                )
              );
            },
            onModelSwitch: ({ message }) => {
              setConversations((prev) =>
                prev.map((c) =>
                  c.id === resolvedConvId
                    ? {
                        ...c,
                        messages: c.messages.map((m) =>
                          m.id === assistantMsgId
                            ? {
                                ...m,
                                modelSwitched: true,
                                modelSwitchMessage: message || 'Switched model to continue',
                                statusLabel: message || 'Switching model to continue…',
                              }
                            : m
                        ),
                      }
                    : c
                )
              );
            },
            onPartialSaved: ({ message_id, incomplete, incomplete_reason, resume_available }) => {
              setConversations((prev) =>
                prev.map((c) =>
                  c.id === resolvedConvId
                    ? {
                        ...c,
                        messages: c.messages.map((m) =>
                          m.id === assistantMsgId
                            ? {
                                ...m,
                                dbId: message_id ?? m.dbId,
                                statusLabel: null,
                                incomplete: Boolean(incomplete),
                                incompleteReason: incomplete_reason ?? 'rate_limit',
                                resumeAvailable: Boolean(resume_available ?? incomplete),
                                isError: false,
                              }
                            : m
                        ),
                      }
                    : c
                )
              );
            },
            onDelta: ({ content, reasoning }) => {
              setStreamStatus('streaming');
              if (content) rawContent += content;
              if (reasoning) streamReasoning += reasoning;
              const parsed = splitThinkingTags(rawContent);
              const combinedReasoning =
                [streamReasoning, parsed.reasoning].filter(Boolean).join('\n').trim() || null;

              setConversations((prev) =>
                prev.map((c) =>
                  c.id === resolvedConvId
                    ? {
                        ...c,
                        messages: c.messages.map((m) =>
                          m.id === assistantMsgId
                            ? {
                                ...m,
                                content: parsed.content,
                                reasoning: combinedReasoning,
                                statusLabel: null,
                              }
                            : m
                        ),
                      }
                    : c
                )
              );
            },
            onTitle: ({ conversation_id, title }) => {
              setConversations((prev) =>
                prev.map((c) =>
                  c.id === conversation_id
                    ? { ...c, title: mergeConversationTitle(c.title, title) }
                    : c
                )
              );
            },
            onDone: ({
              message_id,
              routed_via,
              mode,
              auto_mode,
              images,
              incomplete,
              incomplete_reason,
              resume_available,
            }) => {
              setConversations((prev) =>
                prev.map((c) =>
                  c.id === resolvedConvId
                    ? {
                        ...c,
                        messages: c.messages.map((m) =>
                          m.id === assistantMsgId
                            ? {
                                ...m,
                                dbId: message_id ?? m.dbId,
                                routedVia: routed_via ?? m.routedVia,
                                mode: mode ?? m.mode,
                                autoMode: auto_mode !== undefined ? auto_mode : m.autoMode,
                                images: mergeImages(m.images, images),
                                statusLabel: null,
                                incomplete:
                                  incomplete !== undefined ? Boolean(incomplete) : m.incomplete,
                                incompleteReason:
                                  incomplete_reason !== undefined
                                    ? incomplete_reason
                                    : m.incompleteReason,
                                resumeAvailable:
                                  resume_available !== undefined
                                    ? Boolean(resume_available)
                                    : m.resumeAvailable,
                              }
                            : m
                        ),
                      }
                    : c
                )
              );
            },
            onError: (errMsg) => {
              setConversations((prev) =>
                prev.map((c) =>
                  c.id === resolvedConvId
                    ? {
                        ...c,
                        messages: c.messages.map((m) => {
                          if (m.id !== assistantMsgId) return m;
                          const hasProgress =
                            Boolean(m.content && m.content.trim().length > 0) ||
                            Boolean(m.toolActivities && m.toolActivities.length > 0);
                          if (hasProgress) {
                            return {
                              ...m,
                              statusLabel: null,
                              incomplete: true,
                              incompleteReason: /429|rate|limit|quota/i.test(errMsg)
                                ? 'rate_limit'
                                : 'provider_error',
                              resumeAvailable: true,
                              isError: false,
                            };
                          }
                          const isLocalTransportError = /econnrefused|connection refused|failed to fetch|connecterror|networkerror|all connection attempts failed|unreachable/i.test(
                            errMsg
                          );
                          const formattedErr = isLocalTransportError
                            ? `Could not reach Model Router: ${errMsg}`
                            : errMsg ||
                              'All attempted AI providers returned temporary errors — try again or switch models.';
                          return {
                            ...m,
                            statusLabel: null,
                            content: formattedErr,
                            isError: true,
                          };
                        }),
                      }
                    : c
                )
              );
            },
          },
          controller.signal
        );
      } catch (err) {
        if ((err as Error).name !== 'AbortError') {
          const message = (err as Error).message || 'Connection error';
          setConversations((prev) =>
            prev.map((c) =>
              c.id === resolvedConvId
                ? {
                    ...c,
                    messages: c.messages.map((m) => {
                      if (m.id !== assistantMsgId) return m;
                      const hasProgress =
                        Boolean(m.content && m.content.trim().length > 0) ||
                        Boolean(m.toolActivities && m.toolActivities.length > 0);
                      if (hasProgress) {
                        return {
                          ...m,
                          statusLabel: null,
                          incomplete: true,
                          incompleteReason: 'provider_error',
                          resumeAvailable: true,
                          isError: false,
                        };
                      }
                      return {
                        ...m,
                        statusLabel: null,
                        content: `I encountered a connection issue while reaching OpenSolen's backend (${message}). Make sure the backend (:8080) and Model Router (:3001) are running.`,
                        isError: true,
                      };
                    }),
                  }
                : c
            )
          );
        }
      } finally {
        setPendingApproval(null);
        setIsGenerating(false);
        setStreamStatus('idle');
        setStreamingConvId(null);
        abortControllerRef.current = null;
      }
    },
    [
      activeConvId,
      activeConversation?.notebookId,
      activeNotebookId,
      agentMode,
      attachedSourceIds,
      clearAttachedSources,
      clearPendingImages,
      deepResearch,
      deepThink,
      escalate,
      input,
      isGenerating,
      knowledgeSources,
      pendingImages,
      searchAllDocs,
      selectedAssistant,
      selectedModelId,
      setActiveConvId,
      setConversations,
      setInput,
      setMemoryStatus,
      setNotebooks,
    ]
  );

  const handleRegenerate = useCallback(
    async (msgIndex: number) => {
      if (!activeConversation || isGenerating) return;
      const targetMsg = activeConversation.messages[msgIndex];
      if (!targetMsg || targetMsg.role !== 'assistant') return;

      const convId = activeConversation.id;
      const targetUiId = targetMsg.id;

      // Find the preceding user prompt in case this assistant bubble is an unsaved client-side error
      let prevUserMsg: UIMessage | null = null;
      for (let i = msgIndex - 1; i >= 0; i -= 1) {
        const candidate = activeConversation.messages[i];
        if (candidate?.role === 'user') {
          prevUserMsg = candidate;
          break;
        }
      }

      if (targetMsg.isError || targetMsg.dbId == null) {
        if (prevUserMsg?.content?.trim()) {
          setConversations((prev) =>
            prev.map((c) =>
              c.id === convId
                ? { ...c, messages: c.messages.filter((m) => m.id !== targetUiId) }
                : c
            )
          );
          await handleSendMessage(prevUserMsg.content);
        }
        return;
      }

      const regenNowIso = new Date().toISOString();
      const regenNowTime = formatTime(regenNowIso);
      setConversations((prev) =>
        prev.map((c) =>
          c.id === convId
            ? {
                ...c,
                updatedAt: regenNowTime,
                updatedAtIso: regenNowIso,
                group: 'Today',
                messages: c.messages.map((m) =>
                  m.id === targetUiId
                    ? {
                        ...m,
                        content: '',
                        reasoning: null,
                        routedVia: null,
                        escalated: escalate,
                        toolActivities: [],
                        sources: undefined,
                        isError: false,
                        incomplete: false,
                        incompleteReason: null,
                        resumeAvailable: false,
                      }
                    : m
                ),
              }
            : c
        )
      );

      setIsGenerating(true);
      setStreamStatus('submitted');
      setStreamingConvId(convId);
      const controller = new AbortController();
      abortControllerRef.current = controller;

      let rawContent = '';
      let streamReasoning = '';

      try {
        await streamRegenerate(
          {
            conversation_id: convId,
            message_id: targetMsg.dbId,
            model: selectedModelId,
            assistant: selectedAssistant || activeConversation.assistant || 'auto',
            deep_think: deepThink,
            escalate,
            knowledge_source_ids: attachedSourceIds.length > 0 ? attachedSourceIds : undefined,
            search_all_documents: searchAllDocs,
          },
          {
            onSources: ({ sources }) => {
              setConversations((prev) =>
                prev.map((c) =>
                  c.id === convId
                    ? {
                        ...c,
                        messages: c.messages.map((m) =>
                          m.id === targetUiId ? { ...m, sources } : m
                        ),
                      }
                    : c
                )
              );
            },
            onMeta: ({ routed_via, mode, auto_mode, routing_tier, escalated }) => {
              setConversations((prev) =>
                prev.map((c) =>
                  c.id === convId
                    ? {
                        ...c,
                        messages: c.messages.map((m) =>
                          m.id === targetUiId
                            ? {
                                ...m,
                                routedVia: routed_via ?? m.routedVia,
                                mode: mode ?? m.mode,
                                autoMode: auto_mode !== undefined ? auto_mode : m.autoMode,
                                routingTier: routing_tier ?? m.routingTier,
                                escalated: escalated !== undefined ? escalated : m.escalated,
                              }
                            : m
                        ),
                      }
                    : c
                )
              );
            },
            onToolApprovalRequired: (approval) => {
              setPendingApproval(approval);
            },
            onToolStart: ({ id, name, arguments: args }) => {
              setPendingApproval((prev) => (prev?.tool_call_id === id ? null : prev));
              setConversations((prev) =>
                prev.map((c) =>
                  c.id === convId
                    ? {
                        ...c,
                        messages: c.messages.map((m) =>
                          m.id === targetUiId
                            ? {
                                ...m,
                                toolActivities: [
                                  ...(m.toolActivities || []),
                                  { id, name, arguments: args, status: 'running' },
                                ],
                              }
                            : m
                        ),
                      }
                    : c
                )
              );
            },
            onToolResult: ({ id, name, summary, ok, images }) => {
              setPendingApproval((prev) => (prev?.tool_call_id === id ? null : prev));
              setConversations((prev) =>
                prev.map((c) =>
                  c.id === convId
                    ? {
                        ...c,
                        messages: c.messages.map((m) => {
                          if (m.id !== targetUiId) return m;
                          const existing = m.toolActivities || [];
                          const hasItem = existing.some((t) => t.id === id);
                          const nextActivities: ToolActivityItem[] = hasItem
                            ? existing.map((t) =>
                                t.id === id
                                  ? { ...t, name, summary, status: ok ? 'done' : 'error' }
                                  : t
                              )
                            : [
                                ...existing,
                                { id, name, arguments: {}, summary, status: ok ? 'done' : 'error' },
                              ];
                          return {
                            ...m,
                            toolActivities: nextActivities,
                            images: mergeImages(m.images, images),
                          };
                        }),
                      }
                    : c
                )
              );
            },
            onStatus: ({ stage, message }) => {
              setStreamStatus('streaming');
              setConversations((prev) =>
                prev.map((c) =>
                  c.id === convId
                    ? {
                        ...c,
                        messages: c.messages.map((m) =>
                          m.id === targetUiId
                            ? { ...m, statusLabel: stage === 'web_search_done' ? null : (message || m.statusLabel) }
                            : m
                        ),
                      }
                    : c
                )
              );
            },
            onDelta: ({ content, reasoning }) => {
              setStreamStatus('streaming');
              if (content) rawContent += content;
              if (reasoning) streamReasoning += reasoning;
              const parsed = splitThinkingTags(rawContent);
              const combinedReasoning =
                [streamReasoning, parsed.reasoning].filter(Boolean).join('\n').trim() || null;

              setConversations((prev) =>
                prev.map((c) =>
                  c.id === convId
                    ? {
                        ...c,
                        messages: c.messages.map((m) =>
                          m.id === targetUiId
                            ? { ...m, content: parsed.content, reasoning: combinedReasoning, statusLabel: null }
                            : m
                        ),
                      }
                    : c
                )
              );
            },
            onDone: ({ message_id, routed_via, mode, auto_mode }) => {
              setConversations((prev) =>
                prev.map((c) =>
                  c.id === convId
                    ? {
                        ...c,
                        messages: c.messages.map((m) =>
                          m.id === targetUiId
                            ? {
                                ...m,
                                dbId: message_id ?? m.dbId,
                                routedVia: routed_via ?? m.routedVia,
                                mode: mode ?? m.mode,
                                autoMode: auto_mode !== undefined ? auto_mode : m.autoMode,
                              }
                            : m
                        ),
                      }
                    : c
                )
              );
              fetchConversation(convId)
                .then((detail) => {
                  if (!detail || !Array.isArray(detail.messages)) return;
                  setConversations((prev) =>
                    prev.map((c) =>
                      c.id === convId
                        ? { ...c, messages: mapBackendMessages(detail.messages) }
                        : c
                    )
                  );
                })
                .catch(() => {});
            },
            onError: (errMsg) => {
              showToast(`Regenerate failed: ${errMsg}`);
            },
          },
          controller.signal
        );
      } catch (err) {
        if ((err as Error).name !== 'AbortError') {
          const errText = (err as Error).message || '';
          if (/404|not found/i.test(errText) && prevUserMsg?.content?.trim()) {
            setConversations((prev) =>
              prev.map((c) =>
                c.id === convId
                  ? { ...c, messages: c.messages.filter((m) => m.id !== targetUiId) }
                  : c
              )
            );
            setIsGenerating(false);
            setStreamingConvId(null);
            setPendingApproval(null);
            abortControllerRef.current = null;
            await handleSendMessage(prevUserMsg.content);
            return;
          }
          showToast(`Regenerate failed: ${errText}`);
        }
      } finally {
        setIsGenerating(false);
        setStreamStatus('idle');
        setStreamingConvId(null);
        setPendingApproval(null);
        abortControllerRef.current = null;
      }
    },
    [
      activeConversation,
      attachedSourceIds,
      deepThink,
      escalate,
      handleSendMessage,
      isGenerating,
      searchAllDocs,
      selectedAssistant,
      selectedModelId,
      setConversations,
      showToast,
    ]
  );

  const handleSubmitEditMessage = useCallback(
    async (msgIndex: number) => {
      if (!activeConversation || isGenerating) return;
      const targetMsg = activeConversation.messages[msgIndex];
      const nextContent = editingMsgDraft.trim();
      if (!targetMsg || targetMsg.role !== 'user' || targetMsg.dbId == null || !nextContent) {
        return;
      }

      const convId = activeConversation.id;
      const nowTime = formatTime();
      const assistantMsgId = `a-${Date.now() + 1}`;
      const placeholderAiMsg: UIMessage = {
        id: assistantMsgId,
        role: 'assistant',
        model: selectedModelId === 'auto' ? 'OpenSolen' : selectedModelId,
        content: '',
        reasoning: null,
        routedVia: null,
        mode: null,
        autoMode: undefined,
        escalated: escalate,
        timestamp: nowTime,
        feedback: null,
      };

      const editNowIso = new Date().toISOString();
      setEditingMsgId(null);
      setEditingMsgDraft('');
      setConversations((prev) =>
        prev.map((c) => {
          if (c.id !== convId) return c;
          const kept = c.messages.slice(0, msgIndex + 1).map((m, i) =>
            i === msgIndex ? { ...m, content: nextContent, timestamp: nowTime } : m
          );
          return {
            ...c,
            messages: [...kept, placeholderAiMsg],
            updatedAt: nowTime,
            updatedAtIso: editNowIso,
            group: 'Today',
          };
        })
      );

      setIsGenerating(true);
      setStreamStatus('submitted');
      setStreamingConvId(convId);
      const controller = new AbortController();
      abortControllerRef.current = controller;

      let rawContent = '';
      let streamReasoning = '';

      try {
        await streamEditMessage(
          {
            conversation_id: convId,
            message_id: targetMsg.dbId,
            content: nextContent,
            model: selectedModelId,
            assistant: selectedAssistant || activeConversation.assistant || 'auto',
            deep_think: deepThink,
            escalate,
            knowledge_source_ids: attachedSourceIds.length > 0 ? attachedSourceIds : undefined,
            search_all_documents: searchAllDocs,
          },
          {
            onSources: ({ sources }) => {
              setConversations((prev) =>
                prev.map((c) =>
                  c.id === convId
                    ? {
                        ...c,
                        messages: c.messages.map((m) =>
                          m.id === assistantMsgId ? { ...m, sources } : m
                        ),
                      }
                    : c
                )
              );
            },
            onMeta: ({ routed_via, mode, auto_mode, routing_tier, escalated }) => {
              setConversations((prev) =>
                prev.map((c) =>
                  c.id === convId
                    ? {
                        ...c,
                        messages: c.messages.map((m) =>
                          m.id === assistantMsgId
                            ? {
                                ...m,
                                routedVia: routed_via ?? m.routedVia,
                                mode: mode ?? m.mode,
                                autoMode: auto_mode !== undefined ? auto_mode : m.autoMode,
                                routingTier: routing_tier ?? m.routingTier,
                                escalated: escalated !== undefined ? escalated : m.escalated,
                              }
                            : m
                        ),
                      }
                    : c
                )
              );
            },
            onToolApprovalRequired: (approval) => {
              setPendingApproval(approval);
            },
            onToolStart: ({ id, name, arguments: args }) => {
              setPendingApproval((prev) => (prev?.tool_call_id === id ? null : prev));
              setConversations((prev) =>
                prev.map((c) =>
                  c.id === convId
                    ? {
                        ...c,
                        messages: c.messages.map((m) =>
                          m.id === assistantMsgId
                            ? {
                                ...m,
                                toolActivities: [
                                  ...(m.toolActivities || []),
                                  { id, name, arguments: args, status: 'running' },
                                ],
                              }
                            : m
                        ),
                      }
                    : c
                )
              );
            },
            onToolResult: ({ id, name, summary, ok, images }) => {
              setPendingApproval((prev) => (prev?.tool_call_id === id ? null : prev));
              setConversations((prev) =>
                prev.map((c) =>
                  c.id === convId
                    ? {
                        ...c,
                        messages: c.messages.map((m) => {
                          if (m.id !== assistantMsgId) return m;
                          const existing = m.toolActivities || [];
                          const hasItem = existing.some((t) => t.id === id);
                          const nextActivities: ToolActivityItem[] = hasItem
                            ? existing.map((t) =>
                                t.id === id
                                  ? { ...t, name, summary, status: ok ? 'done' : 'error' }
                                  : t
                              )
                            : [
                                ...existing,
                                { id, name, arguments: {}, summary, status: ok ? 'done' : 'error' },
                              ];
                          return {
                            ...m,
                            toolActivities: nextActivities,
                            images: mergeImages(m.images, images),
                          };
                        }),
                      }
                    : c
                )
              );
            },
            onConversation: () => {
              setStreamStatus('streaming');
            },
            onStatus: ({ stage, message }) => {
              setStreamStatus('streaming');
              setConversations((prev) =>
                prev.map((c) =>
                  c.id === convId
                    ? {
                        ...c,
                        messages: c.messages.map((m) =>
                          m.id === assistantMsgId
                            ? { ...m, statusLabel: stage === 'web_search_done' ? null : (message || m.statusLabel) }
                            : m
                        ),
                      }
                    : c
                )
              );
            },
            onDelta: ({ content, reasoning }) => {
              setStreamStatus('streaming');
              if (content) rawContent += content;
              if (reasoning) streamReasoning += reasoning;
              const parsed = splitThinkingTags(rawContent);
              const combinedReasoning =
                [streamReasoning, parsed.reasoning].filter(Boolean).join('\n').trim() || null;
              setConversations((prev) =>
                prev.map((c) =>
                  c.id === convId
                    ? {
                        ...c,
                        messages: c.messages.map((m) =>
                          m.id === assistantMsgId
                            ? { ...m, content: parsed.content, reasoning: combinedReasoning, statusLabel: null }
                            : m
                        ),
                      }
                    : c
                )
              );
            },
            onDone: ({ message_id, routed_via, mode, auto_mode }) => {
              setConversations((prev) =>
                prev.map((c) =>
                  c.id === convId
                    ? {
                        ...c,
                        messages: c.messages.map((m) =>
                          m.id === assistantMsgId
                            ? {
                                ...m,
                                dbId: message_id ?? m.dbId,
                                routedVia: routed_via ?? m.routedVia,
                                mode: mode ?? m.mode,
                                autoMode: auto_mode !== undefined ? auto_mode : m.autoMode,
                              }
                            : m
                        ),
                      }
                    : c
                )
              );
              fetchConversation(convId)
                .then((detail) => {
                  if (!detail || !Array.isArray(detail.messages)) return;
                  setConversations((prev) =>
                    prev.map((c) =>
                      c.id === convId
                        ? { ...c, messages: mapBackendMessages(detail.messages) }
                        : c
                    )
                  );
                })
                .catch(() => {});
            },
            onError: (errMsg) => {
              showToast(`Edit resend failed: ${errMsg}`);
            },
          },
          controller.signal
        );
      } catch (err) {
        if ((err as Error).name !== 'AbortError') {
          showToast(`Edit resend failed: ${(err as Error).message}`);
        }
      } finally {
        setIsGenerating(false);
        setStreamStatus('idle');
        setStreamingConvId(null);
        setPendingApproval(null);
        abortControllerRef.current = null;
      }
    },
    [
      activeConversation,
      attachedSourceIds,
      deepThink,
      editingMsgDraft,
      escalate,
      isGenerating,
      searchAllDocs,
      selectedAssistant,
      selectedModelId,
      setConversations,
      showToast,
    ]
  );

  const handleSwitchBranch = useCallback(
    async (messageId: number) => {
      if (!activeConversation || isGenerating) return;
      const convId = activeConversation.id;
      try {
        const res = await selectConversationBranch(convId, messageId);
        setConversations((prev) =>
          prev.map((c) =>
            c.id === convId
              ? { ...c, messages: mapBackendMessages(res.messages || []), loaded: true }
              : c
          )
        );
      } catch (err) {
        showToast(err instanceof Error ? err.message : 'Failed to switch branch');
      }
    },
    [activeConversation, isGenerating, setConversations, showToast]
  );

  const handleContinueMessage = useCallback(
    async (targetMsg: UIMessage) => {
      if (!activeConversation || isGenerating) return;
      const convId = activeConversation.id;
      const targetUiId = targetMsg.id;
      const baseContent = targetMsg.content || '';
      const nowIso = new Date().toISOString();
      const nowTime = formatTime(nowIso);

      setConversations((prev) =>
        prev.map((c) =>
          c.id === convId
            ? {
                ...c,
                updatedAt: nowTime,
                updatedAtIso: nowIso,
                group: 'Today',
                messages: c.messages.map((m) =>
                  m.id === targetUiId
                    ? {
                        ...m,
                        incomplete: false,
                        incompleteReason: null,
                        resumeAvailable: false,
                        statusLabel: 'Continuing response…',
                      }
                    : m
                ),
              }
            : c
        )
      );

      setIsGenerating(true);
      setStreamStatus('streaming');
      setStreamingConvId(convId);
      const controller = new AbortController();
      abortControllerRef.current = controller;
      let appended = '';

      try {
        await streamContinueMessage(
          {
            conversation_id: convId,
            message_id: targetMsg.dbId ?? null,
            model: selectedModelId,
            assistant: selectedAssistant || activeConversation.assistant || 'auto',
          },
          {
            onStatus: ({ message }) => {
              if (!message) return;
              setConversations((prev) =>
                prev.map((c) =>
                  c.id === convId
                    ? {
                        ...c,
                        messages: c.messages.map((m) =>
                          m.id === targetUiId ? { ...m, statusLabel: message } : m
                        ),
                      }
                    : c
                )
              );
            },
            onModelSwitch: ({ message }) => {
              setConversations((prev) =>
                prev.map((c) =>
                  c.id === convId
                    ? {
                        ...c,
                        messages: c.messages.map((m) =>
                          m.id === targetUiId
                            ? {
                                ...m,
                                modelSwitched: true,
                                modelSwitchMessage: message || 'Switched model to continue',
                                statusLabel: message || 'Switching model to continue…',
                              }
                            : m
                        ),
                      }
                    : c
                )
              );
            },
            onDelta: ({ content }) => {
              if (!content) return;
              appended += content;
              const combined = baseContent + appended;
              setConversations((prev) =>
                prev.map((c) =>
                  c.id === convId
                    ? {
                        ...c,
                        messages: c.messages.map((m) =>
                          m.id === targetUiId
                            ? { ...m, content: combined, statusLabel: null }
                            : m
                        ),
                      }
                    : c
                )
              );
            },
            onPartialSaved: ({ incomplete, incomplete_reason, resume_available }) => {
              setConversations((prev) =>
                prev.map((c) =>
                  c.id === convId
                    ? {
                        ...c,
                        messages: c.messages.map((m) =>
                          m.id === targetUiId
                            ? {
                                ...m,
                                statusLabel: null,
                                incomplete: Boolean(incomplete),
                                incompleteReason: incomplete_reason ?? 'rate_limit',
                                resumeAvailable: Boolean(resume_available ?? incomplete),
                              }
                            : m
                        ),
                      }
                    : c
                )
              );
            },
            onDone: ({ routed_via, incomplete, incomplete_reason, resume_available }) => {
              setConversations((prev) =>
                prev.map((c) =>
                  c.id === convId
                    ? {
                        ...c,
                        messages: c.messages.map((m) =>
                          m.id === targetUiId
                            ? {
                                ...m,
                                routedVia: routed_via ?? m.routedVia,
                                statusLabel: null,
                                incomplete: Boolean(incomplete),
                                incompleteReason: incomplete_reason ?? null,
                                resumeAvailable: Boolean(resume_available ?? incomplete),
                              }
                            : m
                        ),
                      }
                    : c
                )
              );
            },
            onError: () => {
              setConversations((prev) =>
                prev.map((c) =>
                  c.id === convId
                    ? {
                        ...c,
                        messages: c.messages.map((m) =>
                          m.id === targetUiId
                            ? {
                                ...m,
                                statusLabel: null,
                                incomplete: true,
                                incompleteReason: 'rate_limit',
                                resumeAvailable: true,
                              }
                            : m
                        ),
                      }
                    : c
                )
              );
            },
          },
          controller.signal
        );
      } catch (err) {
        if ((err as Error).name !== 'AbortError') {
          setConversations((prev) =>
            prev.map((c) =>
              c.id === convId
                ? {
                    ...c,
                    messages: c.messages.map((m) =>
                      m.id === targetUiId
                        ? {
                            ...m,
                            statusLabel: null,
                            incomplete: true,
                            incompleteReason: 'provider_error',
                            resumeAvailable: true,
                          }
                        : m
                    ),
                  }
                : c
            )
          );
        }
      } finally {
        setIsGenerating(false);
        setStreamStatus('idle');
        setStreamingConvId(null);
        abortControllerRef.current = null;
      }
    },
    [activeConversation, isGenerating, selectedAssistant, selectedModelId, setConversations]
  );

  const handleResumeStream = useCallback(
    async (convId: string) => {
      if (!convId || convId.startsWith('temp-') || isGenerating) return;

      // Hydrate any pending approval for this conversation on load/reattach
      fetchConversationPendingApprovals(convId)
        .then((approvals) => {
          if (approvals.length > 0) {
            setPendingApproval(approvals[0]);
          }
        })
        .catch(() => {});

      const controller = new AbortController();
      abortControllerRef.current = controller;
      const assistantMsgId = `a-resume-${Date.now()}`;
      let attached = false;
      let rawContent = '';
      let streamReasoning = '';

      // Immediately enter generating state and place an in-flight assistant placeholder
      // BEFORE waiting for the first SSE event so Ctrl+R never hides Thinking… or the Stop button.
      setIsGenerating(true);
      setStreamStatus('submitted');
      setStreamingConvId(convId);
      setConversations((prev) =>
        prev.map((c) => {
          if (c.id !== convId) return c;
          const last = c.messages[c.messages.length - 1];
          if (last?.id === assistantMsgId) return c;
          if (last?.role === 'assistant' && !last.content && !last.dbId) return c;
          return {
            ...c,
            messages: [
              ...c.messages,
              {
                id: assistantMsgId,
                role: 'assistant',
                model: 'OpenSolen',
                content: '',
                reasoning: null,
                timestamp: formatTime(),
                feedback: null,
              },
            ],
          };
        })
      );

      try {
        const ensureAssistantBubble = () => {
          if (attached) return;
          attached = true;
          setIsGenerating(true);
          setStreamStatus('streaming');
          setStreamingConvId(convId);
          setConversations((prev) =>
            prev.map((c) => {
              if (c.id !== convId) return c;
              const last = c.messages[c.messages.length - 1];
              if (last?.id === assistantMsgId) return c;
              return {
                ...c,
                messages: [
                  ...c.messages,
                  {
                    id: assistantMsgId,
                    role: 'assistant',
                    model: 'OpenSolen',
                    content: '',
                    reasoning: null,
                    timestamp: formatTime(),
                    feedback: null,
                  },
                ],
              };
            })
          );
        };

        const didAttach = await resumeChatStream(
          convId,
          {
            onStatus: ({ stage, message, auto_web_search }) => {
              ensureAssistantBubble();
              setConversations((prev) =>
                prev.map((c) =>
                  c.id === convId
                    ? {
                        ...c,
                        messages: c.messages.map((m) =>
                          m.id === assistantMsgId
                            ? {
                                ...m,
                                statusLabel:
                                  stage === 'web_search_done' ? null : (message || m.statusLabel),
                                autoWebSearched:
                                  stage === 'web_search_done' || auto_web_search
                                    ? true
                                    : m.autoWebSearched,
                              }
                            : m
                        ),
                      }
                    : c
                )
              );
            },
            onModelSwitch: ({ message }) => {
              ensureAssistantBubble();
              setConversations((prev) =>
                prev.map((c) =>
                  c.id === convId
                    ? {
                        ...c,
                        messages: c.messages.map((m) =>
                          m.id === assistantMsgId
                            ? {
                                ...m,
                                modelSwitched: true,
                                modelSwitchMessage: message || 'Switched model to continue',
                                statusLabel: message || 'Switching model to continue…',
                              }
                            : m
                        ),
                      }
                    : c
                )
              );
            },
            onToolApprovalRequired: (approval) => {
              ensureAssistantBubble();
              setPendingApproval(approval);
            },
            onToolStart: ({ id, name, arguments: args, args_preview }) => {
              ensureAssistantBubble();
              setPendingApproval((prev) => (prev?.tool_call_id === id ? null : prev));
              setConversations((prev) =>
                prev.map((c) =>
                  c.id === convId
                    ? {
                        ...c,
                        messages: c.messages.map((m) =>
                          m.id === assistantMsgId
                            ? {
                                ...m,
                                toolActivities: [
                                  ...(m.toolActivities || []),
                                  {
                                    id,
                                    name,
                                    arguments: args,
                                    argsPreview: args_preview,
                                    status: 'running',
                                  },
                                ],
                              }
                            : m
                        ),
                      }
                    : c
                )
              );
            },
            onToolResult: ({ id, name, summary, ok, result_preview, error_message, denied, images }) => {
              ensureAssistantBubble();
              const nextStatus: ToolActivityItem['status'] = ok
                ? 'done'
                : denied
                ? 'denied'
                : 'error';
              setPendingApproval((prev) => (prev?.tool_call_id === id ? null : prev));
              setConversations((prev) =>
                prev.map((c) =>
                  c.id === convId
                    ? {
                        ...c,
                        messages: c.messages.map((m) => {
                          if (m.id !== assistantMsgId) return m;
                          const existing = m.toolActivities || [];
                          const hasItem = existing.some((t) => t.id === id);
                          const nextActivities: ToolActivityItem[] = hasItem
                            ? existing.map((t) =>
                                t.id === id
                                  ? {
                                      ...t,
                                      name,
                                      summary,
                                      resultPreview: result_preview ?? t.resultPreview,
                                      errorMessage: error_message ?? t.errorMessage,
                                      status: nextStatus,
                                    }
                                  : t
                              )
                            : [
                                ...existing,
                                {
                                  id,
                                  name,
                                  arguments: {},
                                  summary,
                                  resultPreview: result_preview,
                                  errorMessage: error_message,
                                  status: nextStatus,
                                },
                              ];
                          return {
                            ...m,
                            toolActivities: nextActivities,
                            images: mergeImages(m.images, images),
                          };
                        }),
                      }
                    : c
                )
              );
            },
            onDelta: ({ content, reasoning }) => {
              ensureAssistantBubble();
              if (content) rawContent += content;
              if (reasoning) streamReasoning += reasoning;
              const parsed = splitThinkingTags(rawContent);
              const combinedReasoning =
                [streamReasoning, parsed.reasoning].filter(Boolean).join('\n').trim() || null;
              setConversations((prev) =>
                prev.map((c) =>
                  c.id === convId
                    ? {
                        ...c,
                        messages: c.messages.map((m) =>
                          m.id === assistantMsgId
                            ? {
                                ...m,
                                content: parsed.content,
                                reasoning: combinedReasoning,
                                statusLabel: null,
                              }
                            : m
                        ),
                      }
                    : c
                )
              );
            },
            onMemoryUpdated: ({ title, summary, tool }) => {
              ensureAssistantBubble();
              setConversations((prev) =>
                prev.map((c) =>
                  c.id === convId
                    ? {
                        ...c,
                        messages: c.messages.map((m) =>
                          m.id === assistantMsgId
                            ? {
                                ...m,
                                memoryUpdates: [
                                  ...(m.memoryUpdates || []),
                                  { title, summary, tool },
                                ],
                              }
                            : m
                        ),
                      }
                    : c
                )
              );
              fetchMemoryStatus().then(setMemoryStatus).catch(() => {});
            },
            onTitle: ({ conversation_id, title }) => {
              setConversations((prev) =>
                prev.map((c) =>
                  c.id === conversation_id
                    ? { ...c, title: mergeConversationTitle(c.title, title) }
                    : c
                )
              );
            },
            onPartialSaved: ({ message_id, incomplete, incomplete_reason, resume_available }) => {
              ensureAssistantBubble();
              setConversations((prev) =>
                prev.map((c) =>
                  c.id === convId
                    ? {
                        ...c,
                        messages: c.messages.map((m) =>
                          m.id === assistantMsgId
                            ? {
                                ...m,
                                dbId: message_id ?? m.dbId,
                                statusLabel: null,
                                incomplete: Boolean(incomplete),
                                incompleteReason: incomplete_reason ?? 'rate_limit',
                                resumeAvailable: Boolean(resume_available ?? incomplete),
                              }
                            : m
                        ),
                      }
                    : c
                )
              );
            },
            onSources: ({ sources, web_sources }) => {
              ensureAssistantBubble();
              setConversations((prev) =>
                prev.map((c) =>
                  c.id === convId
                    ? {
                        ...c,
                        messages: c.messages.map((m) =>
                          m.id === assistantMsgId
                            ? {
                                ...m,
                                sources: sources && sources.length > 0 ? sources : m.sources,
                                webSources:
                                  web_sources && web_sources.length > 0
                                    ? web_sources
                                    : m.webSources,
                              }
                            : m
                        ),
                      }
                    : c
                )
              );
            },
            onResearchProgress: (progress) => {
              ensureAssistantBubble();
              setConversations((prev) =>
                prev.map((c) =>
                  c.id === convId
                    ? {
                        ...c,
                        messages: c.messages.map((m) =>
                          m.id === assistantMsgId
                            ? { ...m, researchProgress: progress, isDeepResearch: true }
                            : m
                        ),
                      }
                    : c
                )
              );
            },
            onResearchReport: (report) => {
              ensureAssistantBubble();
              setConversations((prev) =>
                prev.map((c) =>
                  c.id === convId
                    ? {
                        ...c,
                        messages: c.messages.map((m) =>
                          m.id === assistantMsgId
                            ? {
                                ...m,
                                researchReport: report,
                                webSources: report.used_sources || m.webSources,
                                content: report.summary || m.content,
                                statusLabel: null,
                                isDeepResearch: true,
                              }
                            : m
                        ),
                      }
                    : c
                )
              );
              onResearchReportReady?.(report);
            },
            onBrowserState: (browserState) => {
              onBrowserState?.(browserState);
            },
            onDone: ({
              message_id,
              routed_via,
              mode,
              auto_mode,
              incomplete,
              incomplete_reason,
              resume_available,
            }) => {
              if (!attached) return;
              setConversations((prev) =>
                prev.map((c) =>
                  c.id === convId
                    ? {
                        ...c,
                        messages: c.messages.map((m) =>
                          m.id === assistantMsgId
                            ? {
                                ...m,
                                dbId: message_id ?? m.dbId,
                                routedVia: routed_via ?? m.routedVia,
                                mode: mode ?? m.mode,
                                autoMode: auto_mode !== undefined ? auto_mode : m.autoMode,
                                statusLabel: null,
                                incomplete: Boolean(incomplete),
                                incompleteReason: incomplete_reason ?? null,
                                resumeAvailable: Boolean(resume_available ?? incomplete),
                              }
                            : m
                        ),
                      }
                    : c
                )
              );
            },
          },
          controller.signal
        );
        if (!didAttach) {
          // Stream finished just before we attached — remove empty placeholder and refresh DB
          setConversations((prev) =>
            prev.map((c) =>
              c.id === convId
                ? { ...c, messages: c.messages.filter((m) => m.id !== assistantMsgId) }
                : c
            )
          );
        }
        fetchConversation(convId)
          .then((detail) => {
            if (!detail || !Array.isArray(detail.messages)) return;
            setConversations((prev) =>
              prev.map((c) =>
                c.id === convId
                  ? { ...c, messages: mapBackendMessages(detail.messages), loaded: true }
                  : c
              )
            );
          })
          .catch(() => {});
      } catch {
        // Ignore aborted or 404 resume attempts
        if (!attached) {
          setConversations((prev) =>
            prev.map((c) =>
              c.id === convId
                ? { ...c, messages: c.messages.filter((m) => m.id !== assistantMsgId) }
                : c
            )
          );
        }
      } finally {
        setIsGenerating(false);
        setStreamStatus('idle');
        setStreamingConvId(null);
        abortControllerRef.current = null;
      }
    },
    [isGenerating, onResearchReportReady, setConversations, setMemoryStatus]
  );

  const handleStartResearchPlan = useCallback(
    async (payload: {
      planId: string;
      messageId?: number;
      steps: ResearchPlanStep[];
      additionalInstructions: string;
      depthTier: 'focused' | 'comprehensive' | 'exhaustive';
    }) => {
      if (!activeConversation || isGenerating) return;
      const convId = activeConversation.id;
      const targetMsg = activeConversation.messages.find(
        (m) =>
          (payload.messageId != null && m.dbId === payload.messageId) ||
          m.researchPlan?.plan_id === payload.planId
      );
      const targetUiId = targetMsg?.id;
      const liveProgressMsgId = `a-research-${Date.now()}`;
      const initialProgress = {
        stage: 'searching' as const,
        message: 'Starting adaptive multi-wave research…',
        queries: [] as string[],
        sources: [],
        source_count: 0,
        scanned_count: 0,
      };

      // Immediately update the Plan Card AND mount a live assistant progress bubble
      // (matching resumeActiveStream / GET /api/conversations/{id}) so Planned Queries,
      // Verified Sources, and section progress render in real time without refreshing.
      setConversations((prev) =>
        prev.map((c) => {
          if (c.id !== convId) return c;
          const updatedMessages = c.messages.map((m) =>
            m.id === targetUiId
              ? {
                  ...m,
                  researchPlan: m.researchPlan
                    ? { ...m.researchPlan, steps: payload.steps, status: 'running' as const }
                    : m.researchPlan,
                  researchProgress: initialProgress,
                }
              : m
          );
          return {
            ...c,
            messages: [
              ...updatedMessages,
              {
                id: liveProgressMsgId,
                role: 'assistant' as const,
                model: selectedModelId === 'auto' ? 'OpenSolen' : selectedModelId,
                content: '',
                reasoning: null,
                timestamp: formatTime(),
                feedback: null,
                isDeepResearch: true,
                researchProgress: initialProgress,
              },
            ],
          };
        })
      );

      setIsGenerating(true);
      setStreamStatus('streaming');
      setStreamingConvId(convId);
      const controller = new AbortController();
      abortControllerRef.current = controller;

      const revertPlanOnFailure = (errMsg?: string) => {
        setConversations((prev) =>
          prev.map((c) => {
            if (c.id !== convId) return c;
            return {
              ...c,
              messages: c.messages
                .filter((m) => m.id !== liveProgressMsgId || Boolean(m.researchReport))
                .map((m) =>
                  m.id === targetUiId
                    ? {
                        ...m,
                        researchPlan: m.researchPlan
                          ? { ...m.researchPlan, status: 'awaiting_approval' as const }
                          : m.researchPlan,
                        researchProgress: null,
                      }
                    : m
                ),
            };
          })
        );
        if (errMsg) showToast(`Deep Research failed: ${errMsg}`);
      };

      try {
        await streamExecuteResearchPlan(
          {
            conversation_id: convId,
            plan_id: payload.planId,
            message_id: payload.messageId ?? targetMsg?.dbId ?? null,
            steps: payload.steps,
            additional_instructions: payload.additionalInstructions || undefined,
            depth_tier: payload.depthTier,
            model: selectedModelId,
            escalate,
          },
          {
            onResearchProgress: (progress) => {
              setConversations((prev) =>
                prev.map((c) =>
                  c.id === convId
                    ? {
                        ...c,
                        messages: c.messages.map((m) => {
                          if (m.id !== targetUiId && m.id !== liveProgressMsgId) return m;
                          const mergedQueries =
                            progress.queries && progress.queries.length > 0
                              ? progress.queries
                              : m.researchProgress?.queries || [];
                          const mergedSources =
                            progress.sources && progress.sources.length > 0
                              ? progress.sources
                              : m.researchProgress?.sources || [];
                          const syncedCount = Math.max(
                            progress.scanned_count ?? 0,
                            progress.source_count ?? 0,
                            mergedSources.length
                          );
                          return {
                            ...m,
                            isDeepResearch: true,
                            researchProgress: {
                              ...m.researchProgress,
                              ...progress,
                              queries: mergedQueries,
                              sources: mergedSources,
                              source_count: syncedCount,
                              scanned_count: syncedCount,
                            },
                          };
                        }),
                      }
                    : c
                )
              );
            },
            onResearchReport: (report) => {
              setConversations((prev) =>
                prev.map((c) =>
                  c.id === convId
                    ? {
                        ...c,
                        messages: c.messages.map((m) => {
                          if (m.id === targetUiId) {
                            const finalCount = Math.max(
                              report.total_scanned ?? 0,
                              report.used_sources?.length ?? 0,
                              m.researchProgress?.scanned_count ?? 0
                            );
                            return {
                              ...m,
                              researchPlan: m.researchPlan
                                ? { ...m.researchPlan, status: 'completed' as const }
                                : m.researchPlan,
                              researchProgress: m.researchProgress
                                ? {
                                    ...m.researchProgress,
                                    stage: 'complete',
                                    message: 'Research complete',
                                    source_count: finalCount,
                                    scanned_count: finalCount,
                                  }
                                : m.researchProgress,
                            };
                          }
                          if (m.id === liveProgressMsgId) {
                            const finalCount = Math.max(
                              report.total_scanned ?? 0,
                              report.used_sources?.length ?? 0,
                              m.researchProgress?.scanned_count ?? 0
                            );
                            return {
                              ...m,
                              researchReport: report,
                              webSources: report.used_sources || m.webSources,
                              content: report.summary || m.content,
                              statusLabel: null,
                              isDeepResearch: true,
                              researchProgress: m.researchProgress
                                ? {
                                    ...m.researchProgress,
                                    stage: 'complete',
                                    message: 'Research complete',
                                    source_count: finalCount,
                                    scanned_count: finalCount,
                                  }
                                : m.researchProgress,
                            };
                          }
                          return m;
                        }),
                      }
                    : c
                )
              );
              onResearchReportReady?.(report);
            },
            onError: (errMsg) => {
              revertPlanOnFailure(errMsg);
            },
          },
          controller.signal
        );
      } catch (err) {
        if ((err as Error).name !== 'AbortError') {
          revertPlanOnFailure(
            err instanceof Error ? err.message : 'Deep Research execution failed'
          );
        }
      } finally {
        setIsGenerating(false);
        setStreamStatus('idle');
        setStreamingConvId(null);
        abortControllerRef.current = null;
      }
    },
    [
      activeConversation,
      escalate,
      isGenerating,
      onResearchReportReady,
      selectedModelId,
      setConversations,
      showToast,
    ]
  );

  return {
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
    handleSwitchBranch,
    handleCancelEditMessage,
    handleSendMessage,
    handleRegenerate,
    handleSubmitEditMessage,
    handleContinueMessage,
    handleResumeStream,
    handleStartResearchPlan,
  };
}
