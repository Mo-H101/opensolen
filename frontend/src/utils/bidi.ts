import React from 'react';

export type TextDirection = 'ltr' | 'rtl';
export type BlockDirOverride = 'ltr' | 'rtl' | 'auto';

// Strong RTL scripts: Hebrew, Arabic, Persian, Syriac, Thaana, Presentation Forms
const STRONG_RTL_CHAR_RE =
  /[\u0590-\u05FF\u0600-\u06FF\u0700-\u074F\u0750-\u077F\u0780-\u07BF\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF]/;

// Strong LTR scripts: Basic Latin, Latin Extended, Greek, Cyrillic
const STRONG_LTR_CHAR_RE = /[A-Za-z\u00C0-\u024F\u0370-\u03FF\u0400-\u04FF]/;

const INLINE_CODE_SPAN_RE = /`[^`\n]+`/g;
const URL_RE = /(?:https?:\/\/|mailto:|www\.)\S+/gi;

const LEADING_STRIP_PATTERNS: RegExp[] = [
  /^\s+/,
  /^`[^`\n]+`/,
  /^(?:https?:\/\/|mailto:|www\.)\S+/i,
  // Markdown syntax, bullets, numbering, and neutral punctuation
  /^[#>*_~[\]()!|:;,.?"'«»\-+=0-9/\\]+/,
  // ASCII code-like identifiers (FastAPI, snake_case, foo.bar, @handle, ALL_CAPS)
  /^(?:@[A-Za-z0-9_-]+|[A-Za-z0-9_]+(?:[./\\-][A-Za-z0-9_]+)+|[A-Za-z]*[a-z][A-Z][A-Za-z0-9_]*|[A-Za-z0-9]*_[A-Za-z0-9_]+|[A-Z]{2,}[A-Za-z0-9_-]*)(?=\s|$|[.,:;!?])/,
];

/**
 * Strips leading inline code spans, URLs, Markdown punctuation, and ASCII
 * technical identifiers so first-strong BiDi detection is not fooled by
 * technical prefixes such as `` `FastAPI` خیلی سریع است ``.
 */
function stripLeadingTechnicalPrefixes(raw: string): string {
  let remaining = raw;
  let changed = true;
  while (changed && remaining.length > 0) {
    changed = false;
    for (const pattern of LEADING_STRIP_PATTERNS) {
      const next = remaining.replace(pattern, '');
      if (next !== remaining) {
        remaining = next;
        changed = true;
      }
    }
  }
  return remaining;
}

/**
 * Smart per-block BiDi direction resolver (SPEC_03 §5).
 *
 * Returns `'rtl'` when Persian/Arabic script leads the remaining prose after
 * stripping leading inline code/URLs/Markdown punctuation/ASCII identifiers,
 * OR when RTL script comprises >= 30% of strong directional characters.
 */
export function resolveBlockDir(
  text: string,
  override?: BlockDirOverride
): TextDirection {
  if (override === 'ltr' || override === 'rtl') {
    return override;
  }
  if (!text) return 'ltr';

  const strippedLead = stripLeadingTechnicalPrefixes(text);
  for (const ch of strippedLead) {
    if (STRONG_RTL_CHAR_RE.test(ch)) {
      return 'rtl';
    }
    if (STRONG_LTR_CHAR_RE.test(ch)) {
      break;
    }
  }

  // Strip inline code spans and URLs before computing overall prose script ratio
  const proseOnly = text
    .replace(INLINE_CODE_SPAN_RE, ' ')
    .replace(URL_RE, ' ');

  let rtlCount = 0;
  let ltrCount = 0;
  for (const ch of proseOnly) {
    if (STRONG_RTL_CHAR_RE.test(ch)) {
      rtlCount += 1;
    } else if (STRONG_LTR_CHAR_RE.test(ch)) {
      ltrCount += 1;
    }
  }

  const totalStrong = rtlCount + ltrCount;
  if (totalStrong > 0 && rtlCount / totalStrong >= 0.3) {
    return 'rtl';
  }

  return 'ltr';
}

/**
 * Extracts prose text from React children while ignoring isolated LTR code/math
 * elements (`<code>`, `<pre>`, `.katex`) so per-block BiDi resolution focuses
 * on the surrounding natural-language prose.
 */
export function extractProseTextFromNode(node: React.ReactNode): string {
  if (node == null || typeof node === 'boolean') return '';
  if (typeof node === 'string' || typeof node === 'number') return String(node);
  if (Array.isArray(node)) {
    return node.map(extractProseTextFromNode).join(' ');
  }
  if (React.isValidElement(node)) {
    const props = node.props as {
      children?: React.ReactNode;
      className?: string;
      dir?: string;
    };
    if (node.type === 'code' || node.type === 'pre') {
      return '';
    }
    if (
      typeof props.className === 'string' &&
      (props.className.includes('katex') || props.className.includes('shiki'))
    ) {
      return '';
    }
    return extractProseTextFromNode(props.children);
  }
  return '';
}
