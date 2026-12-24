import { useCallback, useEffect, useRef, useState } from 'react';
import {
  fetchTTSVoices,
  synthesizeSpeech,
  SynthesizedSpeechResult,
  TTSModelsReady,
  TTSVoiceOption,
} from '../api/opensolen';

const TTS_RATE_STORAGE_KEY = 'opensolen.tts.rate';
const TTS_VOICE_STORAGE_KEY = 'opensolen.tts.voice';

export const DEFAULT_TTS_VOICES: TTSVoiceOption[] = [
  {
    id: 'af_heart',
    label: 'Heart',
    description: 'Warm Natural Female (US)',
    lang: 'en-US',
    language: 'en-US',
    gender: 'Female',
    engine: 'kokoro',
  },
  {
    id: 'af_bella',
    label: 'Bella',
    description: 'Clear Expressive Female (US)',
    lang: 'en-US',
    language: 'en-US',
    gender: 'Female',
    engine: 'kokoro',
  },
  {
    id: 'am_michael',
    label: 'Michael',
    description: 'Natural Male (US)',
    lang: 'en-US',
    language: 'en-US',
    gender: 'Male',
    engine: 'kokoro',
  },
  {
    id: 'bm_george',
    label: 'George',
    description: 'Natural Male (UK)',
    lang: 'en-GB',
    language: 'en-GB',
    gender: 'Male',
    engine: 'kokoro',
  },
  {
    id: 'fa_IR-amir-medium',
    label: 'Amir',
    description: 'Persian Male (Offline)',
    lang: 'fa-IR',
    language: 'fa-IR',
    gender: 'Male',
    engine: 'piper',
  },
  {
    id: 'fa_IR-gyro-medium',
    label: 'Gyro',
    description: 'Persian (Offline)',
    lang: 'fa-IR',
    language: 'fa-IR',
    gender: 'Male',
    engine: 'piper',
  },
];

/**
 * Strip markdown formatting, fenced code blocks, LaTeX delimiters, and raw URLs
 * so both local neural TTS and Web Speech Synthesis sound natural and readable.
 */
export function stripMarkdownForSpeech(markdown: string): string {
  if (!markdown) return '';
  let text = markdown;

  // Remove fenced code blocks (```...```)
  text = text.replace(/```[\s\S]*?```/g, ' ');
  // Remove thinking tags if any remained
  text = text.replace(/<think(?:ing)?>[\s\S]*?<\/think(?:ing)?>/gi, ' ');
  // Remove markdown images ![alt](url)
  text = text.replace(/!\[[^\]]*\]\([^)]*\)/g, ' ');
  // Convert markdown links [label](url) -> label
  text = text.replace(/\[([^\]]+)\]\([^)]*\)/g, '$1');
  // Remove raw URLs
  text = text.replace(/https?:\/\/\S+/gi, ' ');
  // Unwrap inline code backticks
  text = text.replace(/`([^`]+)`/g, '$1');
  // Strip LaTeX delimiters
  text = text.replace(/\$\$/g, ' ');
  text = text.replace(/\$([^$\n]+)\$/g, '$1');
  text = text.replace(/\$/g, ' ');
  // Remove HTML tags
  text = text.replace(/<\/?[a-zA-Z][^>]*>/g, ' ');
  // Remove headings, blockquotes, horizontal rules, list markers, table pipes
  text = text.replace(/^\s{0,3}#{1,6}\s+/gm, '');
  text = text.replace(/^\s*>\s?/gm, '');
  text = text.replace(/^\s*[-*_]{3,}\s*$/gm, ' ');
  text = text.replace(/^\s*[-*+]\s+/gm, '');
  text = text.replace(/^\s*\d+\.\s+/gm, '');
  text = text.replace(/\|/g, ' ');
  // Strip emphasis markers (*, _, ~)
  text = text.replace(/[*_~]+/g, '');
  // Collapse whitespace
  text = text.replace(/\s+/g, ' ').trim();

  return text;
}

/**
 * Split cleaned speech text into natural sentence chunks (~120-240 chars)
 * preserving English (. ! ?) and Persian/Arabic (؟ ! . ۔) boundaries so
 * local neural TTS can start playing chunk 0 quickly while prefetching the rest.
 */
export function splitSpeechChunks(
  text: string,
  targetMinChars = 120,
  targetMaxChars = 240
): string[] {
  const normalized = (text || '').replace(/\s+/g, ' ').trim();
  if (!normalized) return [];
  if (normalized.length <= targetMaxChars) return [normalized];

  // Extract sentence-like spans keeping terminal English/Persian punctuation attached
  const rawSentences =
    normalized.match(/[^.!?؟۔]+(?:[.!?؟۔]+["'»”)\]]*)?(?:\s+|$)/g) ?? [normalized];

  const sentences: string[] = [];
  for (const part of rawSentences) {
    const trimmed = part.trim();
    if (!trimmed) continue;
    if (trimmed.length <= targetMaxChars) {
      sentences.push(trimmed);
      continue;
    }
    // Split oversized single sentences cleanly on clause punctuation or word boundaries
    let remaining = trimmed;
    while (remaining.length > targetMaxChars) {
      const windowStr = remaining.slice(0, targetMaxChars);
      let splitAt = -1;
      for (const sep of ['; ', '؛ ', ': ', ', ', '، ', ' — ', ' - ']) {
        const idx = windowStr.lastIndexOf(sep);
        if (idx >= Math.floor(targetMinChars * 0.6)) {
          splitAt = Math.max(splitAt, idx + sep.length);
        }
      }
      if (splitAt === -1) {
        const lastSpace = windowStr.lastIndexOf(' ');
        splitAt = lastSpace >= Math.floor(targetMaxChars * 0.5) ? lastSpace : targetMaxChars;
      }
      const head = remaining.slice(0, splitAt).trim();
      if (head) sentences.push(head);
      remaining = remaining.slice(splitAt).trim();
    }
    if (remaining) sentences.push(remaining);
  }

  const chunks: string[] = [];
  let current = '';
  for (const sentence of sentences) {
    if (!current) {
      current = sentence;
      continue;
    }
    const combined = `${current} ${sentence}`;
    // Keep chunk 0 snappy so first audio starts quickly; pack subsequent chunks up to targetMaxChars
    const limit = chunks.length === 0 ? Math.min(targetMaxChars, 180) : targetMaxChars;
    if (combined.length <= limit) {
      current = combined;
    } else if (current.length < targetMinChars && combined.length <= targetMaxChars) {
      current = combined;
    } else {
      chunks.push(current);
      current = sentence;
    }
  }
  if (current) {
    chunks.push(current);
  }

  return chunks.filter((c) => c.length > 0);
}

function readStoredRate(): number {
  try {
    const raw = window.localStorage.getItem(TTS_RATE_STORAGE_KEY);
    if (raw) {
      const parsed = Number(raw);
      if (Number.isFinite(parsed) && parsed >= 0.5 && parsed <= 2.0) {
        return parsed;
      }
    }
  } catch {
    // Ignore localStorage errors
  }
  return 1.0;
}

function readStoredVoice(): string {
  try {
    const raw = window.localStorage.getItem(TTS_VOICE_STORAGE_KEY);
    if (raw && raw.trim()) {
      return raw.trim();
    }
  } catch {
    // Ignore localStorage errors
  }
  return 'auto';
}

export type ActiveTTSEngine = 'kokoro' | 'piper' | 'edge' | 'neural' | 'browser' | null;

function normalizeEngineHeader(raw: string | null): ActiveTTSEngine {
  const normalized = (raw || '').trim().toLowerCase();
  if (normalized === 'kokoro' || normalized === 'piper' || normalized === 'edge') {
    return normalized;
  }
  return 'neural';
}

function isAbortError(err: unknown, signal?: AbortSignal): boolean {
  return Boolean(
    signal?.aborted ||
      (err instanceof DOMException && err.name === 'AbortError') ||
      (err instanceof Error && err.name === 'AbortError')
  );
}

export function useLocalTTS() {
  const browserSupported =
    typeof window !== 'undefined' &&
    typeof window.speechSynthesis !== 'undefined' &&
    typeof SpeechSynthesisUtterance !== 'undefined';

  const neuralSupported =
    typeof window !== 'undefined' &&
    typeof Audio !== 'undefined' &&
    typeof fetch === 'function';

  const isSupported = browserSupported || neuralSupported;

  const [speakingMsgId, setSpeakingMsgId] = useState<string | null>(null);
  const [loadingId, setLoadingId] = useState<string | null>(null);
  const [activeEngine, setActiveEngine] = useState<ActiveTTSEngine>(null);
  const [lastError, setLastError] = useState<string | null>(null);
  const [ttsProvider, setTTSProvider] = useState<string>('local');
  const [modelsReady, setModelsReady] = useState<TTSModelsReady | null>(null);
  const [rate, setRateState] = useState<number>(() =>
    typeof window !== 'undefined' ? readStoredRate() : 1.0
  );
  const [voice, setVoiceState] = useState<string>(() =>
    typeof window !== 'undefined' ? readStoredVoice() : 'auto'
  );
  const [voices, setVoices] = useState<TTSVoiceOption[]>(DEFAULT_TTS_VOICES);

  const abortControllersRef = useRef<Set<AbortController>>(new Set());
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const objectUrlsRef = useRef<Set<string>>(new Set());
  const requestIdRef = useRef<number>(0);
  const mountedRef = useRef<boolean>(true);
  const voicesLoadedRef = useRef<boolean>(false);

  const revokeUrl = useCallback((url: string) => {
    if (!url) return;
    objectUrlsRef.current.delete(url);
    try {
      URL.revokeObjectURL(url);
    } catch {
      // Ignore URL revoke errors
    }
  }, []);

  const cleanupNeuralPlayback = useCallback(() => {
    for (const ctrl of abortControllersRef.current) {
      try {
        ctrl.abort();
      } catch {
        // Ignore abort errors
      }
    }
    abortControllersRef.current.clear();

    if (audioRef.current) {
      audioRef.current.onended = null;
      audioRef.current.onerror = null;
      try {
        audioRef.current.pause();
      } catch {
        // Ignore audio pause errors
      }
      audioRef.current = null;
    }

    for (const url of objectUrlsRef.current) {
      try {
        URL.revokeObjectURL(url);
      } catch {
        // Ignore URL revoke errors
      }
    }
    objectUrlsRef.current.clear();
  }, []);

  const ensureVoicesLoaded = useCallback(async () => {
    if (voicesLoadedRef.current || !neuralSupported) return;
    voicesLoadedRef.current = true;
    try {
      const data = await fetchTTSVoices();
      if (!mountedRef.current || !data) return;
      if (typeof data.provider === 'string' && data.provider.trim()) {
        setTTSProvider(data.provider.trim().toLowerCase());
      }
      if (data.models_ready && typeof data.models_ready === 'object') {
        setModelsReady({
          kokoro: Boolean(data.models_ready.kokoro),
          piper_fa: Boolean(data.models_ready.piper_fa),
        });
      }
      if (Array.isArray(data.voices) && data.voices.length > 0) {
        setVoices(data.voices);
        const validIds = new Set(data.voices.map((v) => v.id));
        setVoiceState((current) => {
          if (current !== 'auto' && current !== 'browser' && !validIds.has(current)) {
            try {
              window.localStorage.setItem(TTS_VOICE_STORAGE_KEY, 'auto');
            } catch {
              // Ignore localStorage errors
            }
            return 'auto';
          }
          return current;
        });
      }
    } catch {
      // Keep built-in DEFAULT_TTS_VOICES when offline
    }
  }, [neuralSupported]);

  const refreshVoices = useCallback(async () => {
    voicesLoadedRef.current = false;
    await ensureVoicesLoaded();
  }, [ensureVoicesLoaded]);

  const setRate = useCallback((nextRate: number) => {
    const clamped = Math.min(2.0, Math.max(0.5, Number(nextRate) || 1.0));
    setRateState(clamped);
    try {
      window.localStorage.setItem(TTS_RATE_STORAGE_KEY, String(clamped));
    } catch {
      // Ignore storage quota errors
    }
  }, []);

  const setVoice = useCallback((nextVoice: string) => {
    const normalized = (nextVoice || 'auto').trim() || 'auto';
    setVoiceState(normalized);
    try {
      window.localStorage.setItem(TTS_VOICE_STORAGE_KEY, normalized);
    } catch {
      // Ignore storage quota errors
    }
  }, []);

  const stop = useCallback(() => {
    requestIdRef.current += 1;
    cleanupNeuralPlayback();
    if (browserSupported) {
      try {
        window.speechSynthesis.cancel();
      } catch {
        // Ignore synthesis cancel errors
      }
    }
    setLoadingId(null);
    setSpeakingMsgId(null);
    setActiveEngine(null);
  }, [browserSupported, cleanupNeuralPlayback]);

  const speakWithBrowser = useCallback(
    (msgId: string, cleaned: string, reqId: number) => {
      if (!browserSupported || !mountedRef.current || requestIdRef.current !== reqId) {
        if (mountedRef.current && requestIdRef.current === reqId) {
          setLoadingId(null);
          setSpeakingMsgId(null);
          setActiveEngine(null);
        }
        return;
      }

      try {
        window.speechSynthesis.cancel();
        const utterance = new SpeechSynthesisUtterance(cleaned);
        utterance.rate = rate;
        utterance.onend = () => {
          if (mountedRef.current && requestIdRef.current === reqId) {
            setSpeakingMsgId((current) => (current === msgId ? null : current));
            setActiveEngine(null);
          }
        };
        utterance.onerror = () => {
          if (mountedRef.current && requestIdRef.current === reqId) {
            setSpeakingMsgId((current) => (current === msgId ? null : current));
            setActiveEngine(null);
          }
        };
        setLoadingId(null);
        setSpeakingMsgId(msgId);
        setActiveEngine('browser');
        window.speechSynthesis.speak(utterance);
      } catch {
        setLoadingId(null);
        setSpeakingMsgId(null);
        setActiveEngine(null);
      }
    },
    [browserSupported, rate]
  );

  const speak = useCallback(
    (msgId: string, markdownText: string) => {
      if (!isSupported) return;
      const cleaned = stripMarkdownForSpeech(markdownText);
      if (!cleaned) {
        stop();
        return;
      }

      // Cancel any active speech or in-flight synthesis before starting
      cleanupNeuralPlayback();
      if (browserSupported) {
        try {
          window.speechSynthesis.cancel();
        } catch {
          // Ignore cancel errors
        }
      }

      const reqId = ++requestIdRef.current;

      if (voice === 'browser' || !neuralSupported) {
        speakWithBrowser(msgId, cleaned, reqId);
        return;
      }

      const chunks = splitSpeechChunks(cleaned);
      if (chunks.length === 0) {
        stop();
        return;
      }

      setLoadingId(msgId);
      setSpeakingMsgId(null);
      setActiveEngine(null);

      // iOS Safari audio unlock: synchronously create & prime the HTMLAudioElement
      // inside the user click/tap gesture before awaiting async synthesis.
      const primedAudio = new Audio();
      try {
        primedAudio.preload = 'auto';
        if (typeof primedAudio.setAttribute === 'function') {
          primedAudio.setAttribute('playsinline', 'true');
        }
        if (typeof primedAudio.load === 'function') {
          primedAudio.load();
        }
      } catch {
        // Ignore priming errors in headless/test environments
      }
      audioRef.current = primedAudio;

      const startChunkFetch = (chunkText: string): {
        controller: AbortController;
        promise: Promise<SynthesizedSpeechResult>;
      } => {
        const controller = new AbortController();
        abortControllersRef.current.add(controller);
        const promise = synthesizeSpeech({
          text: chunkText,
          voice,
          rate,
          signal: controller.signal,
        }).finally(() => {
          abortControllersRef.current.delete(controller);
        });
        // Prevent unhandled rejection warnings if aborted while prefetched in background
        promise.catch(() => {});
        return { controller, promise };
      };

      const playBlobOnAudio = (
        audio: HTMLAudioElement,
        url: string,
        engineName: ActiveTTSEngine
      ): Promise<void> =>
        new Promise<void>((resolve, reject) => {
          audio.src = url;
          audio.onended = () => {
            audio.onended = null;
            audio.onerror = null;
            resolve();
          };
          audio.onerror = () => {
            audio.onended = null;
            audio.onerror = null;
            reject(new Error('Audio playback failed'));
          };

          setLoadingId(null);
          setSpeakingMsgId(msgId);
          setActiveEngine(engineName);

          Promise.resolve(audio.play()).catch((playErr) => {
            audio.onended = null;
            audio.onerror = null;
            reject(playErr);
          });
        });

      void (async () => {
        let currentFetch = startChunkFetch(chunks[0]);
        let currentIndex = 0;

        try {
          for (let i = 0; i < chunks.length; i += 1) {
            currentIndex = i;
            const { controller, promise } = currentFetch;
            const { blob, engine } = await promise;

            if (!mountedRef.current || requestIdRef.current !== reqId || controller.signal.aborted) {
              return;
            }

            // Prefetch chunk i+1 in the background while chunk i plays
            const nextFetch = i + 1 < chunks.length ? startChunkFetch(chunks[i + 1]) : null;

            // Supports both audio/wav (Kokoro/Piper) and audio/mpeg (Edge) seamlessly
            const url = URL.createObjectURL(blob);
            objectUrlsRef.current.add(url);

            // Reuse the gesture-primed HTMLAudioElement across chunks (iOS Safari safe)
            const audio = audioRef.current || new Audio();
            audioRef.current = audio;

            try {
              await playBlobOnAudio(audio, url, normalizeEngineHeader(engine));
            } finally {
              revokeUrl(url);
            }

            if (!mountedRef.current || requestIdRef.current !== reqId) {
              return;
            }

            if (nextFetch) {
              currentFetch = nextFetch;
            }
          }

          if (mountedRef.current && requestIdRef.current === reqId) {
            audioRef.current = null;
            setSpeakingMsgId(null);
            setLoadingId(null);
            setActiveEngine(null);
          }
        } catch (err) {
          if (
            isAbortError(err, currentFetch.controller.signal) ||
            !mountedRef.current ||
            requestIdRef.current !== reqId
          ) {
            return;
          }
          const errDetail = err instanceof Error ? err.message : String(err || 'Neural TTS synthesis failed.');
          setLastError(errDetail);
          cleanupNeuralPlayback();
          const fallbackText =
            currentIndex === 0 ? cleaned : chunks.slice(currentIndex).join(' ');
          speakWithBrowser(msgId, fallbackText, reqId);
        }
      })();
    },
    [
      browserSupported,
      cleanupNeuralPlayback,
      isSupported,
      neuralSupported,
      rate,
      revokeUrl,
      speakWithBrowser,
      stop,
      voice,
    ]
  );

  const toggleSpeak = useCallback(
    (msgId: string, markdownText: string) => {
      if (speakingMsgId === msgId || loadingId === msgId) {
        stop();
      } else {
        speak(msgId, markdownText);
      }
    },
    [loadingId, speakingMsgId, speak, stop]
  );

  // Abort in-flight requests, revoke blob URLs, and cancel active speech cleanly on unmount
  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      requestIdRef.current += 1;
      cleanupNeuralPlayback();
      if (browserSupported) {
        try {
          window.speechSynthesis.cancel();
        } catch {
          // Ignore cleanup errors
        }
      }
    };
  }, [browserSupported, cleanupNeuralPlayback]);

  return {
    isSupported,
    supported: isSupported,
    speakingMsgId,
    speakingId: speakingMsgId,
    refreshVoices,
    loadingId,
    activeEngine,
    lastError,
    ttsProvider,
    modelsReady,
    rate,
    setRate,
    voice,
    setVoice,
    voices,
    ensureVoicesLoaded,
    speak,
    stop,
    toggleSpeak,
    toggle: toggleSpeak,
    stripMarkdownForSpeech,
  };
}
