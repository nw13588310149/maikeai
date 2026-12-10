import legacy from '@vitejs/plugin-legacy'
import react from '@vitejs/plugin-react'
import { defineConfig, type Plugin } from 'vite'

import { seoPages } from './seo.plugin'

const VERSION = process.env.APP_VERSION || new Date().toISOString().replace(/[-:T]/g, '').slice(0, 12)

/** 构建时输出 version.json，前端轮询它判断是否有新版本。 */
function versionFile(): Plugin {
  return {
    name: 'version-file',
    apply: 'build',
    generateBundle() {
      this.emitFile({ type: 'asset', fileName: 'version.json', source: JSON.stringify({ version: VERSION }) })
    },
  }
}

export default defineConfig({
  define: { __APP_VERSION__: JSON.stringify(VERSION) },
  plugins: [
    react(),
    ...(!process.env.VITEST
      ? [legacy({ targets: ['iOS >= 13', 'Android >= 7', 'Chrome >= 64', 'Safari >= 13'], modernPolyfills: true })]
      : []),
    versionFile(),
    seoPages(),
  ],
  resolve: { alias: { '@': '/src' } },
  server: {
    host: true,
    port: 5273,
    proxy: { '/api': { target: process.env.API_URL || 'http://127.0.0.1:8100', changeOrigin: true } },
  },
  build: { target: 'es2017', cssTarget: ['safari13', 'chrome64'], sourcemap: false, chunkSizeWarningLimit: 900 },
  test: {
    environment: 'node',
    pool: 'forks',
    fileParallelism: false,
    poolOptions: { forks: { singleFork: true } },
  },
} as never)
