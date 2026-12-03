import { BookMarked, X } from 'lucide-react'
import type { SharedGlossary } from './GlossaryLibrary'

export interface ProjectGlossaryPanelProps {
  readonly scene?: 'livestream' | 'live'
  readonly activeIds: string[]
  readonly sharedGlossaries: SharedGlossary[]
  readonly busy: boolean
  readonly onUpdateGlossaries: (nextIds: string[]) => Promise<void>
  readonly onManageGlossaries: () => void
  readonly onClose: () => void
}

export function ProjectGlossaryPanel({
  scene,
  activeIds,
  sharedGlossaries,
  busy,
  onUpdateGlossaries,
  onManageGlossaries,
  onClose,
}: ProjectGlossaryPanelProps) {
  return <section className="series-glossary project-glossary-panel" aria-label="工程叠加词库设置">
    <div className="panel-head inline-panel-head">
      <h2 className="inline-panel-title">
        <BookMarked size={16}/> 工程叠加术语库
      </h2>
      <div className="inline-panel-actions">
        <button type="button" className="mini" onClick={onManageGlossaries}>管理术语库</button>
        <button type="button" className="icon" aria-label="关闭工程词库" onClick={onClose}><X size={16}/></button>
      </div>
    </div>
    <p className="episode-editor-note inline-panel-note">
      已自动内置「<strong>{scene === 'live' ? 'Live 演出内置词库' : '生放送 / 综艺内置词库'}</strong>」。勾选通用术语库后将即时生效于术语提示、局部重译与 API 润色。
    </p>
    {sharedGlossaries.length === 0
      ? <p className="fineprint">暂无自定义通用术语库，可点右上角「管理术语库」新建或复制内置场景词库。</p>
      : <div className="multi-glossary-chips">
        {sharedGlossaries.map((item) => {
          const checked = activeIds.includes(item.id)
          return <label key={item.id} className={`glossary-chip ${checked ? 'on' : ''}`}>
            <input
              type="checkbox"
              disabled={busy}
              checked={checked}
              onChange={(e) => {
                const nextIds = e.target.checked
                  ? [...activeIds, item.id]
                  : activeIds.filter((id) => id !== item.id)
                void onUpdateGlossaries(nextIds)
              }}
            />
            <span>{item.name}（{item.count}）</span>
          </label>
        })}
      </div>}
  </section>
}
