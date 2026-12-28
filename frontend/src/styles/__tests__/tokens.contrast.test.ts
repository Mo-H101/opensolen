import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { describe, expect, it } from 'vitest';

const tokensCss = readFileSync(resolve(__dirname, '../tokens.css'), 'utf8');
const fontsCss = readFileSync(resolve(__dirname, '../fonts.css'), 'utf8');

const REQUIRED_TOKENS = [
  '--bg-l0',
  '--bg-l1',
  '--bg-l2',
  '--bg-l3',
  '--bg-code',
  '--bg-code-header',
  '--user-bubble-bg',
  '--user-bubble-border',
  '--text-primary',
  '--text-secondary',
  '--text-muted',
  '--border-subtle',
  '--border-interactive',
  '--accent-fill',
  '--accent-fill-text',
  '--accent-text',
  '--accent-tint',
  '--focus-ring',
  '--success',
  '--warning',
  '--danger',
] as const;

type TokenName = (typeof REQUIRED_TOKENS)[number];
type TokenMap = Record<TokenName, string>;

interface ThemeCombo {
  name: string;
  selectorNeedle: string;
}

const THEME_COMBOS: ThemeCombo[] = [
  {
    name: 'atelier-clay (dark)',
    selectorNeedle: ":root[data-palette='atelier-clay'][data-theme='dark']",
  },
  {
    name: 'atelier-clay (light)',
    selectorNeedle: ":root[data-palette='atelier-clay'][data-theme='light']",
  },
  {
    name: 'doomsday-parchment (dark)',
    selectorNeedle: ":root[data-palette='doomsday-parchment'][data-theme='dark']",
  },
  {
    name: 'doomsday-parchment (light)',
    selectorNeedle: ":root[data-palette='doomsday-parchment'][data-theme='light']",
  },
];

const SOLID_HEX_RE = /^#[0-9A-Fa-f]{6}$/;

function parseBlockTokens(css: string, selectorNeedle: string): Record<string, string> {
  const idx = css.indexOf(selectorNeedle);
  if (idx === -1) {
    throw new Error(`Selector not found in tokens.css: ${selectorNeedle}`);
  }
  const openBrace = css.indexOf('{', idx);
  const closeBrace = css.indexOf('}', openBrace);
  if (openBrace === -1 || closeBrace === -1) {
    throw new Error(`Malformed CSS block for selector: ${selectorNeedle}`);
  }
  const body = css.slice(openBrace + 1, closeBrace);
  const map: Record<string, string> = {};
  const declRe = /(--[a-z0-9-]+)\s*:\s*([^;]+);/gi;
  let match: RegExpExecArray | null;
  while ((match = declRe.exec(body)) !== null) {
    map[match[1].trim()] = match[2].trim();
  }
  return map;
}

/**
 * WCAG 2.2 sRGB relative luminance calculation.
 * Threshold 0.04045 per IEC 61966-2-1 / WCAG 2.2 specification.
 */
function relativeLuminance(hex: string): number {
  const clean = hex.slice(1);
  const r8 = parseInt(clean.slice(0, 2), 16) / 255;
  const g8 = parseInt(clean.slice(2, 4), 16) / 255;
  const b8 = parseInt(clean.slice(4, 6), 16) / 255;

  const linearize = (c: number) =>
    c <= 0.04045 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4);

  const r = linearize(r8);
  const g = linearize(g8);
  const b = linearize(b8);
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

function contrastRatio(fgHex: string, bgHex: string): number {
  const l1 = relativeLuminance(fgHex);
  const l2 = relativeLuminance(bgHex);
  const lighter = Math.max(l1, l2);
  const darker = Math.min(l1, l2);
  return (lighter + 0.05) / (darker + 0.05);
}

describe('OpenSolen v2.0 Design Tokens — WCAG 2.2 AA Contrast & Opacity Gate', () => {
  const parsedCombos = THEME_COMBOS.map((combo) => ({
    ...combo,
    tokens: parseBlockTokens(tokensCss, combo.selectorNeedle) as TokenMap,
  }));

  it('defines all 21 tokens as 100% solid opaque 6-digit hex colors (Persian/Farsi cursive safety)', () => {
    for (const combo of parsedCombos) {
      for (const tokenName of REQUIRED_TOKENS) {
        const value = combo.tokens[tokenName];
        expect(value, `${combo.name} missing ${tokenName}`).toBeDefined();
        expect(
          value,
          `${combo.name} ${tokenName} must be solid 6-digit #RRGGBB (got ${value})`
        ).toMatch(SOLID_HEX_RE);
      }
    }
  });

  for (const combo of parsedCombos) {
    describe(`Palette/Theme: ${combo.name}`, () => {
      const t = combo.tokens;

      it('achieves >= 4.5:1 for primary, secondary, and muted text across all 7 surface backgrounds', () => {
        const textTokens: TokenName[] = [
          '--text-primary',
          '--text-secondary',
          '--text-muted',
        ];
        const surfaceTokens: TokenName[] = [
          '--bg-l0',
          '--bg-l1',
          '--bg-l2',
          '--bg-l3',
          '--user-bubble-bg',
          '--bg-code',
          '--bg-code-header',
        ];

        for (const fg of textTokens) {
          for (const bg of surfaceTokens) {
            const ratio = contrastRatio(t[fg], t[bg]);
            expect(
              ratio,
              `${combo.name}: ${fg} (${t[fg]}) on ${bg} (${t[bg]}) = ${ratio.toFixed(2)}:1 (< 4.5:1)`
            ).toBeGreaterThanOrEqual(4.5);
          }
        }
      });

      it('achieves >= 4.5:1 for --accent-fill-text on --accent-fill', () => {
        const ratio = contrastRatio(t['--accent-fill-text'], t['--accent-fill']);
        expect(
          ratio,
          `${combo.name}: --accent-fill-text (${t['--accent-fill-text']}) on --accent-fill (${t['--accent-fill']}) = ${ratio.toFixed(2)}:1`
        ).toBeGreaterThanOrEqual(4.5);
      });

      it('achieves >= 4.5:1 for semantic & accent text tokens across L0–L3 and --accent-text on --accent-tint', () => {
        const semanticTokens: TokenName[] = [
          '--accent-text',
          '--success',
          '--warning',
          '--danger',
        ];
        const layers: TokenName[] = ['--bg-l0', '--bg-l1', '--bg-l2', '--bg-l3'];

        for (const fg of semanticTokens) {
          for (const bg of layers) {
            const ratio = contrastRatio(t[fg], t[bg]);
            expect(
              ratio,
              `${combo.name}: ${fg} (${t[fg]}) on ${bg} (${t[bg]}) = ${ratio.toFixed(2)}:1 (< 4.5:1)`
            ).toBeGreaterThanOrEqual(4.5);
          }
        }

        const tintRatio = contrastRatio(t['--accent-text'], t['--accent-tint']);
        expect(
          tintRatio,
          `${combo.name}: --accent-text (${t['--accent-text']}) on --accent-tint (${t['--accent-tint']}) = ${tintRatio.toFixed(2)}:1`
        ).toBeGreaterThanOrEqual(4.5);
      });

      it('achieves >= 3.0:1 (WCAG 2.2 SC 1.4.11) for --border-interactive and --focus-ring across L0–L3', () => {
        const uiTokens: TokenName[] = ['--border-interactive', '--focus-ring'];
        const layers: TokenName[] = ['--bg-l0', '--bg-l1', '--bg-l2', '--bg-l3'];

        for (const fg of uiTokens) {
          for (const bg of layers) {
            const ratio = contrastRatio(t[fg], t[bg]);
            expect(
              ratio,
              `${combo.name}: ${fg} (${t[fg]}) on ${bg} (${t[bg]}) = ${ratio.toFixed(2)}:1 (< 3.0:1)`
            ).toBeGreaterThanOrEqual(3.0);
          }
        }
      });
    });
  }

  it('uses emerald/forest-tinted user bubble tokens on the Green theme (not terracotta/orange)', () => {
    const parseRgb = (hex: string) => {
      const clean = hex.slice(1);
      return {
        r: parseInt(clean.slice(0, 2), 16),
        g: parseInt(clean.slice(2, 4), 16),
        b: parseInt(clean.slice(4, 6), 16),
      };
    };

    for (const name of ['doomsday-parchment (dark)', 'doomsday-parchment (light)']) {
      const combo = parsedCombos.find((c) => c.name === name);
      expect(combo, `Missing theme combo ${name}`).toBeDefined();
      const bgRgb = parseRgb(combo!.tokens['--user-bubble-bg']);
      const borderRgb = parseRgb(combo!.tokens['--user-bubble-border']);
      expect(bgRgb.g, `${name} --user-bubble-bg must be green-dominant`).toBeGreaterThan(bgRgb.r);
      expect(borderRgb.g, `${name} --user-bubble-border must be green-dominant`).toBeGreaterThan(borderRgb.r);
    }

    const messageBubbleSrc = readFileSync(
      resolve(__dirname, '../../components/MessageBubble.tsx'),
      'utf8'
    );
    expect(messageBubbleSrc).toContain('bg-[var(--user-bubble-bg)]');
    expect(messageBubbleSrc).toContain('border-[var(--user-bubble-border)]');
    expect(messageBubbleSrc).not.toMatch(/#1E1512|#1F1512|#3B2821|#F2E3DC/i);
  });

  it('bundles offline fonts with zero external CDN URLs and Arabic-only Vazirmatn unicode-range', () => {
    expect(fontsCss).not.toMatch(/https?:\/\//i);
    expect(fontsCss).toContain('vazirmatn-arabic-wght-normal.woff2');
    expect(fontsCss).not.toContain('vazirmatn-latin-wght-normal.woff2');
    expect(fontsCss).toContain('U+0600-06FF');
    expect(fontsCss).toContain('U+200C-200D');
  });
});
