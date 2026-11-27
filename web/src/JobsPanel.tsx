import { useEffect, useState } from 'react'
import { Activity, Copy, Play, RefreshCw, Terminal, X } from 'lucide-react'

export type JobLogEntry = {
  at: string
  step: number
  level: 'info' | 'warn' | 'error'
  message: string
}

export type JobDiagnostic = {
  id: string
  kind: 'subtitle' | 'manga'
  project: string
  name: string
  state: 'running' | 'done' | 'error' | 'interrupted'
  label: string
  step: number
  completed: number
  total: number
  available: boolean
  error: string
  error_tail: string[]
  logs: JobLogEntry[]
  updated_ns: number
}

const STATE_LABEL: Record<JobDiagnostic['state'], string> = {
  running: '运行中',
  done: '已完成',
  interrupted: '已中断',
  error: '失败',
}

export function JobsPanel({
  onClose,
  onOpenProject,
  onRetrySubtitle,
}: {
  onClose: () => void
  onOpenProject: (kind: 'subtitle' | 'manga', projectId: string) => void
  onRetrySubtitle?: (jobId: string) => void
}) {
  const [items, setItems] = useState<JobDiagnostic[]>([])
  const [expanded, setExpanded] = useState<string>('')
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [copiedId, setCopiedId] = useState('')

  async function load(silent = false) {
    if (!silent) setLoading(true)
    setError('')
    try {
      const response = await fetch('/api/jobs')
      if (!response.ok) throw new Error('无法读取后台任务队列。')
      const data = await response.json() as { jobs: JobDiagnostic[] }
      setItems(data.jobs)
      setExpanded((current) => current || data.jobs.find((j) => j.state === 'error' || j.state === 'running')?.id || data.jobs[0]?.id || '')
    } catch (err) {
      setError((err as Error).message)
    } finally {
      if (!silent) setLoading(false)
    }
  }

  useEffect(() => {
    void load()
    const timer = window.setInterval(() => { void load(true) }, 3000)
    return () => window.clearInterval(timer)
  }, [])

  async function copyDiagnostics(item: JobDiagnostic) {
    const lines = [
      `[${item.kind}] ${item.name} (${item.id}) - ${item.state}: ${item.label}`,
      item.error ? `Error: ${item.error}` : '',
      ...item.logs.map((log) => `${log.at} [${log.level}] (step ${log.step}) ${log.message}`),
      ...(item.error_tail.length ? ['--- stderr tail ---', ...item.error_tail] : []),
    ].filter(Boolean).join('\n')
    try {
      await navigator.clipboard.writeText(lines)
      setCopiedId(item.id)
      window.setTimeout(() => setCopiedId((cur) => cur === item.id ? '' : cur), 1800)
    } catch {
      setError('浏览器未能复制诊断信息，请手动选中复制。')
    }
  }

  return <section className="utility-drawer" aria-label="后台任务与诊断日志">
    <div className="utility-drawer-head">
      <h2><Activity size={17}/> 后台任务队列与诊断日志</h2>
      <div className="utility-drawer-actions">
        <button type="button" className="mini" onClick={() => void load()}><RefreshCw size={13}/> 刷新</button>
        <button type="button" className="icon" aria-label="关闭任务面板" onClick={onClose}><X size={17}/></button>
      </div>
    </div>
    {error && <p className="form-error" role="alert">{error}</p>}
    {loading && !items.length && <p className="episode-editor-note">正在读取任务记录…</p>}
    {!loading && !items.length && <p className="episode-editor-note">暂无后台处理任务记录。</p>}
    <div className="jobs-diag-list">
      {items.map((item) => {
        const isOpen = expanded === item.id
        return <article key={`${item.kind}-${item.id}`} className={`jobs-diag-card state-${item.state}`}>
          <div className="jobs-diag-top">
            <div className="jobs-diag-title">
              <span className={`manga-pill ${item.state === 'done' ? 'ok' : item.state === 'error' ? 'err' : item.state === 'interrupted' ? 'warn' : ''}`}>
                {item.kind === 'manga' ? '漫画' : '字幕'} · {STATE_LABEL[item.state]}
              </span>
              <strong>{item.name}</strong>
              <span className="jobs-diag-label">{item.label}</span>
            </div>
            <div className="jobs-diag-actions">
              <span className="jobs-diag-step">{item.completed}/{item.total}</span>
              {item.kind === 'subtitle' && (item.state === 'error' || item.state === 'interrupted') && onRetrySubtitle && (
                <button type="button" className="mini" onClick={() => onRetrySubtitle(item.id)}><Play size={12}/> 继续处理</button>
              )}
              {item.available && (
                <button type="button" className="mini" onClick={() => onOpenProject(item.kind, item.project)}>打开工程</button>
              )}
              <button type="button" className="mini" aria-expanded={isOpen} onClick={() => setExpanded(isOpen ? '' : item.id)}>
                <Terminal size={12}/> {isOpen ? '收起日志' : '诊断日志'}
              </button>
            </div>
          </div>
          {item.state === 'running' && <progress value={item.completed} max={Math.max(1, item.total)} className="jobs-diag-progress"/>}
          {item.error && <p className="jobs-diag-error">{item.error}</p>}
          {isOpen && <div className="jobs-diag-body">
            <div className="jobs-diag-log-head">
              <span>阶段日志（{item.logs.length} 条）</span>
              <button type="button" className="mini" onClick={() => void copyDiagnostics(item)}>
                <Copy size={12}/> {copiedId === item.id ? '已复制' : '复制诊断信息'}
              </button>
            </div>
            {item.logs.length > 0 ? <ul className="jobs-diag-logs">
              {item.logs.map((entry, idx) => <li key={idx} className={`log-${entry.level}`}>
                <time>{entry.at.replace('T', ' ').replace('+00:00', 'Z')}</time>
                <span>{entry.message}</span>
              </li>)}
            </ul> : <p className="episode-editor-note">该历史任务无详细阶段日志。</p>}
            {item.error_tail.length > 0 && <pre className="jobs-diag-tail">{item.error_tail.join('\n')}</pre>}
          </div>}
        </article>
      })}
    </div>
  </section>
}
