import { createContext, useCallback, useContext, useMemo, useState, type ReactNode } from 'react'

const KEY = 'mk_admin_theme'
const Ctx = createContext<{ dark: boolean; toggle: () => void }>({ dark: false, toggle: () => undefined })

export function ThemeProvider({ children }: { children: ReactNode }) {
  const [dark, setDark] = useState(() => {
    try { return localStorage.getItem(KEY) === 'dark' } catch { return false }
  })
  const toggle = useCallback(() => {
    setDark((d) => {
      const next = !d
      try { localStorage.setItem(KEY, next ? 'dark' : 'light') } catch { /* 隐私模式 */ }
      document.documentElement.classList.toggle('dark', next)
      return next
    })
  }, [])
  const value = useMemo(() => ({ dark, toggle }), [dark, toggle])
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>
}

export const useThemeMode = () => useContext(Ctx)
