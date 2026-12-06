import { useCallback, useEffect, useLayoutEffect, useState } from 'react'

export type StudioTheme = 'light' | 'dark'

const THEME_MANUAL_KEY = 'yakiniku-theme-v2'
const SIDEBAR_KEY = 'yakiniku-sidebar-open-v3'
const SPLIT_KEY = 'yakiniku-split-pct'

export function clampSplitPct(value: number): number {
  if (!Number.isFinite(value)) return 58
  return Math.min(72, Math.max(40, Math.round(value * 10) / 10))
}

export function resolveInitialTheme(savedManual: string | null, prefersDark: boolean): StudioTheme {
  if (savedManual === 'light' || savedManual === 'dark') return savedManual
  return prefersDark ? 'dark' : 'light'
}

function detectSystemTheme(): StudioTheme {
  if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return 'light'
  try {
    return window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light'
  } catch {
    return 'light'
  }
}

export function useStudioPreferences() {
  const [manualTheme, setManualTheme] = useState<StudioTheme | null>(() => {
    try {
      const saved = localStorage.getItem(THEME_MANUAL_KEY)
      return saved === 'light' || saved === 'dark' ? saved : null
    } catch { return null }
  })
  const [systemTheme, setSystemTheme] = useState<StudioTheme>(() => detectSystemTheme())
  const theme: StudioTheme = resolveInitialTheme(manualTheme, systemTheme === 'dark')

  const [sidebarCollapsed, setSidebarCollapsed] = useState<boolean>(() => {
    try { return localStorage.getItem(SIDEBAR_KEY) !== '1' } catch { return true }
  })
  const [splitPct, setSplitPct] = useState<number>(() => {
    try {
      const stored = localStorage.getItem(SPLIT_KEY)
      return stored ? clampSplitPct(Number(stored)) : 58
    } catch { return 58 }
  })
  const [splitDragging, setSplitDragging] = useState(false)

  useEffect(() => {
    if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return
    const mq = window.matchMedia('(prefers-color-scheme: dark)')
    const onChange = (event: MediaQueryListEvent) => setSystemTheme(event.matches ? 'dark' : 'light')
    setSystemTheme(mq.matches ? 'dark' : 'light')
    mq.addEventListener?.('change', onChange)
    return () => mq.removeEventListener?.('change', onChange)
  }, [])

  useLayoutEffect(() => {
    document.documentElement.dataset.theme = theme
    const meta = document.querySelector<HTMLMetaElement>('meta[name="theme-color"]')
    if (meta) meta.content = theme === 'dark' ? '#0f1219' : '#f7f3eb'
  }, [theme])

  const setTheme = useCallback((next: StudioTheme | ((cur: StudioTheme) => StudioTheme)) => {
    setManualTheme((prevManual) => {
      const current = resolveInitialTheme(prevManual, detectSystemTheme() === 'dark')
      const resolved = typeof next === 'function' ? next(current) : next
      try { localStorage.setItem(THEME_MANUAL_KEY, resolved) } catch { /* ignore */ }
      return resolved
    })
  }, [])

  useEffect(() => {
    try { localStorage.setItem(SIDEBAR_KEY, sidebarCollapsed ? '0' : '1') } catch { /* ignore */ }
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
