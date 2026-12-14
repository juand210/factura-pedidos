import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// En desarrollo /api se redirige al backend, así no hace falta CORS.
// API_PROXY permite apuntar a otro backend (por defecto el del puerto 8000).
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      // changeOrigin: necesario si API_PROXY apunta a un backend https (p.ej. el de Vercel)
      '/api': { target: process.env.API_PROXY || 'http://127.0.0.1:8000', changeOrigin: true },
    },
  },
})
