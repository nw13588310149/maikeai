import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter } from 'react-router-dom'

import { App } from './App'
import { ApiError } from './lib/api'
import { AuthProvider } from './lib/auth'
import { captureSource } from './lib/track'
// 自托管字体（不走外网字体服务）：日历数字 Archivo（含宽度轴），粗黑标题 思源黑体（按字符区段切片，用到才加载）
import '@fontsource-variable/archivo/wdth.css'
import '@fontsource-variable/noto-sans-sc/wght.css'
import './styles/index.css'

const qc = new QueryClient({
  defaultOptions: {
    queries: {
      retry: (n, e) => !(e instanceof ApiError && e.status >= 400 && e.status < 500) && n < 2,
      refetchOnWindowFocus: true,
      staleTime: 10_000,
    },
  },
})

async function boot() {
  // 注册来源：第一次进站时记下 utm、来源网站和落地页（见 lib/track）
  captureSource()
  // 演示模式：接口由浏览器里的模拟数据应答（npm run dev:demo）。动态引入，正常打包不会带上演示代码
  if (import.meta.env.VITE_DEMO === '1') {
    const { installDemo } = await import('./demo/install')
    await installDemo()
  }
  createRoot(document.getElementById('root')!).render(
    <StrictMode>
      <QueryClientProvider client={qc}>
        <BrowserRouter>
          <AuthProvider>
            <App />
          </AuthProvider>
        </BrowserRouter>
      </QueryClientProvider>
    </StrictMode>,
  )
}

void boot()
