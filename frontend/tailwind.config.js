/** @type {import('tailwindcss').Config} */
export default {
  darkMode: 'class',
  content: ['./index.html', './src/**/*.{js,ts,jsx,tsx}'],
  theme: {
    extend: {
      fontFamily: {
        sans: ['var(--font-sans)'],
        mono: ['var(--font-mono)'],
      },
      colors: {
        opensolen: {
          l0: 'var(--bg-l0)',
          l1: 'var(--bg-l1)',
          l2: 'var(--bg-l2)',
          l3: 'var(--bg-l3)',
          code: 'var(--bg-code)',
          'code-header': 'var(--bg-code-header)',
          'user-bubble': 'var(--user-bubble-bg)',
          'user-bubble-border': 'var(--user-bubble-border)',
          primary: 'var(--text-primary)',
          secondary: 'var(--text-secondary)',
          muted: 'var(--text-muted)',
          'border-subtle': 'var(--border-subtle)',
          'border-interactive': 'var(--border-interactive)',
          'accent-fill': 'var(--accent-fill)',
          'accent-fill-text': 'var(--accent-fill-text)',
          'accent-text': 'var(--accent-text)',
          'accent-tint': 'var(--accent-tint)',
          'focus-ring': 'var(--focus-ring)',
          success: 'var(--success)',
          warning: 'var(--warning)',
          danger: 'var(--danger)',
        },
      },
    },
  },
  plugins: [],
};
