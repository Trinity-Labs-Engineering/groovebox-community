import { defineConfig } from 'vitest/config';
import react from '@vitejs/plugin-react-swc';

const projectRoot = new URL('./', import.meta.url).pathname;
const waveformRoot = new URL('../../waveforms', import.meta.url).pathname;
const waveformEntry = new URL('../../waveforms/src/index.ts', import.meta.url).pathname;
const keyboardRoot = new URL('../../onscreen-keyboard', import.meta.url).pathname;
const keyboardEntry = new URL('../../onscreen-keyboard/src/index.ts', import.meta.url).pathname;
const houstonFontRoot = new URL('../../houston/ui/src/assets/fonts', import.meta.url).pathname;

export default defineConfig({
  base: './',
  plugins: [react()],
  resolve: {
    alias: {
      '@artemis-os/waveforms': waveformEntry,
      '@artemis-os/on-screen-keyboard': keyboardEntry,
    },
    dedupe: ['react', 'react-dom'],
  },
  server: {
    fs: {
      // Groovebox deliberately shares the platform font source with Houston.
      allow: [
        projectRoot,
        houstonFontRoot,
        waveformRoot,
        keyboardRoot,
      ],
    },
  },
  build: {
    outDir: 'dist',
    target: 'esnext',
  },
  test: {
    environment: 'jsdom',
  },
});
