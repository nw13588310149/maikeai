/** 运行环境识别：微信 / 支付宝内置浏览器、iOS / 安卓、是否从桌面图标打开。 */
const ua = typeof navigator !== 'undefined' ? navigator.userAgent : ''
const lower = ua.toLowerCase()

export const env = {
  wechat: /micromessenger/.test(lower),
  alipay: /alipayclient/.test(lower),
  qq: /\bqq\//.test(lower) && !/micromessenger/.test(lower),
  ios: /iphone|ipad|ipod/.test(lower) || (lower.includes('macintosh') && typeof document !== 'undefined' && 'ontouchend' in document),
  android: /android/.test(lower),
  harmony: /harmonyos|openharmony/.test(lower),
  mobile: /iphone|ipad|ipod|android|mobile|harmonyos/.test(lower),
  standalone: typeof window !== 'undefined' && (window.matchMedia?.('(display-mode: standalone)').matches ||
    (navigator as unknown as { standalone?: boolean }).standalone === true),
}

export function inAppBrowser(): boolean {
  return env.wechat || env.alipay || env.qq
}

export function iosVersion(): number {
  const m = ua.match(/OS (\d+)_/)
  return m ? Number(m[1]) : 0
}

export function setThemeColor(color = '#ffffff') {
  document.querySelectorAll('meta[name="theme-color"]').forEach((m) => m.setAttribute('content', color))
}
