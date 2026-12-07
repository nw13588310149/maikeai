import { describe, expect, it } from 'vitest'

import { isChunkError } from './ErrorBoundary'

describe('分块文件加载失败的识别', () => {
  it('各浏览器取不到页面文件时的报错都算', () => {
    const messages = [
      'Failed to fetch dynamically imported module: https://app.maike.local/assets/Overview-BxK2a9.js',
      'error loading dynamically imported module: https://app.maike.local/assets/Overview-BxK2a9.js',
      'Importing a module script failed.',
      'Unable to preload CSS for /assets/Overview-D3f1.css',
      'Fetch error: 404 Not Found. Instantiating https://app.maike.local/assets/Overview-legacy-9fK1.js',
    ]
    for (const message of messages) expect(isChunkError(new TypeError(message)), message).toBe(true)
  })

  it('普通的程序错误不算，仍然可以重试', () => {
    expect(isChunkError(new TypeError("Cannot read properties of undefined (reading 'map')"))).toBe(false)
    expect(isChunkError(new Error('网络连接失败，请检查网络后重试'))).toBe(false)
    expect(isChunkError(null)).toBe(false)
    expect(isChunkError(undefined)).toBe(false)
    expect(isChunkError('boom')).toBe(false)
  })
})
