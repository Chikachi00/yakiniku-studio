import { useEffect, useState } from 'react'
import { Check, KeyRound, Plug, Save, Trash2, X } from 'lucide-react'
import { StudioSelect } from './components/StudioSelect'
import { studioConfirm } from './StudioModal'

export type LlmPublicConfig = {
  configured: boolean
  provider: 'openai' | 'gemini'
  base_url: string
  model: string
  api_key_hint: string
  timeout_s: number
}

const PRESETS: { id: string; label: string; provider: 'openai' | 'gemini'; base_url: string; model: string }[] = [
  { id: 'deepseek', label: 'DeepSeek', provider: 'openai', base_url: 'https://api.deepseek.com/v1', model: 'deepseek-chat' },
  { id: 'openai', label: 'OpenAI', provider: 'openai', base_url: 'https://api.openai.com/v1', model: 'gpt-4o-mini' },
  { id: 'dashscope', label: '通义千问', provider: 'openai', base_url: 'https://dashscope.aliyuncs.com/compatible-mode/v1', model: 'qwen-plus' },
  { id: 'gemini', label: 'Google Gemini', provider: 'gemini', base_url: 'https://generativelanguage.googleapis.com', model: 'gemini-2.5-flash' },
]

async function reqJson<T>(url: string, method = 'GET', body?: object): Promise<T> {
  const res = await fetch(url, {
    method,
    headers: body ? { 'Content-Type': 'application/json' } : undefined,
    body: body ? JSON.stringify(body) : undefined,
  })
  if (!res.ok) {
    const data = await res.json().catch(() => ({}))
    throw new Error(typeof data.detail === 'string' ? data.detail : '请求失败，请检查配置后重试。')
  }
  return res.json() as Promise<T>
}

export function LlmSettingsDrawer({
  onClose,
  onChanged,
}: {
  onClose: () => void
  onChanged: (cfg: LlmPublicConfig) => void
}) {
  const [config, setConfig] = useState<LlmPublicConfig>()
  const [provider, setProvider] = useState<'openai' | 'gemini'>('openai')
  const [baseUrl, setBaseUrl] = useState('https://api.deepseek.com/v1')
  const [model, setModel] = useState('deepseek-chat')
  const [apiKey, setApiKey] = useState('')
  const [timeoutS, setTimeoutS] = useState(60)
  const [busy, setBusy] = useState(false)
  const [status, setStatus] = useState('')
  const [error, setError] = useState('')

  useEffect(() => {
    let active = true
    void reqJson<LlmPublicConfig>('/api/llm-config')
      .then((data) => {
        if (!active) return
        setConfig(data)
        setProvider(data.provider)
        setBaseUrl(data.base_url)
        setModel(data.model)
        setTimeoutS(data.timeout_s || 60)
      })
      .catch((e) => { if (active) setError((e as Error).message) })
    return () => { active = false }
  }, [])

  function applyPreset(preset: typeof PRESETS[number]) {
    setProvider(preset.provider)
    setBaseUrl(preset.base_url)
    setModel(preset.model)
    setStatus('')
    setError('')
  }

  async function save() {
    setBusy(true)
    setError('')
    setStatus('')
    try {
      const saved = await reqJson<LlmPublicConfig>('/api/llm-config', 'PUT', {
        provider, base_url: baseUrl.trim(), model: model.trim(), api_key: apiKey.trim(), timeout_s: timeoutS,
      })
      setConfig(saved)
      setApiKey('')
      onChanged(saved)
      setStatus(`已保存在线翻译配置（${saved.model}）`)
    } catch (e) { setError((e as Error).message) }
    finally { setBusy(false) }
  }

  async function test() {
    setBusy(true)
    setError('')
    setStatus('')
    try {
      const res = await reqJson<{ ok: boolean; model: string; latency_ms: number }>('/api/llm-config/test', 'POST', {
        provider, base_url: baseUrl.trim(), model: model.trim(), api_key: apiKey.trim(), timeout_s: timeoutS,
      })
      setStatus(`连接成功：${res.model}（耗时 ${res.latency_ms} ms）`)
    } catch (e) { setError((e as Error).message) }
    finally { setBusy(false) }
  }

  async function clear() {
    const ok = await studioConfirm({
      title: '清除模型 API 配置',
      message: '确定清除已保存的模型 API Key 与配置吗？',
      confirmLabel: '确认清除',
      danger: true,
    })
    if (!ok) return
    setBusy(true)
    setError('')
    setStatus('')
    try {
      const cleared = await reqJson<LlmPublicConfig>('/api/llm-config', 'DELETE')
      setConfig(cleared)
      setApiKey('')
      onChanged(cleared)
      setStatus('已清除在线模型配置')
    } catch (e) { setError((e as Error).message) }
    finally { setBusy(false) }
  }

  return <section className="utility-drawer" aria-label="在线模型 API 配置">
    <div className="utility-drawer-head">
      <h2><KeyRound size={17}/> 可选在线大模型 API（自带 API Key）</h2>
      <div className="utility-drawer-actions">
        {config?.configured && <span className="manga-pill ok"><Check size={12}/> 已配置 · {config.model}</span>}
        <button type="button" className="icon" aria-label="关闭模型 API 配置" onClick={onClose}><X size={16}/></button>
      </div>
    </div>
    <p className="utility-drawer-sub">
      默认全离线运行使用本地 HY-MT 1.8B；如需用在线大模型做带上下文的字幕翻译/润色或漫画单框重译，可在此配置 OpenAI 兼容接口或 Gemini API。密钥仅保存在本机 <code>data/cache/llm-api.json</code>（Git 已忽略）。
    </p>

    <div className="llm-preset-row" role="group" aria-label="常用接口预设">
      <span>快捷预设：</span>
      {PRESETS.map((preset) => (
        <button key={preset.id} type="button" className="mini" disabled={busy} onClick={() => applyPreset(preset)}>
          {preset.label}
        </button>
      ))}
    </div>

    <div className="llm-form-grid">
      <div className="manga-field studio-field-group">
        <span className="studio-field-label">接口协议</span>
        <StudioSelect
          ariaLabel="接口协议"
          value={provider}
          disabled={busy}
          options={[
            { value: 'openai', label: 'OpenAI 兼容（/chat/completions）' },
            { value: 'gemini', label: 'Google Gemini（generateContent）' },
          ]}
          onChange={(val) => setProvider(val as 'openai' | 'gemini')}
        />
      </div>
      <label className="manga-field">
        <span>Base URL</span>
        <input value={baseUrl} disabled={busy} placeholder="https://api.deepseek.com/v1"
          onChange={(e) => setBaseUrl(e.target.value)}/>
      </label>
      <label className="manga-field">
        <span>模型名称</span>
        <input value={model} disabled={busy} placeholder="deepseek-chat / gpt-4o-mini / gemini-2.5-flash"
          onChange={(e) => setModel(e.target.value)}/>
      </label>
      <label className="manga-field">
        <span>API Key</span>
        <input type="password" value={apiKey} disabled={busy}
          placeholder={config?.configured ? `已保存 ${config.api_key_hint}（留空保持不变）` : '输入你的 API Key'}
          onChange={(e) => setApiKey(e.target.value)}/>
      </label>
      <label className="manga-field">
        <span>单批超时（秒）</span>
        <input type="number" min={5} max={180} value={timeoutS} disabled={busy}
          onChange={(e) => setTimeoutS(Math.max(5, Math.min(180, Number(e.target.value) || 60)))}/>
      </label>
    </div>

    <div className="llm-actions">
      <button type="button" className="secondary" disabled={busy || !model.trim()} onClick={() => void test()}>
        <Plug size={14}/> 测试连接
      </button>
      <button type="button" className="primary" disabled={busy || !model.trim() || (!apiKey.trim() && !config?.configured)} onClick={() => void save()}>
        <Save size={14}/> 保存配置
      </button>
      {config?.configured && (
        <button type="button" className="mini danger-btn" disabled={busy} onClick={() => void clear()}>
          <Trash2 size={13}/> 清除配置
        </button>
      )}
      {status && <span className="manga-status" role="status">{status}</span>}
      {error && <span className="form-error" role="alert">{error}</span>}
    </div>
  </section>
}
