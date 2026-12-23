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

  const getFills = () => {
    if (variant === 'mono-light') {
      return {
        primary: '#FFFFFF',
        secondary: 'rgba(255, 255, 255, 0.72)',
        accent: 'rgba(255, 255, 255, 0.42)',
        stroke: 'rgba(255, 255, 255, 0.9)',
        star: '#FFFFFF',
      };
    }
    if (variant === 'mono-dark') {
      return {
        primary: '#09090B',
        secondary: 'rgba(9, 9, 11, 0.72)',
        accent: 'rgba(9, 9, 11, 0.42)',
        stroke: 'rgba(9, 9, 11, 0.85)',
        star: '#09090B',
      };
    }
    return {
      primary: `url(#${uid}-grad-primary)`,
      secondary: `url(#${uid}-grad-secondary)`,
      accent: `url(#${uid}-grad-accent)`,
      stroke: `url(#${uid}-grad-stroke)`,
      star: '#E0F2FE',
    };
  };

  const fills = getFills();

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
        <linearGradient id={`${uid}-grad-primary`} x1="10" y1="8" x2="46" y2="56" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#38BDF8" />
          <stop offset="48%" stopColor="#3B82F6" />
          <stop offset="100%" stopColor="#6366F1" />
        </linearGradient>

        <linearGradient id={`${uid}-grad-secondary`} x1="54" y1="10" x2="26" y2="56" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#A855F7" />
          <stop offset="55%" stopColor="#6366F1" />
          <stop offset="100%" stopColor="#3B82F6" />
        </linearGradient>

        <linearGradient id={`${uid}-grad-accent`} x1="32" y1="18" x2="32" y2="58" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#38BDF8" stopOpacity="0.95" />
          <stop offset="50%" stopColor="#818CF8" stopOpacity="0.85" />
          <stop offset="100%" stopColor="#C084FC" stopOpacity="0.9" />
        </linearGradient>

        <linearGradient id={`${uid}-grad-stroke`} x1="12" y1="8" x2="52" y2="54" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#FFFFFF" stopOpacity="0.85" />
          <stop offset="50%" stopColor="#38BDF8" stopOpacity="0.4" />
          <stop offset="100%" stopColor="#A855F7" stopOpacity="0.15" />
        </linearGradient>
      </defs>

      <path
        d="M11.5 11.5C11.5 10.1 13.1 9.4 14.1 10.3C22.4 17.8 28.4 29.5 31.2 44.8C31.5 46.5 29.6 47.6 28.4 46.4C18.6 36.8 12.6 24.4 11.5 11.5Z"
        fill={fills.primary}
      />
      <path
        d="M52.5 11.5C52.5 10.1 50.9 9.4 49.9 10.3C41.8 17.6 35.9 28.9 32.9 43.8C32.6 45.2 34.1 46.2 35.3 45.4C44.9 38.6 51.2 26.2 52.5 11.5Z"
        fill={fills.secondary}
      />
      <path
        d="M21.2 41.8C24.8 45.2 28.5 48.2 32 54.6C35.5 48.2 39.2 45.2 42.8 41.8C39.1 44.1 35.6 45.6 32 46.2C28.4 45.6 24.9 44.1 21.2 41.8Z"
        fill={fills.accent}
      />
      <path
        d="M13.6 12.2C21.3 19.3 26.8 30.1 29.6 44.1"
        stroke={fills.stroke}
        strokeWidth="1.2"
        strokeLinecap="round"
        opacity="0.75"
      />
      <path
        d="M50.4 12.2C42.9 19.1 37.4 29.6 34.4 43.2"
        stroke={fills.stroke}
        strokeWidth="1.2"
        strokeLinecap="round"
        opacity="0.55"
      />
      <path
        d="M32 10.5L33.1 14.9L37.5 16L33.1 17.1L32 21.5L30.9 17.1L26.5 16L30.9 14.9L32 10.5Z"
        fill={fills.star}
      />
    </svg>
  );
};
