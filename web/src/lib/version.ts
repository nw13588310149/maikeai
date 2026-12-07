/** 新版本检测：构建时写入 __APP_VERSION__，运行时定期拉 /version.json 比较。 */
declare const __APP_VERSION__: string

export const APP_VERSION: string = typeof __APP_VERSION__ !== 'undefined' ? __APP_VERSION__ : 'dev'

export async function fetchLatestVersion(): Promise<string | null> {
  try {
    const res = await fetch(`/version.json?t=${Date.now()}`, { cache: 'no-store' })
    if (!res.ok) return null
    const data = await res.json()
    return typeof data.version === 'string' ? data.version : null
  } catch {
    return null
  }
}

export function watchVersion(onNew: (v: string) => void): () => void {
  if (APP_VERSION === 'dev' || import.meta.env.DEV) return () => {}
  let stopped = false
  const check = async () => {
    const v = await fetchLatestVersion()
    if (!stopped && v && v !== APP_VERSION) onNew(v)
  }
  const timer = window.setInterval(check, 5 * 60 * 1000)
  const onVis = () => { if (document.visibilityState === 'visible') check() }
  document.addEventListener('visibilitychange', onVis)
  check()
  return () => {
    stopped = true
    window.clearInterval(timer)
    document.removeEventListener('visibilitychange', onVis)
  }
}

export function hardReload() {
  const url = new URL(window.location.href)
  url.searchParams.set('_v', String(Date.now()))
  window.location.replace(url.toString())
}
