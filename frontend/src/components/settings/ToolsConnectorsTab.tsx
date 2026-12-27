import React, { useState } from 'react';
import {
  CheckCircle2,
  Globe,
  Loader2,
  Plug,
  RefreshCw,
  ShieldCheck,
  Terminal,
} from 'lucide-react';
import {
  type SettingsPayload,
  type TerminalIsolationStatus,
  type TestSearchResponse,
  type ToolServerInfo,
  approveToolPin,
  patchSettings,
  testSearchProvider,
} from '../../api/opensolen';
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

export interface ToolsConnectorsTabProps {
  settings: SettingsPayload;
  toolServers: ToolServerInfo[];
  terminalStatus: TerminalIsolationStatus | null;
  onToggleToolServer: (name: string, enabled: boolean) => void;
  onReconnectToolServer: (name: string) => void;
  onSettingsUpdated: (next: SettingsPayload) => void;
  onSaveStatus: (state: 'saving' | 'saved' | 'error', error?: string) => void;
}

export const ToolsConnectorsTab: React.FC<ToolsConnectorsTabProps> = ({
  settings,
  toolServers,
  terminalStatus,
  onToggleToolServer,
  onReconnectToolServer,
  onSettingsUpdated,
  onSaveStatus,
}) => {
  const [selectedServer, setSelectedServer] = useState<ToolServerInfo | null>(null);
  const [returnFocusEl, setReturnFocusEl] = useState<HTMLElement | null>(null);

  const [searxngUrl, setSearxngUrl] = useState(settings.connectors?.searxng_url || '');
  const [searchKeyInput, setSearchKeyInput] = useState('');
  const [testingSearch, setTestingSearch] = useState(false);
  const [searchResult, setSearchResult] = useState<TestSearchResponse | null>(null);
  const [approvingPin, setApprovingPin] = useState<string | null>(null);

  const activeProvider = settings.connectors?.search_provider || 'duckduckgo';

  const handleSearchProviderChange = async (provider: string) => {
    setSearchResult(null);
    onSaveStatus('saving');
    try {
      const res = await patchSettings({
        connectors: { search_provider: provider },
      });
      onSettingsUpdated(res.settings);
      onSaveStatus('saved');
    } catch (err) {
      onSaveStatus('error', err instanceof Error ? err.message : 'Failed to save search provider.');
    }
  };

  const handleSaveSearchConfig = async () => {
    onSaveStatus('saving');
    try {
      const patch: Record<string, unknown> = {
        connectors: {
          search_provider: activeProvider,
          searxng_url: searxngUrl.trim(),
        },
      };
      if (searchKeyInput.trim()) {
        const keyMap: Record<string, string> = {
          you: 'you_api_key',
          tavily: 'tavily_api_key',
          brave: 'brave_api_key',
        };
        const secretField = keyMap[activeProvider];
        if (secretField) {
          patch.secrets = { [secretField]: searchKeyInput.trim() };
        }
      }
      const res = await patchSettings(patch);
      onSettingsUpdated(res.settings);
      setSearchKeyInput('');
      onSaveStatus('saved');
    } catch (err) {
      onSaveStatus('error', err instanceof Error ? err.message : 'Failed to save search config.');
    }
  };

  const handleTestSearch = async () => {
    setTestingSearch(true);
    setSearchResult(null);
    try {
      const res = await testSearchProvider({
        provider: activeProvider,
        searxng_url: activeProvider === 'searxng' ? searxngUrl.trim() : undefined,
        api_key: searchKeyInput.trim() || undefined,
      });
      setSearchResult(res);
    } catch (err) {
      setSearchResult({
        ok: false,
        provider: activeProvider,
        message: err instanceof Error ? err.message : 'Search probe failed.',
      });
    } finally {
      setTestingSearch(false);
    }
  };

  const handleTerminalModeChange = async (mode: string) => {
    onSaveStatus('saving');
    try {
      const res = await patchSettings({
        connectors: { terminal_isolation_mode: mode },
      });
      onSettingsUpdated(res.settings);
      onSaveStatus('saved');
    } catch (err) {
      onSaveStatus('error', err instanceof Error ? err.message : 'Failed to update terminal mode.');
    }
  };

  const handleApprovePin = async (serverName: string, toolName: string) => {
    setApprovingPin(`${serverName}:${toolName}`);
    try {
      await approveToolPin(serverName, toolName);
      onSaveStatus('saved');
    } catch (err) {
      onSaveStatus('error', err instanceof Error ? err.message : 'Pin approval failed.');
    } finally {
      setApprovingPin(null);
    }
  };

  return (
    <div className="space-y-8" data-testid="settings-content-connectors">
      {/* 1. Web Search Provider */}
      <SettingsSection
        title="Web Search"
        description="Choose how OpenSolen searches the web when Web Search or Deep Research is active."
      >
        <div className="rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-l2)] p-4 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-2">
              <Globe className="w-4 h-4 text-[var(--accent-text)]" />
              <label
                htmlFor="settings-search-provider"
                className="text-[13px] font-medium text-[var(--text-primary)]"
              >
                Search Provider
              </label>
            </div>
            <div className="flex items-center gap-2">
              <select
                id="settings-search-provider"
                value={activeProvider}
                onChange={(e) => void handleSearchProviderChange(e.target.value)}
                className="px-3 py-1.5 rounded-[8px] border border-[var(--border-subtle)] bg-[var(--bg-l1)] text-[13px] text-[var(--text-primary)]"
              >
                <option value="duckduckgo">
                  DuckDuckGo — {settings.connectors?.duckduckgo_label || 'Experimental Keyless Search'}
                </option>
                <option value="searxng">SearXNG (Self-Hosted)</option>
                <option value="tavily">Tavily</option>
                <option value="brave">Brave Search</option>
                <option value="you">You.com</option>
              </select>
              <button
                type="button"
                disabled={testingSearch}
                onClick={() => void handleTestSearch()}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-[8px] text-[12.5px] font-medium border border-[var(--border-subtle)] bg-[var(--bg-l1)] text-[var(--text-primary)] hover:bg-[var(--bg-l3)] disabled:opacity-50"
              >
                {testingSearch ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : null}
                <span>Test Search</span>
              </button>
            </div>
          </div>

          {activeProvider === 'searxng' && (
            <div className="flex items-center gap-2">
              <input
                type="url"
                value={searxngUrl}
                onChange={(e) => setSearxngUrl(e.target.value)}
                placeholder="Enter your SearXNG instance URL"
                aria-label="SearXNG instance URL"
                className="flex-1 px-3 py-1.5 rounded-[8px] border border-[var(--border-subtle)] bg-[var(--bg-l1)] text-[13px] font-mono text-[var(--text-primary)]"
              />
              <button
                type="button"
                onClick={() => void handleSaveSearchConfig()}
                className="px-3 py-1.5 rounded-[8px] text-[12.5px] font-semibold bg-[var(--accent-fill)] text-[var(--accent-fill-text)]"
              >
                Save
              </button>
            </div>
          )}

          {(activeProvider === 'tavily' || activeProvider === 'brave' || activeProvider === 'you') && (
            <div className="flex items-center gap-2">
              <input
                type="password"
                autoComplete="off"
                value={searchKeyInput}
                onChange={(e) => setSearchKeyInput(e.target.value)}
                placeholder={`Enter ${activeProvider} API key`}
                aria-label={`${activeProvider} API key`}
                className="flex-1 px-3 py-1.5 rounded-[8px] border border-[var(--border-subtle)] bg-[var(--bg-l1)] text-[13px] font-mono-ids text-[var(--text-primary)]"
              />
              <button
                type="button"
                disabled={!searchKeyInput.trim()}
                onClick={() => void handleSaveSearchConfig()}
                className="px-3 py-1.5 rounded-[8px] text-[12.5px] font-semibold bg-[var(--accent-fill)] text-[var(--accent-fill-text)] disabled:opacity-50"
              >
                Save Key
              </button>
            </div>
          )}

          {searchResult && (
            <div
              className={`rounded-[8px] border border-[var(--border-subtle)] bg-[var(--bg-l1)] px-3 py-2 text-[12.5px] space-y-1 ${
                searchResult.ok ? 'text-[var(--success)]' : 'text-[var(--danger)]'
              }`}
            >
              <div>{searchResult.message}</div>
              {searchResult.fix_hint && (
                <p data-testid="search-test-fix-hint" className="text-[12px] text-[var(--text-secondary)]">
                  {searchResult.fix_hint}
                </p>
              )}
            </div>
          )}
        </div>
      </SettingsSection>

      {/* 2. MCP Servers */}
      <SettingsSection
        title="MCP Servers & Connectors"
        description="Model Context Protocol servers are disk-locked in mcp_servers.json for security."
      >
        {toolServers.length === 0 ? (
          <div className="rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-l2)] px-4 py-5 text-[12.5px] text-[var(--text-secondary)]">
            No MCP tool servers configured.
          </div>
        ) : (
          toolServers.map((srv) => {
            const connected = Boolean(srv.connected);
            const displayName = srv.label || srv.id;
            return (
              <SettingsSummaryRow
                key={srv.id}
                testId={`mcp-server-row-${srv.id}`}
                icon={<Plug className="w-4 h-4" />}
                title={displayName}
                subtitle={srv.description || srv.transport || 'Local MCP server'}
                badge={
                  <span className="inline-flex items-center gap-1.5 px-2 py-0.5 rounded-full text-[11px] font-medium bg-[var(--bg-l1)] border border-[var(--border-subtle)] text-[var(--text-secondary)]">
                    <span
                      className={`w-1.5 h-1.5 rounded-full ${
                        connected ? 'bg-[var(--success)]' : 'bg-[var(--text-muted)]'
                      }`}
                    />
                    <span>{connected ? 'Connected' : srv.enabled ? 'Offline' : 'Disabled'}</span>
                  </span>
                }
                meta={`${srv.tools?.length || srv.tool_count || 0} tool${(srv.tools?.length || srv.tool_count || 0) === 1 ? '' : 's'}`}
                trailing={
                  <Switch
                    checked={Boolean(srv.enabled)}
                    onCheckedChange={(checked) => onToggleToolServer(srv.id, checked)}
                    aria-label={`Toggle ${displayName} MCP server`}
                  />
                }
                actionLabel="Configure"
                onAction={(el) => {
                  setReturnFocusEl(el);
                  setSelectedServer(srv);
                }}
              />
            );
          })
        )}
      </SettingsSection>

      {/* 3. Collapsed Terminal Sandbox Accordion */}
      <AccordionRoot>
        <AccordionItem value="terminal-sandbox">
          <AccordionHeader>
            <AccordionTrigger className="text-[13.5px] font-semibold text-[var(--text-primary)]">
              <span className="inline-flex items-center gap-2">
                <Terminal className="w-4 h-4 text-[var(--accent-text)]" />
                <span>Terminal Sandbox &amp; Isolation</span>
              </span>
            </AccordionTrigger>
          </AccordionHeader>
          <AccordionPanel className="pt-3 space-y-3">
            <div className="rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-l2)] p-4 space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div>
                  <div className="text-[13px] font-medium text-[var(--text-primary)]">
                    Execution Isolation Mode
                  </div>
                  <p className="text-[12px] text-[var(--text-secondary)]">
                    Active backend:{' '}
                    <span className="font-mono text-[var(--text-primary)]">
                      {terminalStatus?.effective_mode || settings.connectors?.terminal_isolation_mode || 'auto'}
                    </span>
                  </p>
                </div>
                <select
                  aria-label="Terminal isolation mode"
                  value={settings.connectors?.terminal_isolation_mode || 'auto'}
                  onChange={(e) => void handleTerminalModeChange(e.target.value)}
                  className="px-3 py-1.5 rounded-[8px] border border-[var(--border-subtle)] bg-[var(--bg-l1)] text-[13px] text-[var(--text-primary)]"
                >
                  <option value="auto">Auto (Docker → WSL → Local)</option>
                  <option value="docker">Docker Container</option>
                  <option value="wsl">WSL2</option>
                  <option value="local">Local Sandboxed</option>
                </select>
              </div>
            </div>
          </AccordionPanel>
        </AccordionItem>
      </AccordionRoot>

      {/* 480px Slide-Over Drawer for MCP Server Details */}
      <SettingsSlideOverDrawer
        open={Boolean(selectedServer)}
        title={selectedServer ? `MCP Server · ${selectedServer.label || selectedServer.id}` : 'MCP Server'}
        subtitle={selectedServer?.transport ? `Transport: ${selectedServer.transport}` : undefined}
        onClose={() => setSelectedServer(null)}
        returnFocusTo={returnFocusEl}
        testId="mcp-server-drawer"
        footer={
          selectedServer ? (
            <>
              <span className="text-[12px] text-[var(--text-secondary)]">
                {selectedServer.tools?.length || selectedServer.tool_count || 0} registered tools
              </span>
              <button
                type="button"
                onClick={() => onReconnectToolServer(selectedServer.id)}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-[8px] text-[12.5px] font-medium border border-[var(--border-subtle)] bg-[var(--bg-l2)] text-[var(--text-primary)] hover:bg-[var(--bg-l3)]"
              >
                <RefreshCw className="w-3.5 h-3.5" />
                <span>Reconnect</span>
              </button>
            </>
          ) : undefined
        }
      >
        {selectedServer && (
          <div className="space-y-4">
            <div className="rounded-[8px] border border-[var(--border-subtle)] bg-[var(--bg-l2)] p-3 text-[12.5px] space-y-1">
              <div className="flex items-center justify-between">
                <span className="text-[var(--text-secondary)]">Status</span>
                <span className="font-medium text-[var(--text-primary)]">
                  {selectedServer.connected ? 'Connected' : 'Disconnected'}
                </span>
              </div>
              {selectedServer.last_error && (
                <p className="text-[12px] text-[var(--danger)] pt-1">{selectedServer.last_error}</p>
              )}
            </div>

            <div className="space-y-2">
              <h4 className="text-[12.5px] font-semibold text-[var(--text-primary)]">
                Tools &amp; Schema Pins
              </h4>
              {(selectedServer.tools || []).length === 0 ? (
                <p className="text-[12px] text-[var(--text-secondary)]">
                  No tools exposed while server is disconnected.
                </p>
              ) : (
                (selectedServer.tools || []).map((tool) => {
                  const pinKey = `${selectedServer.id}:${tool.name}`;
                  const isQuarantined = Boolean(
                    selectedServer.quarantined_tools?.some((q) => q.tool_name === tool.name)
                  );
                  return (
                    <div
                      key={tool.name}
                      className="rounded-[8px] border border-[var(--border-subtle)] bg-[var(--bg-l2)] p-3 flex items-start justify-between gap-2"
                    >
                      <div className="min-w-0">
                        <div className="text-[12.5px] font-mono font-medium text-[var(--text-primary)] truncate">
                          {tool.name}
                        </div>
                        {tool.description && (
                          <p className="text-[11.5px] text-[var(--text-secondary)] mt-0.5 line-clamp-2">
                            {tool.description}
                          </p>
                        )}
                      </div>
                      {isQuarantined ? (
                        <button
                          type="button"
                          disabled={approvingPin === pinKey}
                          onClick={() => void handleApprovePin(selectedServer.id, tool.name)}
                          className="inline-flex items-center gap-1 px-2 py-1 rounded-[6px] text-[11px] font-semibold bg-[var(--accent-fill)] text-[var(--accent-fill-text)] shrink-0"
                        >
                          <ShieldCheck className="w-3 h-3" />
                          <span>Approve Pin</span>
                        </button>
                      ) : (
                        <CheckCircle2 className="w-4 h-4 text-[var(--success)] shrink-0 mt-0.5" />
                      )}
                    </div>
                  );
                })
              )}
            </div>
          </div>
        )}
      </SettingsSlideOverDrawer>
    </div>
  );
};
