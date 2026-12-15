import { resolve } from 'node:path';
import react from '@vitejs/plugin-react';
import { defineConfig } from 'vite';

// The dev server proxies /api to the FastAPI backend so the browser stays on one origin.
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    strictPort: true, // fail clearly instead of silently moving to another port
    proxy: {
      '/api': { target: process.env.VITE_BACKEND_URL ?? 'http://127.0.0.1:8000', changeOrigin: true },
    },
  },
  build: {
    chunkSizeWarningLimit: 1500,
    // redirect.html is the Microsoft sign-in return page (MSAL redirect bridge)
    rollupOptions: { input: { main: resolve(__dirname, 'index.html'), redirect: resolve(__dirname, 'redirect.html') } },
  },
});
