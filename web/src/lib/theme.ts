import { useEffect, useState } from 'react'

import { setThemeColor } from './env'

export type ThemePref = 'light' | 'system'

export function useTheme() {
  const [pref, setPref] = useState<ThemePref>('light')
  useEffect(() => {
    document.documentElement.classList.remove('dark')
    setThemeColor('#ffffff')
  }, [pref])
  return [pref, setPref] as const
}
