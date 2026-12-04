import { useState } from 'react'
import type { FormEvent } from 'react'
import { StudioSelect } from './components/StudioSelect'

export type Episode = { series_id: string; number: number; title: string }
export type RadioCatalog = { revision: string; series: Record<string, string>; episodes: Record<string, Episode> }
export type EpisodeDraft = { series_id: string | null; series_title: string; number: number; title: string }

export function EpisodeEditor({ series, episode, close, save }: {
  series: Record<string, string>
  episode?: Episode
  close: () => void
  save: (episode: EpisodeDraft | null) => Promise<void>
}) {
  const [seriesId, selectSeries] = useState(episode?.series_id || '')
  const [seriesTitle, renameSeries] = useState(series[seriesId] || '')
  const [number, setNumber] = useState(String(episode?.number ?? 1))
  const [title, setTitle] = useState(episode?.title || '')
  const [pending, setPending] = useState(false)
  const [error, setError] = useState('')
  const entries = Object.entries(series).sort((a, b) => a[1].localeCompare(b[1], 'zh-CN'))

  async function submit(event: FormEvent) {
    event.preventDefault()
    await persist({ series_id: seriesId || null, series_title: seriesTitle.trim(), number: Number(number), title: title.trim() })
  }

  async function persist(value: EpisodeDraft | null) {
    setPending(true)
    setError('')
    try { await save(value) }
    catch (e) { setError((e as Error).message) }
    finally { setPending(false) }
  }

  return <form className="episode-editor" onSubmit={(event) => void submit(event)} aria-label="广播剧分集设置">
    <fieldset disabled={pending}>
      {entries.length > 0 && <div className="episode-series-field studio-field-group">
        <span className="studio-field-label">所属系列</span>
        <StudioSelect
          ariaLabel="所属系列"
          value={seriesId}
          disabled={pending}
          options={[
            { value: '', label: '新建系列' },
            ...entries.map(([id, name]) => ({ value: id, label: name })),
          ]}
          onChange={(id) => {
            selectSeries(id)
            renameSeries(series[id] || '')
          }}
        />
      </div>}
      <label>系列名称
        <input required maxLength={80} value={seriesTitle} onChange={(event) => renameSeries(event.target.value)}/>
      </label>
      <label>集数
        <input type="number" required min={0} max={9999} step={1} value={number} onChange={(event) => setNumber(event.target.value)}/>
      </label>
      <label>分集标题（选填）
        <input maxLength={120} value={title} onChange={(event) => setTitle(event.target.value)}/>
      </label>
    </fieldset>
    {seriesId && seriesTitle.trim() && seriesTitle.trim() !== series[seriesId] &&
      <p className="episode-editor-note">保存后会同步更新该系列的名称。</p>}
    {error && <p className="form-error" role="alert">{error}</p>}
    <div className="episode-editor-actions">
      {episode && <button type="button" className="mini episode-clear" disabled={pending} onClick={() => void persist(null)}>取消分集归属</button>}
      <button type="button" className="secondary" disabled={pending} onClick={close}>取消</button>
      <button className="primary" disabled={pending || !seriesTitle.trim()}>{pending ? '正在保存' : '保存分集'}</button>
    </div>
  </form>
}
