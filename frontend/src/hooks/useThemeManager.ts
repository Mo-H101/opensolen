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

/**
 * Manages OpenSolen v2.0 theme (`dark` | `light` | `system`), Luxury Editorial
 * palette (`atelier-clay` | `doomsday-parchment`), and density
 * (`comfortable` | `compact`) with `localStorage` persistence, DOM attribute
 * sync, and Tauri Win32 native titlebar synchronization.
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
