import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      '/api': { target: process.env.WATTWISE_API_URL || 'http://127.0.0.1:8001', changeOrigin: true },
    },
  },
  test: { environment: 'jsdom', setupFiles: './src/testSetup.js' },
  build: { rollupOptions: { output: { manualChunks(id) {
    if (!id.includes('node_modules')) return;
    if (id.includes('/recharts/') || id.includes('/d3-')) return 'charts';
    if (id.includes('/react-router')) return 'router';
    if (id.includes('/react/') || id.includes('/react-dom/') || id.includes('/scheduler/')) return 'react';
    if (id.includes('/axios/')) return 'http';
  } } } },
});
