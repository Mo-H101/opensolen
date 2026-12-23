/**
 * Streaming-Resilient Markdown Completion Helper (M3.3 / SPEC_03 §2).
 *
 * During active streaming (`isStreaming === true`), gracefully closes unterminated
 * fenced code blocks, inline code spans, bold/italic markers, and partial Markdown
 * links so mid-stream prose never flickers raw syntax. Completed messages
 * (`isStreaming === false`) are returned completely untouched.
 */

export function completeStreamingMarkdown(raw: string, isStreaming: boolean): string {
  if (!isStreaming || !raw) {
    return raw;
  }

  let out = raw;

  // 1. Check fenced code blocks (``` or ~~~)
  const lines = out.split('\n');
  let openFenceChar: '`' | '~' | null = null;
  let openFenceLen = 0;

  for (const line of lines) {
    const trimmed = line.trimStart();
    if (!openFenceChar) {
      const openMatch = /^(`{3,}|~{3,})/.exec(trimmed);
      if (openMatch) {
        openFenceChar = openMatch[1][0] as '`' | '~';
        openFenceLen = openMatch[1].length;
      }
    } else {
      const closeRe = new RegExp(`^${openFenceChar}{${openFenceLen},}\\s*$`);
      if (closeRe.test(trimmed)) {
        openFenceChar = null;
        openFenceLen = 0;
      }
    }
  }

  // If currently inside an unterminated fenced code block, close the fence and stop
  // (do not mutate code content inside the fence).
  if (openFenceChar) {
    const needsNewline = !out.endsWith('\n');
    return `${out}${needsNewline ? '\n' : ''}${openFenceChar.repeat(openFenceLen)}`;
  }

  // 2. Work only on the trailing segment after the last closed fenced code block
  const lastFenceIdx = out.lastIndexOf('```');
  let prefix = '';
  let tail = out;
  if (lastFenceIdx !== -1) {
    const afterFenceNl = out.indexOf('\n', lastFenceIdx);
    if (afterFenceNl !== -1) {
      prefix = out.slice(0, afterFenceNl + 1);
      tail = out.slice(afterFenceNl + 1);
    }
  }

  // 3. Balance unterminated inline code span (`)
  const singleTicks = tail.match(/(?<!`)`(?!`)/g);
  if (singleTicks && singleTicks.length % 2 === 1) {
    tail += '`';
  }

  // Only inspect inline emphasis/links outside inline code spans in `tail`
  const nonCodeSegments = tail.split(/(`[^`\n]*`)/g);
  const lastIdx = nonCodeSegments.length - 1;
  // Even indices are non-code text
  if (lastIdx >= 0 && lastIdx % 2 === 0) {
    let seg = nonCodeSegments[lastIdx];

    // 4. Unterminated markdown link: `[label](https://...` -> close with `)`
    if (/\[[^\]\n]+\]\([^)\n]*$/.test(seg)) {
      seg += ')';
    }

    // 5. Balance unterminated bold (`**`) across all non-code segments of tail
    const combinedNonCode = nonCodeSegments
      .filter((_, idx) => idx % 2 === 0)
      .join('');

    const boldCount = (combinedNonCode.match(/\*\*/g) || []).length;
    if (boldCount % 2 === 1) {
      seg += '**';
    } else {
      // 6. Balance unterminated single italic (`*`) not part of `**` or list bullet
      const withoutBold = combinedNonCode.replace(/\*\*/g, '');
      const withoutBullets = withoutBold.replace(/(^|\n)[ \t]*\*[ \t]+/g, '$1');
      const italicCount = (withoutBullets.match(/\*/g) || []).length;
      if (italicCount % 2 === 1) {
        seg += '*';
      }
    }

    nonCodeSegments[lastIdx] = seg;
    tail = nonCodeSegments.join('');
  }

  return prefix + tail;
}
