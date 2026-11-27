import { useEffect, useState } from 'react'
import { CheckCircle2, CircleAlert, Info, RefreshCw, ShieldCheck, X } from 'lucide-react'

type CheckItem = {
  id: string
  category: string
  label: string
  level: string
  status: 'ok' | 'warn' | 'fail' | 'info'
  detail: string
  fix: string
}

type DiagnosticsReport = {
  root: string
  summary: { ok: number; warn: number; fail: number; info: number }
  ready: {
    subtitle_web: boolean
    subtitle_offline_translate: boolean
    share_video: boolean
    manga: boolean
  }
  checks: CheckItem[]
}

const CATEGORY_TITLES: [string, string][] = [
  ['core', '基础运行环境'],
  ['deps', '依赖与前端构建'],
  ['models', '本地模型与语言包'],
  ['runtime', '硬件加速与字体'],
]

export function EnvDoctorPanel({ onClose }: { onClose: () => void }) {
  const [report, setReport] = useState<DiagnosticsReport>()
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')

  async function load() {
    setLoading(true)
    setError('')
    try {
      const response = await fetch('/api/diagnostics')
      if (!response.ok) throw new Error('无法读取环境自检结果。')
      setReport(await response.json() as DiagnosticsReport)
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => { void load() }, [])

  return <section className="utility-drawer" aria-label="本机环境自检">
    <div className="utility-drawer-head">
      <h2><ShieldCheck size={17}/> 本机环境自检（只读）</h2>
      <div className="utility-drawer-actions">
        <button type="button" className="mini" disabled={loading} onClick={() => void load()}>
          <RefreshCw size={13}/> {loading ? '检查中…' : '重新检查'}
        </button>
        <button type="button" className="icon" aria-label="关闭环境自检" onClick={onClose}><X size={17}/></button>
      </div>
    </div>
    {error && <p className="form-error" role="alert">{error}</p>}
    {!report && loading && <p className="episode-editor-note">正在检查 Python、FFmpeg、依赖与本地模型…</p>}
    {report && <>
      <div className="env-ready-grid">
        {([
          ['subtitle_web', '字幕工作台'],
          ['subtitle_offline_translate', '本地离线翻译'],
          ['share_video', '分享视频 MP4'],
          ['manga', '漫画汉化工作台'],
        ] as const).map(([key, label]) => <div key={key} className={`env-ready-card ${report.ready[key] ? 'ok' : 'pending'}`}>
          <strong>{label}</strong>
          <span>{report.ready[key] ? '已就绪' : '待补齐'}</span>
        </div>)}
      </div>
      <div className="env-check-groups">
        {CATEGORY_TITLES.map(([catKey, title]) => {
          const items = report.checks.filter((item) => item.category === catKey)
          if (!items.length) return null
          return <div key={catKey} className="env-check-group">
            <h3>{title}</h3>
            <ul>
              {items.map((item) => <li key={item.id} className={`env-item status-${item.status}`}>
                <div className="env-item-main">
                  {item.status === 'ok' ? <CheckCircle2 size={14}/> : item.status === 'info' ? <Info size={14}/> : <CircleAlert size={14}/>}
                  <strong>{item.label}</strong>
                  <span>{item.detail}</span>
                </div>
                {item.fix && (item.status === 'warn' || item.status === 'fail') && <small className="env-item-fix">建议：{item.fix}</small>}
              </li>)}
            </ul>
          </div>
        })}
      </div>
    </>}
  </section>
}
