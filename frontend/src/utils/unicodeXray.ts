/**
 * Surrogate-safe Unicode X-Ray scanner for ToolApprovalCard & security inspection (M2.3 / SPEC_04).
 *
 * Uses `for (const ch of str)` + `codePointAt(0)` so astral-plane code points
 * (such as the Unicode Tag block U+E0000–U+E007F) are never split into surrogate pairs.
 *
 * Persian/Farsi RTL safety:
 * - In `mode: "prose"` (default), `U+200C` (ZWNJ) is preserved cleanly.
 * - In `mode: "command"` (CLI arguments / file paths), `U+200C` is flagged and escaped
 *   so hidden ZWNJ characters cannot spoof paths or flags.
 */

export type UnicodeXrayMode = 'prose' | 'command';

export type UnicodeThreatCategory =
  | 'bidi_control'
  | 'unicode_tag'
  | 'zero_width'
  | 'zwnj_in_command'
  | 'control_char';

export interface UnicodeFinding {
  codePoint: number;
  hex: string;
  category: UnicodeThreatCategory;
  index: number;
}

export interface UnicodeSegment {
  text: string;
  flagged: boolean;
  hex?: string;
  category?: UnicodeThreatCategory;
}

export interface UnicodeXrayResult {
  hasSuspicious: boolean;
  escapedText: string;
  findings: UnicodeFinding[];
  segments: UnicodeSegment[];
  uniqueHexCodes: string[];
}

const ZERO_WIDTH_OBFUSCATORS = new Set<number>([
  0x200b, // ZERO WIDTH SPACE
  0x200d, // ZERO WIDTH JOINER
  0xfeff, // ZERO WIDTH NO-BREAK SPACE / BOM
  0x2060, // WORD JOINER
]);

function formatCodePointHex(cp: number): string {
  return `U+${cp.toString(16).toUpperCase().padStart(4, '0')}`;
}

function classifyCodePoint(
  cp: number,
  mode: UnicodeXrayMode
): UnicodeThreatCategory | null {
  // BiDi override / isolate / directional marks
  if (
    (cp >= 0x202a && cp <= 0x202e) ||
    (cp >= 0x2066 && cp <= 0x2069) ||
    cp === 0x200e ||
    cp === 0x200f
  ) {
    return 'bidi_control';
  }

  // Unicode Tag block (astral plane U+E0000–U+E007F)
  if (cp >= 0xe0000 && cp <= 0xe007f) {
    return 'unicode_tag';
  }

  // Zero-width obfuscators
  if (ZERO_WIDTH_OBFUSCATORS.has(cp)) {
    return 'zero_width';
  }

  // Persian ZWNJ: preserve in normal prose, flag in CLI arguments / file paths
  if (cp === 0x200c) {
    return mode === 'command' ? 'zwnj_in_command' : null;
  }

  // Non-printable C0/C1 control chars (excluding \t, \n, \r)
  if ((cp < 0x20 && cp !== 0x09 && cp !== 0x0a && cp !== 0x0d) || (cp >= 0x7f && cp <= 0x9f)) {
    return 'control_char';
  }

  return null;
}

export function scanUnicodeXray(
  input: string,
  options?: { mode?: UnicodeXrayMode }
): UnicodeXrayResult {
  const mode: UnicodeXrayMode = options?.mode ?? 'prose';
  if (!input) {
    return {
      hasSuspicious: false,
      escapedText: '',
      findings: [],
      segments: [],
      uniqueHexCodes: [],
    };
  }

  const findings: UnicodeFinding[] = [];
  const segments: UnicodeSegment[] = [];
  const uniqueSet = new Set<string>();
  let plainBuf = '';
  let escapedBuf = '';
  let cpIndex = 0;

  // Surrogate-safe iteration over full Unicode code points
  for (const ch of input) {
    const cp = ch.codePointAt(0);
    if (cp === undefined) {
      cpIndex += 1;
      continue;
    }

    const category = classifyCodePoint(cp, mode);
    if (category !== null) {
      if (plainBuf) {
        segments.push({ text: plainBuf, flagged: false });
        plainBuf = '';
      }
      const hex = formatCodePointHex(cp);
      const badge = `[${hex}]`;
      findings.push({ codePoint: cp, hex, category, index: cpIndex });
      uniqueSet.add(hex);
      segments.push({ text: badge, flagged: true, hex, category });
      escapedBuf += badge;
    } else {
      plainBuf += ch;
      escapedBuf += ch;
    }
    cpIndex += 1;
  }

  if (plainBuf) {
    segments.push({ text: plainBuf, flagged: false });
  }

  return {
    hasSuspicious: findings.length > 0,
    escapedText: escapedBuf,
    findings,
    segments,
    uniqueHexCodes: Array.from(uniqueSet),
  };
}
