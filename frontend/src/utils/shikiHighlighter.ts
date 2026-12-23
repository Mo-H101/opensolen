/**
 * AA-Patched Lazy Shiki Highlighter (M3.3 / SPEC_03 §2).
 *
 * Uses `shiki/core` + `shiki/engine/javascript` (pure JS regex engine — ZERO WASM)
 * so Tauri CSP `script-src 'self'` never requires `'wasm-unsafe-eval'`.
 *
 * Themes and curated grammars are lazily loaded via dynamic `import()` so Vite
 * splits them into small on-demand chunks well under the 500 kB budget.
 */

import type { HighlighterCore, LanguageRegistration, ThemeRegistrationRaw } from 'shiki/core';

export const SHIKI_DARK_THEME = 'vesper';
export const SHIKI_LIGHT_THEME = 'vitesse-light';

/**
 * Mandatory WCAG 2.2 AA contrast patches for `vitesse-light` on `--bg-code` (#F4F2EE):
 * Ensures comments, strings, regexes, and keywords all clear >= 4.5:1.
 */
export const SHIKI_LIGHT_COLOR_REPLACEMENTS: Readonly<Record<string, string>> = {
  '#a0ada0': '#5f6a5f',
  '#b56959': '#9a4a3a',
  '#ab5959': '#994545',
  '#a65e2b': '#8f4f20',
};

/**
 * Dark-mode Persian/RTL cursive safety patch for `vesper`:
 * Strips 8-digit alpha hex `#8b8b8b94` to solid opaque `#92908b` (`--text-muted`).
 */
export const SHIKI_DARK_COLOR_REPLACEMENTS: Readonly<Record<string, string>> = {
  '#8b8b8b94': '#92908b',
};

const LANG_ALIASES: Record<string, string> = {
  py: 'python',
  python3: 'python',
  ts: 'typescript',
  js: 'javascript',
  mjs: 'javascript',
  cjs: 'javascript',
  sh: 'bash',
  shell: 'bash',
  zsh: 'bash',
  ps1: 'powershell',
  pwsh: 'powershell',
  rs: 'rust',
  htm: 'html',
  md: 'markdown',
  yml: 'yaml',
  patch: 'diff',
};

type LangLoader = () => Promise<{ default: LanguageRegistration | LanguageRegistration[] }>;

const CURATED_LANG_LOADERS: Record<string, LangLoader> = {
  python: () => import('@shikijs/langs/python'),
  typescript: () => import('@shikijs/langs/typescript'),
  javascript: () => import('@shikijs/langs/javascript'),
  tsx: () => import('@shikijs/langs/tsx'),
  jsx: () => import('@shikijs/langs/jsx'),
  json: () => import('@shikijs/langs/json'),
  bash: () => import('@shikijs/langs/bash'),
  powershell: () => import('@shikijs/langs/powershell'),
  sql: () => import('@shikijs/langs/sql'),
  rust: () => import('@shikijs/langs/rust'),
  html: () => import('@shikijs/langs/html'),
  css: () => import('@shikijs/langs/css'),
  markdown: () => import('@shikijs/langs/markdown'),
  yaml: () => import('@shikijs/langs/yaml'),
  diff: () => import('@shikijs/langs/diff'),
};

const LANG_FILE_EXTENSIONS: Record<string, string> = {
  python: 'py',
  typescript: 'ts',
  javascript: 'js',
  tsx: 'tsx',
  jsx: 'jsx',
  json: 'json',
  bash: 'sh',
  powershell: 'ps1',
  sql: 'sql',
  rust: 'rs',
  html: 'html',
  css: 'css',
  markdown: 'md',
  yaml: 'yaml',
  diff: 'diff',
  svg: 'svg',
  mermaid: 'mmd',
};

export function normalizeShikiLanguage(rawLang: string): string | null {
  const cleaned = (rawLang || '').trim().toLowerCase();
  if (!cleaned) return null;
  const canonical = LANG_ALIASES[cleaned] || cleaned;
  return canonical in CURATED_LANG_LOADERS ? canonical : null;
}

export function getExtensionForLanguage(rawLang: string): string {
  const cleaned = (rawLang || '').trim().toLowerCase();
  const canonical = LANG_ALIASES[cleaned] || cleaned;
  return LANG_FILE_EXTENSIONS[canonical] || 'txt';
}

let highlighterPromise: Promise<HighlighterCore> | null = null;
const loadedThemes = new Set<string>();
const loadedLangs = new Set<string>();

async function getHighlighter(): Promise<HighlighterCore> {
  if (!highlighterPromise) {
    highlighterPromise = (async () => {
      const [{ createHighlighterCore }, { createJavaScriptRegexEngine }] = await Promise.all([
        import('shiki/core'),
        import('shiki/engine/javascript'),
      ]);
      return createHighlighterCore({
        themes: [],
        langs: [],
        engine: createJavaScriptRegexEngine(),
      });
    })();
  }
  return highlighterPromise;
}

async function ensureThemeLoaded(highlighter: HighlighterCore, isDark: boolean): Promise<string> {
  const themeName = isDark ? SHIKI_DARK_THEME : SHIKI_LIGHT_THEME;
  if (!loadedThemes.has(themeName)) {
    const mod = isDark
      ? await import('@shikijs/themes/vesper')
      : await import('@shikijs/themes/vitesse-light');
    await highlighter.loadTheme(mod.default as ThemeRegistrationRaw);
    loadedThemes.add(themeName);
  }
  return themeName;
}

async function ensureLangLoaded(highlighter: HighlighterCore, lang: string): Promise<void> {
  if (loadedLangs.has(lang)) return;
  const loader = CURATED_LANG_LOADERS[lang];
  if (!loader) return;
  const mod = await loader();
  await highlighter.loadLanguage(mod.default);
  loadedLangs.add(lang);
}

/**
 * Highlight `code` for `rawLang` using the AA-patched pure-JS Shiki highlighter.
 * Returns `null` for unsupported/unknown languages so the caller can cleanly
 * render plain monospace without throwing.
 */
export async function highlightCodeWithShiki(
  code: string,
  rawLang: string,
  isDark: boolean
): Promise<string | null> {
  const canonicalLang = normalizeShikiLanguage(rawLang);
  if (!canonicalLang) {
    return null;
  }

  try {
    const highlighter = await getHighlighter();
    const [themeName] = await Promise.all([
      ensureThemeLoaded(highlighter, isDark),
      ensureLangLoaded(highlighter, canonicalLang),
    ]);

    return highlighter.codeToHtml(code, {
      lang: canonicalLang,
      theme: themeName,
      colorReplacements: isDark
        ? { ...SHIKI_DARK_COLOR_REPLACEMENTS }
        : { ...SHIKI_LIGHT_COLOR_REPLACEMENTS },
    });
  } catch {
    return null;
  }
}
