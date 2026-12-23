/// <reference types="vitest/config" />
import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

export default defineConfig({
  plugins: [react()],
  test: {
    environment: 'jsdom',
    globals: true,
    setupFiles: './src/test/setup.ts',
    css: false,
  },
  build: {
    rollupOptions: {
      output: {
        manualChunks(id) {
          if (!id.includes('node_modules')) return undefined;
          if (id.includes('@base-ui') || id.includes('@floating-ui')) {
            return 'vendor-ui';
          }
          if (id.includes('/katex/') || id.includes('\\katex\\')) {
            return 'vendor-katex';
          }
          if (
            id.includes('/lucide-react/') ||
            id.includes('\\lucide-react\\')
          ) {
            return 'vendor-lucide';
          }
          if (
            id.includes('/react-markdown/') ||
            id.includes('\\react-markdown\\') ||
            id.includes('/remark-') ||
            id.includes('\\remark-') ||
            id.includes('/rehype-') ||
            id.includes('\\rehype-') ||
            id.includes('/unified/') ||
            id.includes('\\unified\\') ||
            id.includes('/mdast-') ||
            id.includes('\\mdast-') ||
            id.includes('/hast-') ||
            id.includes('\\hast-') ||
            id.includes('/micromark') ||
            id.includes('\\micromark')
          ) {
            return 'vendor-markdown';
          }
          return undefined;
        },
      },
    },
  },
  server: {
    port: 5173,
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:8080',
        changeOrigin: true,
      },
    },
  },
});
