import React from 'react';
import { BRAND } from '../config/brand';

export interface OpenSolenLogoProps {
  size?: number;
  variant?: 'color' | 'mono-light' | 'mono-dark';
  isThinking?: boolean;
  className?: string;
  idPrefix?: string;
}

export const OpenSolenLogo: React.FC<OpenSolenLogoProps> = ({
  size = 32,
  variant = 'color',
  isThinking = false,
  className = '',
  idPrefix = 'opensolen',
}) => {
  const uid = `${idPrefix}-${variant}-${size}`;

  const getColors = () => {
    if (variant === 'mono-light') {
      return {
        ray: '#FFFFFF',
        ring: 'rgba(255, 255, 255, 0.88)',
        core: '#FFFFFF',
      };
    }
    if (variant === 'mono-dark') {
      return {
        ray: '#171513',
        ring: 'rgba(23, 21, 19, 0.88)',
        core: '#171513',
      };
    }
    return {
      ray: `url(#${uid}-ray)`,
      ring: `url(#${uid}-ray)`,
      core: `url(#${uid}-core)`,
    };
  };

  const colors = getColors();

  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 64 64"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      className={`select-none transition-transform duration-500 ${
        isThinking ? 'opensolen-thinking-pulse' : ''
      } ${className}`}
      aria-label={`${BRAND.display_name} Logo`}
    >
      <defs>
        <linearGradient id={`${uid}-ray`} x1="12" y1="12" x2="52" y2="52" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#F2B880" />
          <stop offset="55%" stopColor="#D97757" />
          <stop offset="100%" stopColor="#B85A3A" />
        </linearGradient>
        <radialGradient id={`${uid}-core`} cx="32" cy="30" r="10" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#FDE4C8" />
          <stop offset="55%" stopColor="#F2B880" />
          <stop offset="100%" stopColor="#D97757" />
        </radialGradient>
      </defs>

      <g stroke={colors.ray} strokeWidth="3.4" strokeLinecap="round">
        <line x1="32" y1="7.5" x2="32" y2="14.5" />
        <line x1="32" y1="49.5" x2="32" y2="56.5" />
        <line x1="7.5" y1="32" x2="14.5" y2="32" />
        <line x1="49.5" y1="32" x2="56.5" y2="32" />
        <line x1="14.7" y1="14.7" x2="19.6" y2="19.6" />
        <line x1="44.4" y1="44.4" x2="49.3" y2="49.3" />
        <line x1="49.3" y1="14.7" x2="44.4" y2="19.6" />
        <line x1="19.6" y1="44.4" x2="14.7" y2="49.3" />
      </g>
      <circle cx="32" cy="32" r="13" stroke={colors.ring} strokeWidth="3.2" />
      <circle cx="32" cy="32" r="6.5" fill={colors.core} />
    </svg>
  );
};
