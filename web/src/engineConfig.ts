export interface EngineConfig {
  readonly baseUrl: string
  readonly token: string
}

const URL_KEY = 'yakiniku-engine-url'
const TOKEN_KEY = 'yakiniku-engine-token'
const DEFAULT_LOCAL_ENGINE = 'http://127.0.0.1:8765'

export function normalizeEngineUrl(raw: string): string {
  const trimmed = raw.trim().replace(/\/+$/, '')
  if (!trimmed) return ''
  if (!/^https?:\/\//i.test(trimmed)) return `http://${trimmed}`
  return trimmed
}

export function resolveApiUrl(
  path: string,
  baseUrl: string,
  token = '',
  includeTokenQuery = false,
): string {
  if (!path.startsWith('/api/')) return path
  const normalizedBase = normalizeEngineUrl(baseUrl)
  const full = normalizedBase ? `${normalizedBase}${path}` : path
  if (!includeTokenQuery || !normalizedBase || !token.trim()) return full
  const sep = full.includes('?') ? '&' : '?'
  return `${full}${sep}token=${encodeURIComponent(token.trim())}`
}

export function isHostedOrigin(): boolean {
  if (typeof window === 'undefined') return false
  const host = window.location.hostname.toLowerCase()
  return host !== '127.0.0.1' && host !== 'localhost' && host !== ''
}

export function getEngineConfig(): EngineConfig {
  if (typeof window === 'undefined') return { baseUrl: '', token: '' }
  try {
    const savedUrl = localStorage.getItem(URL_KEY)
    const savedToken = localStorage.getItem(TOKEN_KEY) || ''
    if (savedUrl !== null) {
      return { baseUrl: normalizeEngineUrl(savedUrl), token: savedToken.trim() }
    }
    return {
      baseUrl: isHostedOrigin() ? DEFAULT_LOCAL_ENGINE : '',
      token: savedToken.trim(),
    }
  } catch {
    return { baseUrl: isHostedOrigin() ? DEFAULT_LOCAL_ENGINE : '', token: '' }
  }
}

export function saveEngineConfig(config: EngineConfig): EngineConfig {
  const clean: EngineConfig = {
    baseUrl: normalizeEngineUrl(config.baseUrl),
    token: config.token.trim(),
  }
  if (typeof window !== 'undefined') {
    try {
      localStorage.setItem(URL_KEY, clean.baseUrl)
      localStorage.setItem(TOKEN_KEY, clean.token)
    } catch { /* ignore */ }
  }
  return clean
}

export function mediaUrl(path: string): string {
  const cfg = getEngineConfig()
  return resolveApiUrl(path, cfg.baseUrl, cfg.token, true)
}

let fetchPatched = false

export function installEngineFetchInterceptor() {
  if (typeof window === 'undefined' || fetchPatched) return
  fetchPatched = true
  const nativeFetch = window.fetch.bind(window)
  window.fetch = (input: RequestInfo | URL, init?: RequestInit) => {
    const cfg = getEngineConfig()
    if (!cfg.baseUrl) return nativeFetch(input, init)
    const rawUrl = typeof input === 'string'
      ? input
      : input instanceof URL
        ? input.toString()
        : input.url
    if (!rawUrl.startsWith('/api/')) return nativeFetch(input, init)
    const targetUrl = resolveApiUrl(rawUrl, cfg.baseUrl, cfg.token, false)
    const headers = new Headers(
      init?.headers ?? (typeof input !== 'string' && !(input instanceof URL) ? input.headers : undefined),
    )
    if (cfg.token) headers.set('X-Studio-Token', cfg.token)
    return nativeFetch(targetUrl, { ...init, headers })
  }
}
