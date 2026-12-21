import react from '@vitejs/plugin-react'
import tailwind from '@tailwindcss/vite'
import { defineConfig } from 'vitest/config'

export default defineConfig({
  plugins: [react(), tailwind()],
  server: {
    host: '127.0.0.1',
    port: 5173,
    strictPort: true,
    proxy: Object.fromEntries(['/api', '/health'].map((prefix) => [prefix, {
      target: process.env.YA_API_PROXY ?? 'http://127.0.0.1:8000',
      changeOrigin: true,
      ws: prefix === '/api',
    }])),
  },
  test: { environment: 'jsdom', include: ['src/**/*.test.tsx'] },
})
