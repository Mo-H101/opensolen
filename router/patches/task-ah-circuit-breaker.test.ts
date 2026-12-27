import { beforeEach, describe, expect, it } from 'vitest';
import { initDb, getDb } from '../../db/index.js';
import {
  applyCooldownForError,
  cooldownDecisionForError,
  MODEL_NOT_FOUND_COOLDOWN_MS,
  PAYMENT_REQUIRED_MIN_BENCH_MS,
} from '../../lib/fallback-loop.js';
import { clearAllCooldowns, isOnCooldown } from '../../services/ratelimit.js';
import type { RouteResult } from '../../services/router.js';

function seedPlatformModels(platform: string, modelIds: string[]) {
  const db = getDb();
  const keyInfo = db.prepare(
    `INSERT INTO api_keys (platform, label, encrypted_key, iv, auth_tag, status) VALUES (?, ?, ?, ?, ?, 'active')`
  ).run(platform, `${platform}-test-key`, 'encrypted-dummy', '000000000000000000000000', '00000000000000000000000000000000');
  const keyId = Number(keyInfo.lastInsertRowid);

  const modelDbIds: number[] = [];
  for (const modelId of modelIds) {
    const existing = db.prepare(
      'SELECT id FROM models WHERE platform = ? AND model_id = ?'
    ).get(platform, modelId) as { id: number } | undefined;
    if (existing) {
      db.prepare('UPDATE models SET enabled = 1 WHERE id = ?').run(existing.id);
      modelDbIds.push(existing.id);
    } else {
      const mInfo = db.prepare(
        `INSERT INTO models (platform, model_id, display_name, intelligence_rank, speed_rank, enabled) VALUES (?, ?, ?, 5, 5, 1)`
      ).run(platform, modelId, modelId);
      modelDbIds.push(Number(mInfo.lastInsertRowid));
    }
  }
  return { keyId, modelDbIds };
}

describe('Task AH — G-09 Router Circuit Breaker (404/410 12h negative cache & 402 key bench)', () => {
  beforeEach(() => {
    process.env.ENCRYPTION_KEY = '0'.repeat(64);
    initDb(':memory:');
    clearAllCooldowns(Number.MAX_SAFE_INTEGER);
  });

  it('benches 404 / 410 retired models for 12 hours on first hit (0 retries, 0 requests on turn 2)', () => {
    const { keyId, modelDbIds } = seedPlatformModels('openrouter', ['openrouter/owl-alpha']);
    const route: RouteResult = {
      platform: 'openrouter',
      modelId: 'openrouter/owl-alpha',
      modelDbId: modelDbIds[0],
      keyId,
      apiKey: 'sk-or-dummy',
      rpdLimit: null,
      tpdLimit: null,
    } as RouteResult;

    const err404 = Object.assign(new Error('404 Not Found: No endpoints found for openrouter/owl-alpha'), { status: 404 });
    const skipKeys = new Set<string>();

    const decision = applyCooldownForError(route, err404, skipKeys);
    expect(decision.durationMs).toBe(MODEL_NOT_FOUND_COOLDOWN_MS);
    expect(isOnCooldown('openrouter', 'openrouter/owl-alpha', keyId)).toBe(true);

    // 410 Gone also triggers immediate 12h bench
    const err410 = Object.assign(new Error('410 Gone: model retired'), { status: 410 });
    const decision410 = cooldownDecisionForError(route, err410);
    expect(decision410.durationMs).toBe(MODEL_NOT_FOUND_COOLDOWN_MS);
  });

  it('benches 402 without Retry-After across all models on the provider key immediately (>= 30m)', () => {
    const { keyId, modelDbIds } = seedPlatformModels('cerebras', [
      'gpt-oss-120b',
      'llama3.3-70b',
    ]);
    const route: RouteResult = {
      platform: 'cerebras',
      modelId: 'gpt-oss-120b',
      modelDbId: modelDbIds[0],
      keyId,
      apiKey: 'csk-dummy',
      rpdLimit: null,
      tpdLimit: null,
    } as RouteResult;

    const err402 = Object.assign(new Error('402 Payment Required: insufficient credits'), { status: 402 });
    const skipKeys = new Set<string>();

    const decision = applyCooldownForError(route, err402, skipKeys);
    expect(decision.durationMs).toBeGreaterThanOrEqual(PAYMENT_REQUIRED_MIN_BENCH_MS);
    expect(isOnCooldown('cerebras', 'gpt-oss-120b', keyId)).toBe(true);
    // Sibling model on the same unfunded Cerebras key MUST also be benched immediately!
    expect(isOnCooldown('cerebras', 'llama3.3-70b', keyId)).toBe(true);
    expect(skipKeys.has(`cerebras:llama3.3-70b:${keyId}`)).toBe(true);
  });
});
