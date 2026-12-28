import test from 'node:test';
import assert from 'node:assert/strict';
import http from 'node:http';
import path from 'node:path';
import {
  TEST_ADMIN_EMAIL,
  TEST_ADMIN_PASSWORD,
  cleanupDir,
  getUnifiedApiKeyFromDb,
  makeTempDir,
  spawnRouter,
} from './_helpers.mjs';

function startMockProvider() {
  return new Promise((resolve) => {
    const server = http.createServer((req, res) => {
      let body = '';
      req.on('data', (c) => { body += c.toString('utf8'); });
      req.on('end', () => {
        if (req.url === '/v1/models') {
          res.writeHead(200, { 'Content-Type': 'application/json' });
          res.end(JSON.stringify({
            object: 'list',
            data: [
              { id: 'mock-model-a', object: 'model' },
              { id: 'mock-model-b', object: 'model' },
            ],
          }));
          return;
        }
        if (req.url === '/v1/chat/completions') {
          const parsed = JSON.parse(body || '{}');
          if (parsed.model === 'mock-model-a') {
            res.writeHead(402, { 'Content-Type': 'application/json' });
            res.end(JSON.stringify({
              error: { message: 'Insufficient credits for mock-model-a', type: 'billing_error', code: 'insufficient_quota' },
            }));
            return;
          }
          if (parsed.model === 'mock-model-b') {
            if (parsed.stream) {
              res.writeHead(200, {
                'Content-Type': 'text/event-stream',
                'Cache-Control': 'no-cache',
                Connection: 'keep-alive',
              });
              const chunks = [
                {
                  id: 'chatcmpl-mock-1',
                  object: 'chat.completion.chunk',
                  choices: [{
                    index: 0,
                    delta: {
                      role: 'assistant',
                      tool_calls: [{ id: 'call_1', type: 'function', function: { name: 'get_weather', arguments: '{"city":' } }],
                    },
                    finish_reason: null,
                  }],
                },
                {
                  id: 'chatcmpl-mock-1',
                  object: 'chat.completion.chunk',
                  choices: [{
                    index: 0,
                    delta: {
                      tool_calls: [{ function: { arguments: '"NYC"}' } }],
                    },
                    finish_reason: null,
                  }],
                },
                {
                  id: 'chatcmpl-mock-1',
                  object: 'chat.completion.chunk',
                  choices: [{
                    index: 0,
                    delta: {
                      tool_calls: [{ id: 'call_2', type: 'function', function: { name: 'get_time', arguments: '{"tz":"EST"}' } }],
                    },
                    finish_reason: null,
                  }],
                },
                {
                  id: 'chatcmpl-mock-1',
                  object: 'chat.completion.chunk',
                  choices: [{ index: 0, delta: {}, finish_reason: 'tool_calls' }],
                },
                {
                  id: 'chatcmpl-mock-1',
                  object: 'chat.completion.chunk',
                  choices: [],
                  usage: { prompt_tokens: 21, completion_tokens: 14, total_tokens: 35 },
                },
              ];
              for (const chunk of chunks) {
                res.write(`data: ${JSON.stringify(chunk)}\n\n`);
              }
              res.write('data: [DONE]\n\n');
              res.end();
              return;
            }
            res.writeHead(200, { 'Content-Type': 'application/json' });
            res.end(JSON.stringify({
              id: 'chatcmpl-mock-2',
              object: 'chat.completion',
              choices: [{ index: 0, message: { role: 'assistant', content: 'sibling-b-ready' }, finish_reason: 'stop' }],
              usage: { prompt_tokens: 5, completion_tokens: 3, total_tokens: 8 },
            }));
            return;
          }
        }
        res.writeHead(404, { 'Content-Type': 'application/json' });
        res.end(JSON.stringify({ error: 'not found' }));
      });
    });
    server.listen(0, '127.0.0.1', () => {
      const addr = server.address();
      resolve({
        server,
        baseUrl: `http://127.0.0.1:${addr.port}/v1`,
        close: () => new Promise((r) => server.close(r)),
      });
    });
  });
}

test('contract-05: streaming tool_calls without index, terminal choices:[] usage chunk, and 402 sibling isolation', async () => {
  const tmpDir = makeTempDir('opensolen-c05-');
  const dbPath = path.join(tmpDir, 'freeapi.db');
  const mock = await startMockProvider();

  try {
    const router = spawnRouter({
      dbPath,
      envOverrides: {
        FREEAPI_CONFIG_JSON: JSON.stringify({
          admin: { email: TEST_ADMIN_EMAIL, password: TEST_ADMIN_PASSWORD },
          customProviders: [
            {
              baseUrl: mock.baseUrl,
              apiKey: 'sk-mock-provider-key-c05',
              label: 'mock-local',
              models: [
                { model: 'mock-model-a', supportsTools: true },
                { model: 'mock-model-b', supportsTools: true },
              ],
            },
          ],
        }),
      },
    });
    try {
      const { host, port } = await router.readyPromise;
      const baseUrl = `http://${host}:${port}`;
      const apiKey = getUnifiedApiKeyFromDb(dbPath);
      assert.ok(apiKey, 'unified_api_key must exist in router DB');

      const streamRes = await fetch(`${baseUrl}/v1/chat/completions`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          Authorization: `Bearer ${apiKey}`,
        },
        body: JSON.stringify({
          model: 'mock-model-b',
          stream: true,
          messages: [{ role: 'user', content: 'check weather and time' }],
        }),
      });
      assert.equal(streamRes.status, 200, `Expected 200 stream, got ${streamRes.status}`);
      const sseText = await streamRes.text();
      const events = sseText
        .split('\n')
        .map((l) => l.trim())
        .filter((l) => l.startsWith('data:') && l !== 'data: [DONE]')
        .map((l) => JSON.parse(l.slice(5).trim()));

      const assembled = new Map();
      let terminalUsageChunk = null;
      for (const evt of events) {
        if (evt.usage && Array.isArray(evt.choices) && evt.choices.length === 0) {
          terminalUsageChunk = evt;
        }
        const deltaCalls = evt.choices?.[0]?.delta?.tool_calls;
        if (Array.isArray(deltaCalls)) {
          for (const tc of deltaCalls) {
            const idx = tc.index ?? (tc.id ? assembled.size : Math.max(0, assembled.size - 1));
            const cur = assembled.get(idx) || { id: '', name: '', arguments: '' };
            if (tc.id) cur.id = tc.id;
            if (tc.function?.name) cur.name += tc.function.name;
            if (tc.function?.arguments) cur.arguments += tc.function.arguments;
            assembled.set(idx, cur);
          }
        }
      }

      assert.equal(assembled.size, 2, `Expected 2 assembled parallel tool calls, got ${assembled.size}`);
      const calls = [...assembled.values()];
      assert.equal(calls[0].id, 'call_1');
      assert.equal(calls[0].name, 'get_weather');
      assert.deepEqual(JSON.parse(calls[0].arguments), { city: 'NYC' });
      assert.equal(calls[1].id, 'call_2');
      assert.equal(calls[1].name, 'get_time');
      assert.deepEqual(JSON.parse(calls[1].arguments), { tz: 'EST' });
      assert.ok(terminalUsageChunk, 'Expected terminal choices:[] usage chunk in SSE stream');
      assert.equal(terminalUsageChunk.usage.total_tokens, 35);

      const resA = await fetch(`${baseUrl}/v1/chat/completions`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          Authorization: `Bearer ${apiKey}`,
        },
        body: JSON.stringify({
          model: 'mock-model-a',
          stream: false,
          messages: [{ role: 'user', content: 'trigger 402' }],
        }),
      });
      assert.ok(resA.status >= 400, `Expected failure on 402 model-a, got ${resA.status}`);

      const resB = await fetch(`${baseUrl}/v1/chat/completions`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          Authorization: `Bearer ${apiKey}`,
        },
        body: JSON.stringify({
          model: 'mock-model-b',
          stream: false,
          messages: [{ role: 'user', content: 'verify sibling ready' }],
        }),
      });
      assert.equal(resB.status, 200, `Sibling model-b must remain ready after 402 on model-a, got ${resB.status}`);
      const jsonB = await resB.json();
      assert.equal(jsonB.choices[0].message.content, 'sibling-b-ready');
    } finally {
      await router.stop();
    }
  } finally {
    await mock.close();
    cleanupDir(tmpDir);
  }
});
