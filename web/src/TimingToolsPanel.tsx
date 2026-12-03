import { useEffect, useState } from 'react'
import { Film, X } from 'lucide-react'
import { StudioSelect } from './components/StudioSelect'

export interface MediaOption {
  id: string
  name: string
  audio_only: boolean
}

export interface TimingToolsPanelProps {
  readonly cueCount: number
  readonly hasSelectedCue: boolean
  readonly currentMediaId: string | null
  readonly videos: MediaOption[]
  readonly busy: boolean
  readonly formatTitle: (name: string) => string
  readonly onShiftTiming: (offsetMs: number, scope: 'all' | 'from-current') => Promise<boolean>
  readonly onRebindMedia: (mediaId: string) => Promise<void>
  readonly onClose: () => void
}

export function TimingToolsPanel({
  cueCount,
  hasSelectedCue,
  currentMediaId,
  videos,
  busy,
  formatTitle,
  onShiftTiming,
  onRebindMedia,
  onClose,
}: TimingToolsPanelProps) {
  const [shiftSeconds, setShiftSeconds] = useState('0')
  const [shiftScope, setShiftScope] = useState<'all' | 'from-current'>('all')
  const [rebindMediaId, setRebindMediaId] = useState(currentMediaId || '')

  useEffect(() => {
    setRebindMediaId(currentMediaId || '')
  }, [currentMediaId])

  async function applyShift() {
    const offsetMs = Math.round((Number(shiftSeconds) || 0) * 1000)
    if (!offsetMs) return
    const ok = await onShiftTiming(offsetMs, shiftScope)
    if (ok) setShiftSeconds('0')
  }

  return <section className="series-glossary timing-tools-panel" aria-label="时间轴平移与换绑原片">
    <div className="panel-head inline-panel-head">
      <h2 className="inline-panel-title">
        <Film size={16}/> 时间轴整体平移 &amp; 重新绑定高清原片
      </h2>
      <button type="button" className="icon" aria-label="关闭调轴与换源面板" onClick={onClose}><X size={16}/></button>
    </div>
    <div className="timing-tools-grid">
      <div className="timing-tool-box">
        <strong>1. 时间轴整体 / 区间平移</strong>
        <div className="timing-shift-row">
          <label>偏移（秒）
            <input type="number" step="0.05" value={shiftSeconds} disabled={busy}
              onChange={(e) => setShiftSeconds(e.target.value)}/>
          </label>
          <div className="studio-field-group">
            <span className="studio-field-label">作用范围</span>
            <StudioSelect
              ariaLabel="平移作用范围"
              value={shiftScope}
              disabled={busy}
              options={hasSelectedCue
                ? [
                  { value: 'all', label: `全部字幕（${cueCount} 条）` },
                  { value: 'from-current', label: '从当前选中句起往后所有字幕' },
                ]
                : [{ value: 'all', label: `全部字幕（${cueCount} 条）` }]}
              onChange={(val) => setShiftScope(val as 'all' | 'from-current')}
            />
          </div>
          <div className="timing-quick-steps">
            {[-1, -0.5, -0.1, 0.1, 0.5, 1].map((delta) => <button
              key={delta}
              type="button"
              className="mini"
              disabled={busy}
              onClick={() => setShiftSeconds(String(Math.round(((Number(shiftSeconds) || 0) + delta) * 100) / 100))}
            >
              {delta > 0 ? `+${delta}s` : `${delta}s`}
            </button>)}
          </div>
          <button type="button" className="primary" disabled={busy || !Number(shiftSeconds)}
            onClick={() => void applyShift()}>应用平移</button>
        </div>
      </div>
      <div className="timing-tool-box">
        <strong>2. 重新绑定原片（如生放送录屏换 BD 蓝光高清源）</strong>
        <div className="timing-shift-row">
          <StudioSelect
            ariaLabel="选择新的本地原片"
            value={rebindMediaId}
            disabled={busy}
            placeholder="选择本地媒体库中的素材…"
            options={[
              { value: '', label: '选择本地媒体库中的素材…' },
              ...videos.map((item) => ({
                value: item.id,
                label: item.audio_only ? `音频 · ${item.name}` : formatTitle(item.name),
              })),
            ]}
            onChange={(val) => setRebindMediaId(val)}
          />
          <button
            type="button"
            className="secondary"
            disabled={busy || !rebindMediaId || rebindMediaId === currentMediaId}
            onClick={() => void onRebindMedia(rebindMediaId)}
          >绑定此原片</button>
        </div>
      </div>
    </div>
  </section>
}
