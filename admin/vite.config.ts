import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// 管理后台独立于商家控制台，部署在同域名的 /admin/ 下，共用 /api
export default defineConfig({
  base: '/admin/',
  plugins: [react()],
  resolve: { alias: { '@': '/src' } },
  server: {
    host: true,
    port: 5274,
    proxy: { '/api': { target: process.env.API_URL || 'http://127.0.0.1:8100', changeOrigin: true } },
  },
  build: {
    target: 'es2020',
    sourcemap: false,
    chunkSizeWarningLimit: 2000,
  },
})
