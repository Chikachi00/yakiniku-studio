import { useEffect, useLayoutEffect, useState } from 'react'

export type StudioTheme = 'light' | 'dark'

const THEME_KEY = 'yakiniku-theme'
const SIDEBAR_KEY = 'yakiniku-sidebar-collapsed'
const SPLIT_KEY = 'yakiniku-split-pct'

export function clampSplitPct(value: number): number {
  if (!Number.isFinite(value)) return 58
  return Math.min(72, Math.max(40, Math.round(value * 10) / 10))
}

export function useStudioPreferences() {
  const [theme, setTheme] = useState<StudioTheme>(() => {
    try {
      const saved = localStorage.getItem(THEME_KEY)
      return saved === 'light' ? 'light' : 'dark'
    } catch { return 'dark' }
  })
  const [sidebarCollapsed, setSidebarCollapsed] = useState<boolean>(() => {
    try { return localStorage.getItem(SIDEBAR_KEY) === '1' } catch { return false }
  })
  const [splitPct, setSplitPct] = useState<number>(() => {
    try {
      const stored = localStorage.getItem(SPLIT_KEY)
      return stored ? clampSplitPct(Number(stored)) : 58
    } catch { return 58 }
  })
  const [splitDragging, setSplitDragging] = useState(false)

  useLayoutEffect(() => {
    document.documentElement.dataset.theme = theme
    try { localStorage.setItem(THEME_KEY, theme) } catch { /* ignore */ }
  }, [theme])

  useEffect(() => {
    try { localStorage.setItem(SIDEBAR_KEY, sidebarCollapsed ? '1' : '0') } catch { /* ignore */ }
  }, [sidebarCollapsed])

  useEffect(() => {
    try { localStorage.setItem(SPLIT_KEY, String(clampSplitPct(splitPct))) } catch { /* ignore */ }
  }, [splitPct])

  return {
    theme,
    setTheme,
    toggleTheme: () => setTheme((cur) => cur === 'dark' ? 'light' : 'dark'),
    sidebarCollapsed,
    setSidebarCollapsed,
    toggleSidebar: () => setSidebarCollapsed((cur) => !cur),
    splitPct,
    setSplitPct,
    splitDragging,
    setSplitDragging,
  }
}
