import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// In development the API is proxied, so the browser sees one origin and CORS is not needed.
export default defineConfig({
  plugins: [react()],
  server: {
    proxy: { '/api': { target: process.env.VITE_PROXY_TARGET || 'http://localhost:8000', changeOrigin: true } },
  },
})
