import { useEffect, useState } from 'react'
import { Check, Copy, Cpu, Plug, RefreshCw } from 'lucide-react'
import { getEngineConfig, isHostedOrigin, resolveApiUrl, saveEngineConfig } from '../engineConfig'

export interface EngineHealth {
  ok: boolean
  version?: string
  token_valid?: boolean
  cuda_ready?: boolean
}

export type EngineDisconnectReason = 'none' | 'offline' | 'unauthorized'

export function isLikelyNetworkError(err: unknown): boolean {
  if (!(err instanceof Error)) return false
  const msg = err.message.toLowerCase()
  return err.name === 'TypeError'
    || msg.includes('failed to fetch')
    || msg.includes('networkerror')
    || msg.includes('load failed')
    || msg.includes('fetch')
}

export function EngineConnectPanel({
  reason = 'none',
  onConnected,
}: {
  readonly reason?: EngineDisconnectReason
  readonly onConnected: () => void
}) {
  const initial = getEngineConfig()
  const hosted = isHostedOrigin()
  const [baseUrl, setBaseUrl] = useState(initial.baseUrl || (hosted ? 'http://127.0.0.1:8765' : ''))
  const [token, setToken] = useState(initial.token)
  const [localToken, setLocalToken] = useState('')
  const [copied, setCopied] = useState(false)
  const [cmdCopied, setCmdCopied] = useState(false)
  const [testing, setTesting] = useState(false)
  const [health, setHealth] = useState<EngineHealth | null>(null)
  const [error, setError] = useState('')

  useEffect(() => {
    if (hosted) return
    void fetch('/api/engine-token')
      .then((res) => (res.ok ? res.json() : null))
      .then((data: { token?: string } | null) => {
        if (data?.token) setLocalToken(data.token)
      })
      .catch(() => {})
  }, [hosted])

  async function testAndSave() {
    setTesting(true)
    setError('')
    setHealth(null)
    try {
      const targetBase = hosted ? (baseUrl.trim() || 'http://127.0.0.1:8765') : baseUrl.trim()
      const url = resolveApiUrl('/api/health', targetBase, token, false)
      const headers: Record<string, string> = {}
      if (token.trim()) headers['X-Studio-Token'] = token.trim()
      const res = await fetch(url, { headers })
      if (!res.ok) throw new Error(`引擎返回状态 ${res.status}`)
      const data = await res.json() as EngineHealth
      if (!data.ok) throw new Error('目标服务不是烤肉工坊本机引擎。')
      if (targetBase && !data.token_valid) {
        throw new Error('已连上本机引擎，但配对码无效。请核对终端显示的配对码。')
      }
      saveEngineConfig({ baseUrl: targetBase, token })
      setHealth(data)
      onConnected()
    } catch (e) {
      if (isLikelyNetworkError(e)) {
        setError('无法连接到本机 GPU 引擎（127.0.0.1:8765）。请先确认电脑已运行 .\\start-companion.ps1，并在浏览器顶部允许「本地网络访问」权限。')
      } else {
        setError(e instanceof Error ? e.message : '无法连接到本机 GPU 引擎，请确认已运行 .\\start-companion.ps1。')
      }
    } finally {
      setTesting(false)
    }
  }

  return <div className="engine-connect-panel">
    {hosted && reason === 'offline' && <p className="engine-status-hint" role="status">
      <Cpu size={14}/> 尚未检测到运行中的本机 GPU 引擎（127.0.0.1:8765）。请先按下方两步在电脑启动伴侣脚本后再连接。
    </p>}
    {hosted && reason === 'unauthorized' && <p className="engine-status-hint ok" role="status">
      <Plug size={14}/> 已检测到本机 GPU 引擎！粘贴终端打印的 24 位配对码即可解锁工程库。
    </p>}
    <p className="episode-editor-note">
      {hosted
        ? '当前正在使用在线版界面。连接你自己电脑上的「烤肉工坊本机 GPU 引擎」后，所有转写、翻译、硬压与漫画嵌字均 100% 跑在你自己的显卡与本地硬盘上，不上传大视频。'
        : '当前已直连本机同源服务（127.0.0.1:8765）。如果你将前端部署到了 Cloudflare Pages / GitHub Pages，可复制下方配对码在在线网页中连接本机 GPU。'}
    </p>

    {!hosted && localToken && <div className="engine-token-card">
      <div>
        <small>本机 GPU 引擎配对码（用于在线网页连接）</small>
        <code>{localToken}</code>
      </div>
      <button type="button" className="mini" onClick={() => {
        void navigator.clipboard?.writeText(localToken)
        setCopied(true)
        window.setTimeout(() => setCopied(false), 1600)
      }}>{copied ? <><Check size={12}/> 已复制</> : <><Copy size={12}/> 复制</>}</button>
    </div>}

    <div className="engine-form">
      <label className="manga-field">
        <span>本机 GPU 引擎地址</span>
        <input
          type="text"
          value={baseUrl}
          placeholder="http://127.0.0.1:8765（同源模式留空即可）"
          onChange={(e) => setBaseUrl(e.target.value)}
        />
      </label>
      <label className="manga-field">
        <span>安全配对码（X-Studio-Token）</span>
        <input
          type="password"
          value={token}
          placeholder="启动 .\\start-companion.ps1 后终端显示的配对码"
          onChange={(e) => setToken(e.target.value)}
        />
      </label>
    </div>

    <div className="engine-guide-box">
      <div className="engine-guide-head">
        <strong>两步启动你的本机 GPU 引擎：</strong>
        <button type="button" className="mini" onClick={() => {
          void navigator.clipboard?.writeText('.\\start-companion.ps1')
          setCmdCopied(true)
          window.setTimeout(() => setCmdCopied(false), 1600)
        }}>{cmdCopied ? <><Check size={12}/> 已复制命令</> : <><Copy size={12}/> 复制启动命令</>}</button>
      </div>
      <ol>
        <li>在本地项目目录的 PowerShell 中运行 <code>.\start-companion.ps1</code></li>
        <li>将终端打印的 <strong>引擎地址</strong> 与 <strong>配对码</strong> 填入上方并点击「连接并保存」</li>
      </ol>
    </div>

    {error && <p className="form-error" role="alert">{error}</p>}
    {health && <p className="engine-ok-banner" role="status">
      <Cpu size={14}/> 已连接本机引擎 v{health.version || '3.2'}{health.cuda_ready ? ' · CUDA GPU 就绪' : ' · 本机算力就绪'}
    </p>}

    <div className="episode-editor-actions">
      {hosted && <button type="button" className="secondary" onClick={() => setBaseUrl('http://127.0.0.1:8765')}>
        填入默认本机地址
      </button>}
      <button type="button" className="primary" disabled={testing} onClick={() => void testAndSave()}>
        {testing ? <><RefreshCw size={14}/> 正在检测…</> : <><Plug size={14}/> 连接并保存</>}
      </button>
    </div>
  </div>
}
