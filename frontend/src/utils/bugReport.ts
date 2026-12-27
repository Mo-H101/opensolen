/**
 * Redacted environment summary & GitHub bug report URL builder (Task AI / G-11).
 *
 * Security invariants:
 * - Strips known secret patterns (`sk-*`, `gsk_*`, `nvapi-*`, `AIza*`, `Bearer *`,
 *   `ghp_*`, `github_pat_*`, `hf_*`) before anything reaches clipboard or a URL.
 * - Replaces Windows user profile prefixes (`C:\Users\<name>` / `C:/Users/<name>`)
 *   with `%USERPROFILE%`.
 * - Enforces a strict `<= 4,096` character URL limit; if exceeded, returns the bare
 *   issue URL plus `clipboardBody` so the UI copies the environment block and prompts
 *   the user to paste it.
 */

export const OPENSOLEN_REPO_URL = 'https://github.com/Mo-H101/opensolen';
export const OPENSOLEN_ISSUES_NEW_URL = `${OPENSOLEN_REPO_URL}/issues/new`;
export const OPENSOLEN_DISCUSSIONS_URL = `${OPENSOLEN_REPO_URL}/discussions`;
export const OPENSOLEN_RELEASES_URL = `${OPENSOLEN_REPO_URL}/releases`;
export const MAX_BUG_REPORT_URL_LENGTH = 4096;

const SECRET_PATTERNS: RegExp[] = [
  /\bsk-[A-Za-z0-9_-]{6,}\b/g,
  /\bgsk_[A-Za-z0-9_-]{6,}\b/g,
  /\bnvapi-[A-Za-z0-9_-]{6,}\b/g,
  /\bAIza[0-9A-Za-z_-]{6,}\b/g,
  /\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{16,}\b/g,
  /\bgithub_pat_[A-Za-z0-9_]{16,}\b/g,
  /\bhf_[A-Za-z0-9]{12,}\b/g,
  /\bBearer\s+[A-Za-z0-9._~+/=-]{3,}\b/gi,
];

const WIN_USER_BACKSLASH = /[A-Za-z]:\\Users\\[^\\\s"'<>|]+/gi;
const WIN_USER_SLASH = /[A-Za-z]:\/Users\/[^/\s"'<>|]+/gi;

export function redactSensitiveText(input: string): string {
  if (!input || typeof input !== 'string') return '';
  let out = input;
  for (const rx of SECRET_PATTERNS) {
    out = out.replace(rx, '<redacted>');
  }
  out = out.replace(WIN_USER_BACKSLASH, '%USERPROFILE%');
  out = out.replace(WIN_USER_SLASH, '%USERPROFILE%');
  return out;
}

export interface SafeEnvironmentInput {
  version: string;
  buildFlavor?: string;
  osPlatform?: string;
  webviewVersion?: string;
  activeProviders?: string[];
  installedPacks?: string[];
  extraNotes?: string;
}

export function buildSafeEnvironmentSummary(input: SafeEnvironmentInput): string {
  const version = redactSensitiveText((input.version || 'unknown').replace(/^v/i, ''));
  const flavor = redactSensitiveText(input.buildFlavor || 'Windows x64');
  const osInfo = redactSensitiveText(
    input.osPlatform ||
      (typeof navigator !== 'undefined' ? navigator.userAgent : 'Windows')
  );
  const webview = redactSensitiveText(input.webviewVersion || 'WebView2 / Browser');
  const providers = (input.activeProviders || [])
    .map((p) => redactSensitiveText(p.trim()))
    .filter(Boolean);
  const packs = (input.installedPacks || [])
    .map((p) => redactSensitiveText(p.trim()))
    .filter(Boolean);

  const lines: string[] = [
    '### Environment Summary (Redacted)',
    '',
    '| Field | Value |',
    '| --- | --- |',
    `| OpenSolen | v${version} (${flavor}) |`,
    `| OS / Runtime | ${osInfo} |`,
    `| WebView / Browser | ${webview} |`,
    `| Active Providers | ${providers.length > 0 ? providers.join(', ') : 'None configured'} |`,
    `| Installed Packs | ${packs.length > 0 ? packs.join(', ') : 'None'} |`,
    '| Telemetry | Disabled (Zero Telemetry) |',
  ];

  if (input.extraNotes && input.extraNotes.trim()) {
    lines.push('', '### Notes', '', redactSensitiveText(input.extraNotes.trim()));
  }

  return redactSensitiveText(lines.join('\n'));
}

export interface BugReportUrlResult {
  url: string;
  truncated: boolean;
  clipboardBody: string;
}

export function buildGitHubBugReportUrl(
  input: SafeEnvironmentInput & { title?: string }
): BugReportUrlResult {
  const safeTitle = redactSensitiveText(input.title || '[Bug]: ');
  const envSummary = buildSafeEnvironmentSummary(input);
  const fullBody = redactSensitiveText(
    [
      '### Describe the bug',
      'A clear and concise description of what happened.',
      '',
      '### Steps to reproduce',
      '1. ',
      '2. ',
      '',
      envSummary,
    ].join('\n')
  );

  const params = new URLSearchParams({
    labels: 'bug',
    title: safeTitle,
    body: fullBody,
  });
  const candidateUrl = `${OPENSOLEN_ISSUES_NEW_URL}?${params.toString()}`;

  if (candidateUrl.length <= MAX_BUG_REPORT_URL_LENGTH) {
    return {
      url: candidateUrl,
      truncated: false,
      clipboardBody: fullBody,
    };
  }

  const fallbackParams = new URLSearchParams({
    labels: 'bug',
    title: safeTitle.slice(0, 120),
  });
  return {
    url: `${OPENSOLEN_ISSUES_NEW_URL}?${fallbackParams.toString()}`,
    truncated: true,
    clipboardBody: fullBody,
  };
}
