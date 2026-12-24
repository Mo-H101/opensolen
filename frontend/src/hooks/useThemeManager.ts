import { useCallback, useEffect, useState } from 'react';
import { syncDesktopWindowTheme } from '../api/desktopIpc';

export type ThemePreference = 'dark' | 'light' | 'system';
export type ResolvedTheme = 'dark' | 'light';
export type PaletteName = 'atelier-clay' | 'doomsday-parchment';
export type DensityMode = 'comfortable' | 'compact';

export const THEME_STORAGE_KEY = 'opensolen.theme';
export const PALETTE_STORAGE_KEY = 'opensolen.palette';
export const DENSITY_STORAGE_KEY = 'opensolen.density';

export const DEFAULT_THEME: ThemePreference = 'dark';
export const DEFAULT_PALETTE: PaletteName = 'atelier-clay';
export const DEFAULT_DENSITY: DensityMode = 'comfortable';

const THEME_META_COLORS: Record<PaletteName, Record<ResolvedTheme, string>> = {
  'atelier-clay': { dark: '#070706', light: '#FAF8F5' },
  'doomsday-parchment': { dark: '#060706', light: '#F8F6F2' },
};

function safeReadStorage(key: string): string | null {
  try {
    return window.localStorage.getItem(key);
  } catch {
    return null;
  }
}

function safeWriteStorage(key: string, value: string): void {
  try {
    window.localStorage.setItem(key, value);
  } catch {
    // Ignore storage quota or sandbox errors
  }
}

function readSystemPrefersLight(): boolean {
  try {
    return (
      typeof window !== 'undefined' &&
      typeof window.matchMedia === 'function' &&
      window.matchMedia('(prefers-color-scheme: light)').matches
    );
  } catch {
    return false;
  }
}

function parseThemePreference(raw: string | null): ThemePreference {
  if (raw === 'dark' || raw === 'light' || raw === 'system') {
    return raw;
  }
  return DEFAULT_THEME;
}

function parsePalette(raw: string | null): PaletteName {
  if (raw === 'atelier-clay' || raw === 'doomsday-parchment') {
    return raw;
  }
  return DEFAULT_PALETTE;
}

function parseDensity(raw: string | null): DensityMode {
  if (raw === 'comfortable' || raw === 'compact') {
    return raw;
  }
  return DEFAULT_DENSITY;
}

export interface ThemeManagerState {
  theme: ThemePreference;
  resolvedTheme: ResolvedTheme;
  isDark: boolean;
  palette: PaletteName;
  density: DensityMode;
  setTheme: (next: ThemePreference) => void;
  toggleTheme: () => void;
  setPalette: (next: PaletteName) => void;
  togglePalette: () => void;
  setDensity: (next: DensityMode) => void;
  toggleDensity: () => void;
}

const FAVICON_PALETTES: Record<
  PaletteName,
  { bg: string; border: string; arcStart: string; arcEnd: string; highlight: string }
> = {
  'atelier-clay': {
    bg: '#141413',
    border: '#2A2622',
    arcStart: '#D4943A',
    arcEnd: '#F5C76B',
    highlight: '#FFF1D0',
  },
  'doomsday-parchment': {
    bg: '#101614',
    border: '#1F332B',
    arcStart: '#10B981',
    arcEnd: '#34D399',
    highlight: '#D1FAE5',
  },
};

function buildFaviconDataUri(palette: PaletteName): string {
  const c = FAVICON_PALETTES[palette] ?? FAVICON_PALETTES['atelier-clay'];
  const svg =
    `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" fill="none">` +
    `<defs>` +
    `<linearGradient id="u" x1="14" y1="10" x2="48" y2="40" gradientUnits="userSpaceOnUse">` +
    `<stop offset="0%" stop-color="${c.arcStart}"/><stop offset="100%" stop-color="${c.arcEnd}"/>` +
    `</linearGradient>` +
    `<linearGradient id="l" x1="50" y1="54" x2="16" y2="24" gradientUnits="userSpaceOnUse">` +
    `<stop offset="0%" stop-color="${c.arcStart}"/><stop offset="100%" stop-color="${c.arcEnd}"/>` +
    `</linearGradient>` +
    `</defs>` +
    `<rect x="2" y="2" width="60" height="60" rx="14" fill="${c.bg}" stroke="${c.border}" stroke-width="1.5"/>` +
    `<path d="M 46 19 C 43 12 35 10 27 11.5 C 18.5 13 13.5 19.5 15 27 C 16.5 34 23.5 36.5 33 38.2" stroke="url(#u)" stroke-width="7.2" stroke-linecap="round" stroke-linejoin="round"/>` +
    `<path d="M 18 45 C 21 52 29 54 37 52.5 C 45.5 51 50.5 44.5 49 37 C 47.5 30 40.5 27.5 31 25.8" stroke="url(#l)" stroke-width="7.2" stroke-linecap="round" stroke-linejoin="round"/>` +
    `<path d="M 42.5 18.2 C 39.8 14.2 33.8 12.8 27.8 14 C 21.6 15.2 17.8 19.8 18.4 25.4" stroke="${c.highlight}" stroke-opacity="0.88" stroke-width="1.8" stroke-linecap="round"/>` +
    `<path d="M 21.5 45.8 C 24.2 49.8 30.2 51.2 36.2 50 C 42.4 48.8 46.2 44.2 45.6 38.6" stroke="${c.highlight}" stroke-opacity="0.88" stroke-width="1.8" stroke-linecap="round"/>` +
    `</svg>`;
  return `data:image/svg+xml,${encodeURIComponent(svg)}`;
}

/**
 * Manages OpenSolen v2.0 theme (`dark` | `light` | `system`), Luxury Editorial
 * palette (`atelier-clay` | `doomsday-parchment`), and density
 * (`comfortable` | `compact`) with `localStorage` persistence, DOM attribute
 * sync, live palette-reactive favicon sync, and Tauri Win32 native titlebar
 * synchronization.
 */
export function useThemeManager(): ThemeManagerState {
  const [theme, setThemeState] = useState<ThemePreference>(() =>
    parseThemePreference(safeReadStorage(THEME_STORAGE_KEY))
  );
  const [palette, setPaletteState] = useState<PaletteName>(() =>
    parsePalette(safeReadStorage(PALETTE_STORAGE_KEY))
  );
  const [density, setDensityState] = useState<DensityMode>(() =>
    parseDensity(safeReadStorage(DENSITY_STORAGE_KEY))
  );
  const [systemPrefersLight, setSystemPrefersLight] = useState<boolean>(() =>
    readSystemPrefersLight()
  );

  useEffect(() => {
    if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') {
      return;
    }
    const mql = window.matchMedia('(prefers-color-scheme: light)');
    const handleChange = (event: MediaQueryListEvent) => {
      setSystemPrefersLight(event.matches);
    };
    setSystemPrefersLight(mql.matches);
    if (typeof mql.addEventListener === 'function') {
      mql.addEventListener('change', handleChange);
      return () => mql.removeEventListener('change', handleChange);
    }
    return undefined;
  }, []);

  const resolvedTheme: ResolvedTheme =
    theme === 'system' ? (systemPrefersLight ? 'light' : 'dark') : theme;
  const isDark = resolvedTheme === 'dark';

  useEffect(() => {
    const root = document.documentElement;
    root.dataset.theme = resolvedTheme;
    root.dataset.palette = palette;
    root.dataset.density = density;
    root.classList.toggle('dark', isDark);

    const themeColorMeta = document.querySelector('meta[name="theme-color"]');
    if (themeColorMeta) {
      themeColorMeta.setAttribute('content', THEME_META_COLORS[palette][resolvedTheme]);
    }

    const faviconLink = document.querySelector('link[rel="icon"]');
    if (faviconLink) {
      faviconLink.setAttribute('href', buildFaviconDataUri(palette));
    }
  }, [resolvedTheme, palette, density, isDark]);

  useEffect(() => {
    void syncDesktopWindowTheme(isDark);
  }, [isDark]);

  const setTheme = useCallback((next: ThemePreference) => {
    setThemeState(next);
    safeWriteStorage(THEME_STORAGE_KEY, next);
  }, []);

  const toggleTheme = useCallback(() => {
    const next: ThemePreference = isDark ? 'light' : 'dark';
    setThemeState(next);
    safeWriteStorage(THEME_STORAGE_KEY, next);
  }, [isDark]);

  const setPalette = useCallback((next: PaletteName) => {
    setPaletteState(next);
    safeWriteStorage(PALETTE_STORAGE_KEY, next);
  }, []);

  const togglePalette = useCallback(() => {
    setPaletteState((prev) => {
      const next: PaletteName =
        prev === 'atelier-clay' ? 'doomsday-parchment' : 'atelier-clay';
      safeWriteStorage(PALETTE_STORAGE_KEY, next);
      return next;
    });
  }, []);

  const setDensity = useCallback((next: DensityMode) => {
    setDensityState(next);
    safeWriteStorage(DENSITY_STORAGE_KEY, next);
  }, []);

  const toggleDensity = useCallback(() => {
    setDensityState((prev) => {
      const next: DensityMode = prev === 'comfortable' ? 'compact' : 'comfortable';
      safeWriteStorage(DENSITY_STORAGE_KEY, next);
      return next;
    });
  }, []);

  return {
    theme,
    resolvedTheme,
    isDark,
    palette,
    density,
    setTheme,
    toggleTheme,
    setPalette,
    togglePalette,
    setDensity,
    toggleDensity,
  };
}
