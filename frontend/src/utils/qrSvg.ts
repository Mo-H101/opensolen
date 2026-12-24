/**
 * 100% Offline Pure-TypeScript ISO/IEC 18004 QR Code SVG Generator (MIT-style, zero dependencies).
 * Supports Byte mode (UTF-8), Error Correction Level M, Versions 1–10 (up to 213 bytes).
 * Produces a crisp vector SVG matrix suitable for scanning with iOS/Android cameras.
 */

// GF(256) with primitive polynomial x^8 + x^4 + x^3 + x^2 + 1 (0x11D)
const GF_EXP = new Uint8Array(512);
const GF_LOG = new Uint8Array(256);
(() => {
  let x = 1;
  for (let i = 0; i < 255; i++) {
    GF_EXP[i] = x;
    GF_LOG[x] = i;
    x <<= 1;
    if (x & 0x100) x ^= 0x11d;
  }
  for (let i = 255; i < 512; i++) {
    GF_EXP[i] = GF_EXP[i - 255];
  }
})();

function gfMul(a: number, b: number): number {
  if (a === 0 || b === 0) return 0;
  return GF_EXP[GF_LOG[a] + GF_LOG[b]];
}

function rsGeneratorPoly(degree: number): Uint8Array {
  let poly = new Uint8Array([1]);
  for (let i = 0; i < degree; i++) {
    const next = new Uint8Array(poly.length + 1);
    const factor = GF_EXP[i];
    for (let j = 0; j < poly.length; j++) {
      next[j] ^= poly[j];
      next[j + 1] ^= gfMul(poly[j], factor);
    }
    poly = next;
  }
  return poly;
}

function rsRemainder(data: Uint8Array, ecCount: number): Uint8Array {
  const gen = rsGeneratorPoly(ecCount);
  const rem = new Uint8Array(ecCount);
  for (let i = 0; i < data.length; i++) {
    const factor = data[i] ^ rem[0];
    rem.copyWithin(0, 1);
    rem[ecCount - 1] = 0;
    if (factor !== 0) {
      for (let j = 0; j < ecCount; j++) {
        rem[j] ^= gfMul(gen[j + 1], factor);
      }
    }
  }
  return rem;
}

// Version specs for Error Correction Level M (Versions 1..10):
// [totalCodewords, ecPerBlock, numBlocksGroup1, dataPerBlockGroup1, numBlocksGroup2, dataPerBlockGroup2]
const VERSION_M_SPECS: ReadonlyArray<[number, number, number, number, number, number]> = [
  [0, 0, 0, 0, 0, 0], // placeholder for 1-indexing
  [26, 10, 1, 16, 0, 0], // V1: 14 bytes
  [44, 16, 1, 28, 0, 0], // V2: 26 bytes
  [70, 26, 1, 44, 0, 0], // V3: 42 bytes
  [100, 18, 2, 32, 0, 0], // V4: 62 bytes
  [134, 24, 2, 43, 0, 0], // V5: 84 bytes
  [172, 16, 4, 27, 0, 0], // V6: 106 bytes
  [196, 18, 4, 31, 0, 0], // V7: 122 bytes
  [242, 22, 2, 38, 2, 39], // V8: 152 bytes
  [292, 22, 3, 36, 2, 37], // V9: 180 bytes
  [346, 26, 4, 43, 1, 44], // V10: 213 bytes
];

const ALIGNMENT_CENTERS: ReadonlyArray<ReadonlyArray<number>> = [
  [],
  [],
  [6, 18],
  [6, 22],
  [6, 26],
  [6, 30],
  [6, 34],
  [6, 22, 38],
  [6, 24, 42],
  [6, 26, 46],
  [6, 28, 50],
];

// Precomputed 15-bit format strings for EC Level M (00) + mask 0..7
function computeFormatBits(mask: number): number {
  const data = (0b00 << 3) | (mask & 7); // EC level M = 00
  let rem = data << 10;
  for (let i = 14; i >= 10; i--) {
    if (rem & (1 << i)) rem ^= 0x537 << (i - 10);
  }
  return ((data << 10) | rem) ^ 0x5412;
}

function computeVersionBits(version: number): number {
  let rem = version << 12;
  for (let i = 17; i >= 12; i--) {
    if (rem & (1 << i)) rem ^= 0x1f25 << (i - 12);
  }
  return (version << 12) | rem;
}

function encodeByteData(bytes: Uint8Array): { version: number; codewords: Uint8Array } {
  let version = -1;
  for (let v = 1; v < VERSION_M_SPECS.length; v++) {
    const [, , g1, d1, g2, d2] = VERSION_M_SPECS[v];
    const dataCap = g1 * d1 + g2 * d2;
    const countBits = v <= 9 ? 8 : 16;
    const neededBits = 4 + countBits + bytes.length * 8;
    if (neededBits <= dataCap * 8) {
      version = v;
      break;
    }
  }
  if (version === -1) {
    throw new Error('QR payload exceeds supported version 10 capacity (213 bytes).');
  }

  const [, ecPerBlock, g1, d1, g2, d2] = VERSION_M_SPECS[version];
  const dataCap = g1 * d1 + g2 * d2;
  const countBits = version <= 9 ? 8 : 16;

  // Build bit buffer
  const bits: number[] = [];
  const pushBits = (val: number, len: number) => {
    for (let i = len - 1; i >= 0; i--) {
      bits.push((val >>> i) & 1);
    }
  };

  pushBits(0b0100, 4); // Byte mode
  pushBits(bytes.length, countBits);
  for (let i = 0; i < bytes.length; i++) {
    pushBits(bytes[i], 8);
  }
  const maxBits = dataCap * 8;
  const term = Math.min(4, maxBits - bits.length);
  pushBits(0, term);
  while (bits.length % 8 !== 0) bits.push(0);

  const dataBytes = new Uint8Array(dataCap);
  let byteIdx = 0;
  for (let i = 0; i < bits.length; i += 8) {
    let b = 0;
    for (let j = 0; j < 8; j++) b = (b << 1) | bits[i + j];
    dataBytes[byteIdx++] = b;
  }
  const padCycle = [0xec, 0x11];
  let padIdx = 0;
  while (byteIdx < dataCap) {
    dataBytes[byteIdx++] = padCycle[padIdx++ & 1];
  }

  // Split into blocks & compute RS EC codewords
  const dataBlocks: Uint8Array[] = [];
  const ecBlocks: Uint8Array[] = [];
  let offset = 0;
  for (let i = 0; i < g1; i++) {
    const blk = dataBytes.subarray(offset, offset + d1);
    offset += d1;
    dataBlocks.push(blk);
    ecBlocks.push(rsRemainder(blk, ecPerBlock));
  }
  for (let i = 0; i < g2; i++) {
    const blk = dataBytes.subarray(offset, offset + d2);
    offset += d2;
    dataBlocks.push(blk);
    ecBlocks.push(rsRemainder(blk, ecPerBlock));
  }

  // Interleave data codewords, then EC codewords
  const out: number[] = [];
  const maxDataLen = Math.max(d1, d2);
  for (let i = 0; i < maxDataLen; i++) {
    for (const blk of dataBlocks) {
      if (i < blk.length) out.push(blk[i]);
    }
  }
  for (let i = 0; i < ecPerBlock; i++) {
    for (const ec of ecBlocks) {
      out.push(ec[i]);
    }
  }

  return { version, codewords: Uint8Array.from(out) };
}

function buildMatrix(version: number, codewords: Uint8Array): boolean[][] {
  const size = version * 4 + 17;
  const modules: boolean[][] = Array.from({ length: size }, () => Array<boolean>(size).fill(false));
  const isFunc: boolean[][] = Array.from({ length: size }, () => Array<boolean>(size).fill(false));

  const setFunc = (r: number, c: number, val: boolean) => {
    if (r >= 0 && r < size && c >= 0 && c < size) {
      modules[r][c] = val;
      isFunc[r][c] = true;
    }
  };

  // Finder patterns + separators
  const drawFinder = (cr: number, cc: number) => {
    for (let dr = -4; dr <= 4; dr++) {
      for (let dc = -4; dc <= 4; dc++) {
        const dist = Math.max(Math.abs(dr), Math.abs(dc));
        const dark = dist !== 2 && dist !== 4;
        setFunc(cr + dr, cc + dc, dark);
      }
    }
  };
  drawFinder(3, 3);
  drawFinder(3, size - 4);
  drawFinder(size - 4, 3);

  // Timing patterns
  for (let i = 0; i < size; i++) {
    if (!isFunc[6][i]) setFunc(6, i, i % 2 === 0);
    if (!isFunc[i][6]) setFunc(i, 6, i % 2 === 0);
  }

  // Alignment patterns
  const centers = ALIGNMENT_CENTERS[version];
  for (let i = 0; i < centers.length; i++) {
    for (let j = 0; j < centers.length; j++) {
      const cr = centers[i];
      const cc = centers[j];
      if (isFunc[cr][cc]) continue;
      for (let dr = -2; dr <= 2; dr++) {
        for (let dc = -2; dc <= 2; dc++) {
          const dist = Math.max(Math.abs(dr), Math.abs(dc));
          setFunc(cr + dr, cc + dc, dist !== 1);
        }
      }
    }
  }

  // Reserve format info + dark module
  for (let i = 0; i <= 8; i++) {
    if (!isFunc[8][i]) setFunc(8, i, false);
    if (!isFunc[i][8]) setFunc(i, 8, false);
  }
  for (let i = size - 8; i < size; i++) {
    setFunc(8, i, false);
    setFunc(i, 8, false);
  }
  setFunc(size - 8, 8, true); // Dark module

  // Version info (versions >= 7)
  if (version >= 7) {
    const vBits = computeVersionBits(version);
    for (let i = 0; i < 18; i++) {
      const bit = Boolean((vBits >>> i) & 1);
      const a = size - 11 + (i % 3);
      const b = Math.floor(i / 3);
      setFunc(a, b, bit);
      setFunc(b, a, bit);
    }
  }

  // Place data bits in upward/downward 2-column zig-zag
  let bitIdx = 0;
  const totalBits = codewords.length * 8;
  for (let right = size - 1; right >= 1; right -= 2) {
    if (right === 6) right = 5;
    const upward = ((right + 1) & 2) === 0;
    for (let vert = 0; vert < size; vert++) {
      const r = upward ? size - 1 - vert : vert;
      for (let j = 0; j < 2; j++) {
        const c = right - j;
        if (isFunc[r][c]) continue;
        let dark = false;
        if (bitIdx < totalBits) {
          dark = Boolean((codewords[bitIdx >>> 3] >>> (7 - (bitIdx & 7))) & 1);
          bitIdx++;
        }
        modules[r][c] = dark;
      }
    }
  }

  // Evaluate masks 0..7 and choose lowest penalty
  const applyMask = (mask: number): boolean[][] => {
    const copy = modules.map((row) => row.slice());
    for (let r = 0; r < size; r++) {
      for (let c = 0; c < size; c++) {
        if (isFunc[r][c]) continue;
        let invert = false;
        switch (mask) {
          case 0: invert = (r + c) % 2 === 0; break;
          case 1: invert = r % 2 === 0; break;
          case 2: invert = c % 3 === 0; break;
          case 3: invert = (r + c) % 3 === 0; break;
          case 4: invert = (Math.floor(r / 2) + Math.floor(c / 3)) % 2 === 0; break;
          case 5: invert = ((r * c) % 2) + ((r * c) % 3) === 0; break;
          case 6: invert = (((r * c) % 2) + ((r * c) % 3)) % 2 === 0; break;
          case 7: invert = (((r + c) % 2) + ((r * c) % 3)) % 2 === 0; break;
        }
        if (invert) copy[r][c] = !copy[r][c];
      }
    }
    // Write format info
    const fmt = computeFormatBits(mask);
    for (let i = 0; i <= 5; i++) copy[8][i] = Boolean((fmt >>> i) & 1);
    copy[8][7] = Boolean((fmt >>> 6) & 1);
    copy[8][8] = Boolean((fmt >>> 7) & 1);
    copy[7][8] = Boolean((fmt >>> 8) & 1);
    for (let i = 9; i < 15; i++) copy[14 - i][8] = Boolean((fmt >>> i) & 1);

    for (let i = 0; i < 8; i++) copy[8][size - 1 - i] = Boolean((fmt >>> i) & 1);
    for (let i = 8; i < 15; i++) copy[size - 15 + i][8] = Boolean((fmt >>> i) & 1);
    return copy;
  };

  const penalty = (mat: boolean[][]): number => {
    let score = 0;
    // Rule 1: adjacent runs >= 5
    for (let r = 0; r < size; r++) {
      let runLen = 1;
      for (let c = 1; c < size; c++) {
        if (mat[r][c] === mat[r][c - 1]) {
          runLen++;
          if (runLen === 5) score += 3;
          else if (runLen > 5) score += 1;
        } else {
          runLen = 1;
        }
      }
    }
    for (let c = 0; c < size; c++) {
      let runLen = 1;
      for (let r = 1; r < size; r++) {
        if (mat[r][c] === mat[r - 1][c]) {
          runLen++;
          if (runLen === 5) score += 3;
          else if (runLen > 5) score += 1;
        } else {
          runLen = 1;
        }
      }
    }
    // Rule 2: 2x2 blocks
    for (let r = 0; r < size - 1; r++) {
      for (let c = 0; c < size - 1; c++) {
        const v = mat[r][c];
        if (v === mat[r][c + 1] && v === mat[r + 1][c] && v === mat[r + 1][c + 1]) {
          score += 3;
        }
      }
    }
    return score;
  };

  let bestMat = applyMask(0);
  let bestScore = penalty(bestMat);
  for (let m = 1; m < 8; m++) {
    const candidate = applyMask(m);
    const s = penalty(candidate);
    if (s < bestScore) {
      bestScore = s;
      bestMat = candidate;
    }
  }
  return bestMat;
}

export interface QrSvgData {
  size: number;
  viewBox: string;
  pathD: string;
}

/** Generate an offline SVG `<path d="...">` + `viewBox` for any URL/string up to 213 UTF-8 bytes. */
export function generateQrSvgData(text: string, quietZone = 4): QrSvgData {
  const bytes = new TextEncoder().encode(text);
  const { version, codewords } = encodeByteData(bytes);
  const matrix = buildMatrix(version, codewords);
  const dim = matrix.length;
  const total = dim + quietZone * 2;
  const parts: string[] = [];
  for (let r = 0; r < dim; r++) {
    for (let c = 0; c < dim; c++) {
      if (matrix[r][c]) {
        parts.push(`M${c + quietZone},${r + quietZone}h1v1h-1z`);
      }
    }
  }
  return {
    size: total,
    viewBox: `0 0 ${total} ${total}`,
    pathD: parts.join(''),
  };
}
