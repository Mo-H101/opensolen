import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, renderHook, waitFor } from '@testing-library/react';
import { useVoiceInput } from '../useVoiceInput';
import { splitSpeechChunks, stripMarkdownForSpeech, useLocalTTS } from '../useLocalTTS';

describe('useVoiceInput', () => {
  const origSpeechRecognition = (window as unknown as Record<string, unknown>).SpeechRecognition;
  const origWebkitSpeechRecognition = (window as unknown as Record<string, unknown>)
    .webkitSpeechRecognition;

  afterEach(() => {
    (window as unknown as Record<string, unknown>).SpeechRecognition = origSpeechRecognition;
    (window as unknown as Record<string, unknown>).webkitSpeechRecognition =
      origWebkitSpeechRecognition;
  });

  it('reports unsupported cleanly when SpeechRecognition is unavailable', () => {
    delete (window as unknown as Record<string, unknown>).SpeechRecognition;
    delete (window as unknown as Record<string, unknown>).webkitSpeechRecognition;

    const onTranscript = vi.fn();
    const { result } = renderHook(() => useVoiceInput({ onTranscript }));
    expect(result.current.isSupported).toBe(false);
    expect(result.current.isListening).toBe(false);
  });

  it('starts, appends recognized speech, stops, and cleans up on unmount', () => {
    const startMock = vi.fn();
    const stopMock = vi.fn();
    const abortMock = vi.fn();
    let lastInstance: Record<string, unknown> | null = null;

    class MockSpeechRecognition {
      continuous = false;
      interimResults = false;
      lang = '';
      onstart: (() => void) | null = null;
      onend: (() => void) | null = null;
      onerror: ((e: { error: string }) => void) | null = null;
      onresult: ((e: unknown) => void) | null = null;
      start = () => {
        startMock();
        this.onstart?.();
      };
      stop = () => {
        stopMock();
        this.onend?.();
      };
      abort = () => {
        abortMock();
      };
      constructor() {
        lastInstance = this as unknown as Record<string, unknown>;
      }
    }

    (window as unknown as Record<string, unknown>).SpeechRecognition = MockSpeechRecognition;

    const onTranscript = vi.fn();
    const { result, unmount } = renderHook(() => useVoiceInput({ onTranscript }));
    expect(result.current.isSupported).toBe(true);

    act(() => {
      result.current.startListening();
    });
    expect(startMock).toHaveBeenCalledTimes(1);
    expect(result.current.isListening).toBe(true);

    act(() => {
      (lastInstance?.onresult as (e: unknown) => void)({
        resultIndex: 0,
        results: {
          length: 1,
          0: { isFinal: true, length: 1, 0: { transcript: 'hello opensolen' } },
        },
      });
    });
    expect(onTranscript).toHaveBeenCalledWith('hello opensolen');

    unmount();
    expect(abortMock).toHaveBeenCalledTimes(1);
  });
});

describe('useLocalTTS & stripMarkdownForSpeech', () => {
  const speakMock = vi.fn();
  const cancelMock = vi.fn();
  const playMock = vi.fn();
  const pauseMock = vi.fn();
  const createObjectURLMock = vi.fn();
  const revokeObjectURLMock = vi.fn();
  const origFetch = globalThis.fetch;
  const origAudio = globalThis.Audio;
  const origCreateObjectURL = URL.createObjectURL;
  const origRevokeObjectURL = URL.revokeObjectURL;

  beforeEach(() => {
    speakMock.mockReset();
    cancelMock.mockReset();
    playMock.mockReset().mockResolvedValue(undefined);
    pauseMock.mockReset();
    createObjectURLMock.mockReset().mockReturnValue('blob:mock-neural-audio');
    revokeObjectURLMock.mockReset();
    window.localStorage.clear();

    Object.defineProperty(window, 'speechSynthesis', {
      configurable: true,
      value: {
        speak: speakMock,
        cancel: cancelMock,
      },
    });

    class MockUtterance {
      text: string;
      rate = 1;
      onend: (() => void) | null = null;
      onerror: (() => void) | null = null;
      constructor(text: string) {
        this.text = text;
      }
    }
    (globalThis as unknown as Record<string, unknown>).SpeechSynthesisUtterance = MockUtterance;

    class MockAudio {
      src: string;
      onended: (() => void) | null = null;
      onerror: (() => void) | null = null;
      play = playMock;
      pause = pauseMock;
      constructor(src: string) {
        this.src = src;
      }
    }
    (globalThis as unknown as Record<string, unknown>).Audio = MockAudio;

    URL.createObjectURL = createObjectURLMock;
    URL.revokeObjectURL = revokeObjectURLMock;
  });

  afterEach(() => {
    globalThis.fetch = origFetch;
    (globalThis as unknown as Record<string, unknown>).Audio = origAudio;
    URL.createObjectURL = origCreateObjectURL;
    URL.revokeObjectURL = origRevokeObjectURL;
  });

  it('strips fenced code blocks, raw URLs, LaTeX, and markdown syntax before speaking', () => {
    const sampleUrl = ['http:', '//', 'localhost:8080/docs'].join('');
    const rawUrl = ['http:', '//', 'localhost:8080/raw-path'].join('');
    const md = [
      '# Heading One',
      `Check **bold**, $E=mc^2$, and [OpenSolen Docs](${sampleUrl}) or ${rawUrl}.`,
      '```ts\nconst secret = 123;\n```',
      '- Bullet item with `inlineCode`',
    ].join('\n');

    const cleaned = stripMarkdownForSpeech(md);
    expect(cleaned).not.toContain('const secret');
    expect(cleaned).not.toContain('localhost:8080');
    expect(cleaned).not.toContain('**');
    expect(cleaned).not.toContain('$');
    expect(cleaned).toContain('Heading One');
    expect(cleaned).toContain('OpenSolen Docs');
    expect(cleaned).toContain('inlineCode');
  });

  it('synthesizes offline neural WAV speech via /api/tts/speak, reads engine header, plays audio, and revokes blob URL on stop', async () => {
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      headers: new Headers({
        'Content-Type': 'audio/wav',
        'X-OpenSolen-TTS-Engine': 'kokoro',
        'X-TTS-Voice': 'af_heart',
      }),
      blob: async () => new Blob(['RIFFfake-wav'], { type: 'audio/wav' }),
    });
    globalThis.fetch = fetchMock as unknown as typeof fetch;

    const { result, unmount } = renderHook(() => useLocalTTS());
    expect(result.current.isSupported).toBe(true);
    expect(result.current.supported).toBe(true);

    act(() => {
      result.current.setVoice('af_heart');
      result.current.setRate(1.25);
    });
    expect(window.localStorage.getItem('opensolen.tts.voice')).toBe('af_heart');
    expect(window.localStorage.getItem('opensolen.tts.rate')).toBe('1.25');

    act(() => {
      result.current.toggleSpeak('msg-1', '**Hello** `world`');
    });

    await waitFor(() => {
      expect(result.current.speakingMsgId).toBe('msg-1');
    });
    expect(result.current.activeEngine).toBe('kokoro');
    expect(fetchMock).toHaveBeenCalledWith(
      '/api/tts/speak',
      expect.objectContaining({
        method: 'POST',
        body: JSON.stringify({
          text: 'Hello world',
          voice: 'af_heart',
          rate: 1.25,
        }),
      })
    );
    expect(createObjectURLMock).toHaveBeenCalledTimes(1);
    expect(playMock).toHaveBeenCalledTimes(1);

    act(() => {
      result.current.stop();
    });
    expect(result.current.speakingMsgId).toBeNull();
    expect(result.current.activeEngine).toBeNull();
    expect(pauseMock).toHaveBeenCalledTimes(1);
    expect(revokeObjectURLMock).toHaveBeenCalledWith('blob:mock-neural-audio');

    unmount();
  });

  it('resets stale edge-tts localStorage voice ID back to auto when loading local voice catalog', async () => {
    window.localStorage.setItem('opensolen.tts.voice', 'en-US-AndrewMultilingualNeural');
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => ({
        provider: 'local',
        default_voice: 'af_heart',
        default_voice_fa: 'fa_IR-amir-medium',
        models_ready: { kokoro: true, piper_fa: false },
        voices: [
          {
            id: 'af_heart',
            label: 'Heart',
            description: 'Warm Natural Female (US)',
            lang: 'en-US',
            engine: 'kokoro',
            available: true,
          },
        ],
      }),
    });
    globalThis.fetch = fetchMock as unknown as typeof fetch;

    const { result } = renderHook(() => useLocalTTS());
    expect(result.current.voice).toBe('en-US-AndrewMultilingualNeural');

    await act(async () => {
      await result.current.ensureVoicesLoaded();
    });

    expect(result.current.voice).toBe('auto');
    expect(window.localStorage.getItem('opensolen.tts.voice')).toBe('auto');
    expect(result.current.modelsReady).toEqual({ kokoro: true, piper_fa: false });
  });

  it('automatically falls back to window.speechSynthesis when /api/tts/speak returns 503', async () => {
    const fetchMock = vi.fn().mockResolvedValue({
      ok: false,
      status: 503,
      json: async () => ({ detail: 'Neural TTS unavailable' }),
    });
    globalThis.fetch = fetchMock as unknown as typeof fetch;

    const { result } = renderHook(() => useLocalTTS());

    act(() => {
      result.current.toggleSpeak('msg-503', 'Offline fallback test');
    });

    await waitFor(() => {
      expect(result.current.speakingMsgId).toBe('msg-503');
    });
    expect(result.current.activeEngine).toBe('browser');
    expect(speakMock).toHaveBeenCalledTimes(1);
    const utterance = speakMock.mock.calls[0][0] as { text: string; rate: number };
    expect(utterance.text).toBe('Offline fallback test');
    expect(utterance.rate).toBe(1.0);
  });

  it('uses local browser speech directly when voice is set to browser and aborts/cleans up on unmount', () => {
    const fetchMock = vi.fn();
    globalThis.fetch = fetchMock as unknown as typeof fetch;

    const { result, unmount } = renderHook(() => useLocalTTS());

    act(() => {
      result.current.setVoice('browser');
      result.current.setRate(1.15);
    });
    expect(window.localStorage.getItem('opensolen.tts.voice')).toBe('browser');

    const rawUrl = ['http:', '//', 'localhost:8080/test'].join('');
    act(() => {
      result.current.toggleSpeak('msg-local', `**Hello** \`world\` ${rawUrl}`);
    });

    expect(fetchMock).not.toHaveBeenCalled();
    expect(speakMock).toHaveBeenCalledTimes(1);
    const spokenUtterance = speakMock.mock.calls[0][0] as { text: string; rate: number };
    expect(spokenUtterance.text).toBe('Hello world');
    expect(spokenUtterance.rate).toBe(1.15);
    expect(result.current.speakingMsgId).toBe('msg-local');
    expect(result.current.activeEngine).toBe('browser');

    act(() => {
      result.current.toggleSpeak('msg-local', '**Hello**');
    });
    expect(result.current.speakingMsgId).toBeNull();
    expect(cancelMock).toHaveBeenCalled();

    cancelMock.mockClear();
    unmount();
    expect(cancelMock).toHaveBeenCalledTimes(1);
  });

  it('aborts in-flight neural synthesis on unmount without triggering browser fallback', () => {
    let capturedSignal: AbortSignal | undefined;
    const fetchMock = vi.fn().mockImplementation((_url: string, init?: RequestInit) => {
      capturedSignal = init?.signal ?? undefined;
      return new Promise((_resolve, reject) => {
        init?.signal?.addEventListener('abort', () => {
          reject(new DOMException('Aborted', 'AbortError'));
        });
      });
    });
    globalThis.fetch = fetchMock as unknown as typeof fetch;

    const { result, unmount } = renderHook(() => useLocalTTS());

    act(() => {
      result.current.speak('msg-inflight', 'Pending audio request');
    });
    expect(result.current.loadingId).toBe('msg-inflight');
    expect(capturedSignal?.aborted).toBe(false);

    unmount();
    expect(capturedSignal?.aborted).toBe(true);
    expect(speakMock).not.toHaveBeenCalled();
  });

  it('splitSpeechChunks splits multi-sentence English and Persian paragraphs cleanly on sentence boundaries', () => {
    const enParagraph =
      'OpenSolen now runs one hundred percent offline neural speech right on your local computer without any cloud dependency. ' +
      'Each sentence is synthesized quickly so playback begins almost immediately after you click the Read Aloud button. ' +
      'Meanwhile, the next sentence is prefetched quietly in the background for seamless transitions from start to finish!';

    const enChunks = splitSpeechChunks(enParagraph);
    expect(enChunks.length).toBeGreaterThanOrEqual(2);
    expect(enChunks.every((c) => c.trim().length > 0)).toBe(true);
    expect(enChunks[0].endsWith('.')).toBe(true);

    const faParagraph =
      'سلام! امروز چطور می‌تونم کمکت کنم؟ ' +
      'ولا حالا می‌تواند متن‌های فارسی و انگلیسی را کاملاً آفلاین و با کیفیت طبیعی بخواند. ' +
      'وقتی جمله اول در حال پخش است، جمله بعدی به صورت خودکار در پس‌زمینه آماده می‌شود تا وقفه‌ای احساس نشود! ' +
      'آیا می‌خواهی همین حالا یک متن طولانی‌تر را با سرعت‌های مختلف امتحان کنی؟';

    const faChunks = splitSpeechChunks(faParagraph);
    expect(faChunks.length).toBeGreaterThanOrEqual(2);
    expect(faChunks.every((c) => c.trim().length > 0)).toBe(true);
    expect(faChunks.some((c) => c.includes('؟'))).toBe(true);
  });

  it('plays chunk 0 immediately, prefetches chunk 1 while playing, advances sequentially, and aborts cleanly on stop', async () => {
    const audioInstances: Array<{
      src: string;
      onended: (() => void) | null;
      onerror: (() => void) | null;
      play: ReturnType<typeof vi.fn>;
      pause: ReturnType<typeof vi.fn>;
    }> = [];

    class TrackingAudio {
      src = '';
      preload = '';
      onended: (() => void) | null = null;
      onerror: (() => void) | null = null;
      play = playMock;
      pause = pauseMock;
      load = vi.fn();
      setAttribute = vi.fn();
      constructor() {
        audioInstances.push(this);
      }
    }
    (globalThis as unknown as Record<string, unknown>).Audio = TrackingAudio;

    let urlSeq = 0;
    createObjectURLMock.mockImplementation(() => `blob:chunk-${urlSeq++}`);

    const chunkSignals: AbortSignal[] = [];
    const fetchMock = vi.fn().mockImplementation((_url: string, init?: RequestInit) => {
      if (init?.signal) chunkSignals.push(init.signal);
      return Promise.resolve({
        ok: true,
        status: 200,
        headers: new Headers({
          'Content-Type': 'audio/wav',
          'X-OpenSolen-TTS-Engine': 'kokoro',
          'X-TTS-Voice': 'af_heart',
        }),
        blob: async () => new Blob(['RIFFchunk'], { type: 'audio/wav' }),
      });
    });
    globalThis.fetch = fetchMock as unknown as typeof fetch;

    const longText =
      'First sentence is intentionally detailed so that chunk zero stays concise and starts playing right away without waiting for everything else. ' +
      'Second sentence is also long enough to live in chunk one so the hook prefetches it in the background while chunk zero is actively playing out loud.';

    const { result, unmount } = renderHook(() => useLocalTTS());

    act(() => {
      result.current.speak('msg-chunked', longText);
    });

    // Wait for chunk 0 to begin playing AND chunk 1 to be prefetched in the background
    await waitFor(() => {
      expect(result.current.speakingMsgId).toBe('msg-chunked');
      expect(fetchMock).toHaveBeenCalledTimes(2);
    });
    expect(result.current.activeEngine).toBe('kokoro');
    expect(playMock).toHaveBeenCalledTimes(1);

    // Finish chunk 0 -> should revoke chunk 0 URL and play prefetched chunk 1 seamlessly
    await act(async () => {
      audioInstances[0].onended?.();
    });

    await waitFor(() => {
      expect(playMock).toHaveBeenCalledTimes(2);
    });
    expect(revokeObjectURLMock).toHaveBeenCalledWith('blob:chunk-0');

    // Finish chunk 1 -> playback completes cleanly
    await act(async () => {
      audioInstances[0].onended?.();
    });

    await waitFor(() => {
      expect(result.current.speakingMsgId).toBeNull();
    });
    expect(revokeObjectURLMock).toHaveBeenCalledWith('blob:chunk-1');
    expect(result.current.activeEngine).toBeNull();

    // Also verify stop() aborts any in-flight prefetch and revokes active URLs
    let pendingPrefetchSignal: AbortSignal | undefined;
    let callCount = 0;
    const stopFetchMock = vi.fn().mockImplementation((_url: string, init?: RequestInit) => {
      callCount += 1;
      if (callCount === 1) {
        return Promise.resolve({
          ok: true,
          status: 200,
          headers: new Headers({ 'X-OpenSolen-TTS-Engine': 'kokoro' }),
          blob: async () => new Blob(['RIFFchunk0'], { type: 'audio/wav' }),
        });
      }
      pendingPrefetchSignal = init?.signal ?? undefined;
      return new Promise((_resolve, reject) => {
        init?.signal?.addEventListener('abort', () => {
          reject(new DOMException('Aborted', 'AbortError'));
        });
      });
    });
    globalThis.fetch = stopFetchMock as unknown as typeof fetch;

    act(() => {
      result.current.speak('msg-stop-prefetch', longText);
    });

    await waitFor(() => {
      expect(result.current.speakingMsgId).toBe('msg-stop-prefetch');
      expect(stopFetchMock).toHaveBeenCalledTimes(2);
    });
    expect(pendingPrefetchSignal?.aborted).toBe(false);

    act(() => {
      result.current.stop();
    });
    expect(pendingPrefetchSignal?.aborted).toBe(true);
    expect(result.current.speakingMsgId).toBeNull();

    unmount();
  });
});
