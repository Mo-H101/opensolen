/**
 * OpenSolen v2.0 — Zero-Flash CSP-Compliant Pre-Paint Theme Boot (M3.1 / SPEC_03)
 *
 * Loaded synchronously in <head> via <script src="/theme-init.js"></script>
 * (ZERO inline JS/CSS, compatible with `script-src 'self'; style-src-elem 'self'`).
 *
 * Applies `data-theme`, `data-palette`, `data-density`, and Tailwind `.dark`
 * class to `document.documentElement` before first paint.
 */
(function () {
  var THEME_KEY = 'opensolen.theme';
  var PALETTE_KEY = 'opensolen.palette';
  var DENSITY_KEY = 'opensolen.density';

  var VALID_THEMES = { dark: true, light: true, system: true };
  var VALID_PALETTES = { 'atelier-clay': true, 'doomsday-parchment': true };
  var VALID_DENSITIES = { comfortable: true, compact: true };

  var THEME_COLORS = {
    'atelier-clay': { dark: '#070706', light: '#FAF8F5' },
    'doomsday-parchment': { dark: '#060706', light: '#F8F6F2' },
  };

  function safeGet(key, legacyKey) {
    try {
      var val = window.localStorage.getItem(key);
      if (val !== null) return val;
      if (legacyKey) return window.localStorage.getItem(legacyKey);
    } catch (_err) {
      // Ignore storage access errors (private mode / restricted sandbox)
    }
    return null;
  }

  function prefersLight() {
    try {
      return (
        typeof window.matchMedia === 'function' &&
        window.matchMedia('(prefers-color-scheme: light)').matches
      );
    } catch (_err) {
      return false;
    }
  }

  var rawTheme = safeGet(THEME_KEY, 'theme');
  var themePref = rawTheme && VALID_THEMES[rawTheme] ? rawTheme : 'dark';
  var resolvedTheme =
    themePref === 'system' ? (prefersLight() ? 'light' : 'dark') : themePref;

  var rawPalette = safeGet(PALETTE_KEY, 'palette');
  var palette =
    rawPalette && VALID_PALETTES[rawPalette] ? rawPalette : 'atelier-clay';

  var rawDensity = safeGet(DENSITY_KEY, 'density');
  var density =
    rawDensity && VALID_DENSITIES[rawDensity] ? rawDensity : 'comfortable';

  var root = document.documentElement;
  if (root) {
    root.dataset.theme = resolvedTheme;
    root.dataset.palette = palette;
    root.dataset.density = density;
    if (resolvedTheme === 'dark') {
      root.classList.add('dark');
    } else {
      root.classList.remove('dark');
    }
  }

  var themeColorMeta = document.querySelector('meta[name="theme-color"]');
  if (themeColorMeta && THEME_COLORS[palette]) {
    themeColorMeta.setAttribute('content', THEME_COLORS[palette][resolvedTheme]);
  }
})();
