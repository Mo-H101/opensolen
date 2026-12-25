import React from 'react';
import { BRAND } from '../config/brand';

export type LogoPaletteOverride =
  | 'auto'
  | 'solar-gold'
  | 'emerald-pine'
  | 'atelier-clay'
  | 'doomsday-parchment';

export interface OpenSolenLogoProps {
  size?: number;
  variant?: 'color' | 'mono-light' | 'mono-dark';
  palette?: LogoPaletteOverride;
  surface?: 'dark' | 'light';
  isThinking?: boolean;
  className?: string;
  idPrefix?: string;
}

/**
 * Interlocking "S" Solenoid Loop paths (viewBox 0 0 64 64, 180-deg symmetrical).
 * Exported for consistent reuse in tests and favicon generation.
 */
export const SOLENOID_UPPER_ARC_PATH =
  'M 46 19 C 43 12 35 10 27 11.5 C 18.5 13 13.5 19.5 15 27 C 16.5 34 23.5 36.5 33 38.2';
export const SOLENOID_LOWER_ARC_PATH =
  'M 18 45 C 21 52 29 54 37 52.5 C 45.5 51 50.5 44.5 49 37 C 47.5 30 40.5 27.5 31 25.8';
export const SOLENOID_UPPER_HIGHLIGHT_PATH =
  'M 42.5 18.2 C 39.8 14.2 33.8 12.8 27.8 14 C 21.6 15.2 17.8 19.8 18.4 25.4';
export const SOLENOID_LOWER_HIGHLIGHT_PATH =
  'M 21.5 45.8 C 24.2 49.8 30.2 51.2 36.2 50 C 42.4 48.8 46.2 44.2 45.6 38.6';

interface ResolvedLogoPalette {
  arcStart: string;
  arcEnd: string;
  highlight: string;
  highlightOpacity: number;
  paletteKey: string;
}

function resolveLogoColors(
  variant: 'color' | 'mono-light' | 'mono-dark',
  palette: LogoPaletteOverride,
  surface: 'dark' | 'light'
): ResolvedLogoPalette {
  if (variant === 'mono-light') {
    return {
      arcStart: '#FFFFFF',
      arcEnd: '#E5E3DE',
      highlight: '#FFFFFF',
      highlightOpacity: 0.72,
      paletteKey: 'mono-light',
    };
  }
  if (variant === 'mono-dark') {
    return {
      arcStart: '#171513',
      arcEnd: '#2E2B28',
      highlight: '#524E49',
      highlightOpacity: 0.65,
      paletteKey: 'mono-dark',
    };
  }

  if (palette === 'solar-gold' || palette === 'atelier-clay') {
    if (surface === 'light') {
      return {
        arcStart: '#9E462C',
        arcEnd: '#D97757',
        highlight: '#F5C3A6',
        highlightOpacity: 0.8,
        paletteKey: 'atelier-clay',
      };
    }
    return {
      arcStart: '#C86446',
      arcEnd: '#E88D6B',
      highlight: '#FDE4C8',
      highlightOpacity: 0.88,
      paletteKey: 'atelier-clay',
    };
  }

  if (palette === 'emerald-pine' || palette === 'doomsday-parchment') {
    if (surface === 'light') {
      return {
        arcStart: '#0E5A42',
        arcEnd: '#10B981',
        highlight: '#6EE7B7',
        highlightOpacity: 0.82,
        paletteKey: 'emerald-pine',
      };
    }
    return {
      arcStart: '#10B981',
      arcEnd: '#34D399',
      highlight: '#D1FAE5',
      highlightOpacity: 0.88,
      paletteKey: 'emerald-pine',
    };
  }

  // Default ('auto'): CSS-variable reactive to [data-palette][data-theme] in tokens.css
  return {
    arcStart: 'var(--logo-arc-start, #C86446)',
    arcEnd: 'var(--logo-arc-end, #E88D6B)',
    highlight: 'var(--logo-highlight, #FDE4C8)',
    highlightOpacity: 0.86,
    paletteKey: 'auto',
  };
}

export const OpenSolenLogo: React.FC<OpenSolenLogoProps> = ({
  size = 32,
  variant = 'color',
  palette = 'auto',
  surface = 'dark',
  isThinking = false,
  className = '',
  idPrefix = 'opensolen',
}) => {
  const uid = `${idPrefix}-${variant}-${palette}-${surface}-${size}`;
  const colors = resolveLogoColors(variant, palette, surface);

  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 64 64"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      data-logo-mark="solenoid-s"
      data-logo-palette={colors.paletteKey}
      className={`select-none transition-transform duration-500 ${
        isThinking ? 'opensolen-thinking-pulse' : ''
      } ${className}`}
      aria-label={`${BRAND.display_name} Logo`}
    >
      <defs>
        <linearGradient
          id={`${uid}-upper`}
          x1="14"
          y1="10"
          x2="48"
          y2="40"
          gradientUnits="userSpaceOnUse"
        >
          <stop offset="0%" stopColor={colors.arcStart} />
          <stop offset="100%" stopColor={colors.arcEnd} />
        </linearGradient>
        <linearGradient
          id={`${uid}-lower`}
          x1="50"
          y1="54"
          x2="16"
          y2="24"
          gradientUnits="userSpaceOnUse"
        >
          <stop offset="0%" stopColor={colors.arcStart} />
          <stop offset="100%" stopColor={colors.arcEnd} />
        </linearGradient>
      </defs>

      <path
        data-logo-part="upper-arc"
        d={SOLENOID_UPPER_ARC_PATH}
        stroke={`url(#${uid}-upper)`}
        strokeWidth="7.2"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
      <path
        data-logo-part="lower-arc"
        d={SOLENOID_LOWER_ARC_PATH}
        stroke={`url(#${uid}-lower)`}
        strokeWidth="7.2"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
      <path
        data-logo-part="upper-highlight"
        d={SOLENOID_UPPER_HIGHLIGHT_PATH}
        stroke={colors.highlight}
        strokeOpacity={colors.highlightOpacity}
        strokeWidth="1.8"
        strokeLinecap="round"
      />
      <path
        data-logo-part="lower-highlight"
        d={SOLENOID_LOWER_HIGHLIGHT_PATH}
        stroke={colors.highlight}
        strokeOpacity={colors.highlightOpacity}
        strokeWidth="1.8"
        strokeLinecap="round"
      />
    </svg>
  );
};
