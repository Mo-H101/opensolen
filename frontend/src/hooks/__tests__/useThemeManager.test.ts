import { act, renderHook } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import themeInitCode from '../../../public/theme-init.js?raw';
import {
  DENSITY_STORAGE_KEY,
  PALETTE_STORAGE_KEY,
  THEME_STORAGE_KEY,
  useThemeManager,
} from '../useThemeManager';

function runThemeInitScript(): void {
  // Execute the IIFE in the jsdom global context
  new Function(themeInitCode)();
}

function mockMatchMedia(prefersLight: boolean): void {
  Object.defineProperty(window, 'matchMedia', {
    writable: true,
    configurable: true,
    value: vi.fn().mockImplementation((query: string) => ({
      matches: query.includes('light') ? prefersLight : !prefersLight,
      media: query,
      onchange: null,
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
      addListener: vi.fn(),
      removeListener: vi.fn(),
      dispatchEvent: vi.fn(),
    })),
  });
}

describe('Zero-Flash Pre-Paint Boot (public/theme-init.js)', () => {
  beforeEach(() => {
    window.localStorage.clear();
    document.documentElement.removeAttribute('data-theme');
    document.documentElement.removeAttribute('data-palette');
    document.documentElement.removeAttribute('data-density');
    document.documentElement.className = '';
    document.head.innerHTML = '<meta name="theme-color" content="#070706" />';
    mockMatchMedia(false);
  });

  it('defaults to atelier-clay + dark + comfortable before first paint', () => {
    runThemeInitScript();

    expect(document.documentElement.dataset.theme).toBe('dark');
    expect(document.documentElement.dataset.palette).toBe('atelier-clay');
    expect(document.documentElement.dataset.density).toBe('comfortable');
    expect(document.documentElement.classList.contains('dark')).toBe(true);
    expect(
      document.querySelector('meta[name="theme-color"]')?.getAttribute('content')
    ).toBe('#070706');
  });

  it('restores persisted doomsday-parchment light + compact settings without flash', () => {
    window.localStorage.setItem(THEME_STORAGE_KEY, 'light');
    window.localStorage.setItem(PALETTE_STORAGE_KEY, 'doomsday-parchment');
    window.localStorage.setItem(DENSITY_STORAGE_KEY, 'compact');

    runThemeInitScript();

    expect(document.documentElement.dataset.theme).toBe('light');
    expect(document.documentElement.dataset.palette).toBe('doomsday-parchment');
    expect(document.documentElement.dataset.density).toBe('compact');
    expect(document.documentElement.classList.contains('dark')).toBe(false);
    expect(
      document.querySelector('meta[name="theme-color"]')?.getAttribute('content')
    ).toBe('#F8F6F2');
  });

  it('resolves theme="system" via prefers-color-scheme and ignores invalid storage values', () => {
    mockMatchMedia(true);
    window.localStorage.setItem(THEME_STORAGE_KEY, 'system');
    window.localStorage.setItem(PALETTE_STORAGE_KEY, 'invalid-palette');
    window.localStorage.setItem(DENSITY_STORAGE_KEY, 'invalid-density');

    runThemeInitScript();

    expect(document.documentElement.dataset.theme).toBe('light');
    expect(document.documentElement.dataset.palette).toBe('atelier-clay');
    expect(document.documentElement.dataset.density).toBe('comfortable');
    expect(document.documentElement.classList.contains('dark')).toBe(false);
    expect(
      document.querySelector('meta[name="theme-color"]')?.getAttribute('content')
    ).toBe('#FAF8F5');
  });
});

describe('useThemeManager hook', () => {
  beforeEach(() => {
    window.localStorage.clear();
    document.documentElement.removeAttribute('data-theme');
    document.documentElement.removeAttribute('data-palette');
    document.documentElement.removeAttribute('data-density');
    document.documentElement.className = '';
    document.head.innerHTML = '<meta name="theme-color" content="#070706" />';
    mockMatchMedia(false);
    delete (window as unknown as Record<string, unknown>).__TAURI__;
  });

  afterEach(() => {
    delete (window as unknown as Record<string, unknown>).__TAURI__;
    vi.restoreAllMocks();
  });

  it('persists theme, palette, and density updates to localStorage and DOM attributes', () => {
    const { result } = renderHook(() => useThemeManager());

    expect(result.current.theme).toBe('dark');
    expect(result.current.palette).toBe('atelier-clay');
    expect(result.current.density).toBe('comfortable');

    act(() => {
      result.current.toggleTheme();
      result.current.setPalette('doomsday-parchment');
      result.current.setDensity('compact');
    });

    expect(result.current.isDark).toBe(false);
    expect(window.localStorage.getItem(THEME_STORAGE_KEY)).toBe('light');
    expect(window.localStorage.getItem(PALETTE_STORAGE_KEY)).toBe('doomsday-parchment');
    expect(window.localStorage.getItem(DENSITY_STORAGE_KEY)).toBe('compact');
    expect(document.documentElement.dataset.theme).toBe('light');
    expect(document.documentElement.dataset.palette).toBe('doomsday-parchment');
    expect(document.documentElement.dataset.density).toBe('compact');
    expect(document.documentElement.classList.contains('dark')).toBe(false);
  });

  it('invokes set_window_theme Tauri IPC when running in desktop mode', () => {
    const invokeMock = vi.fn().mockResolvedValue(undefined);
    (window as unknown as Record<string, unknown>).__TAURI__ = {
      core: { invoke: invokeMock },
    };

    const { result } = renderHook(() => useThemeManager());
    expect(invokeMock).toHaveBeenCalledWith('set_window_theme', { dark: true });

    act(() => {
      result.current.setTheme('light');
    });
    expect(invokeMock).toHaveBeenCalledWith('set_window_theme', { dark: false });
  });
});
