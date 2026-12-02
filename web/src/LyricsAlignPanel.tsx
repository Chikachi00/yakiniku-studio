import { useEffect, useState } from 'react'
import { Check, Music, Play, Sparkles, Wand2, X } from 'lucide-react'

export type LyricMatch = {
  id: string
  start: number
  end: number
  song: string
  original_ja: string
  matched_ja: string
  similarity: number
  changed: boolean
  current_segment_type: 'dialogue' | 'lyric'
}

export function LyricsAlignPanel({
  projectId,
  revision,
  busy,
  canRetranslate,
  format,
  onListen,
  onJump,
  onApplyMatches,
  onBatchSegmentType,
  onCleanPunctuation,
  onClose,
}: {
  projectId: string
  revision: string
  busy: boolean
  canRetranslate: boolean
  format: (ms: number, fractions?: boolean) => string
  onListen: (start: number, end: number) => void
  onJump: (cueId: string) => void
  onApplyMatches: (payload: {
    lyrics: string
    minSimilarity: number
    selectedIds: string[]
    markLyric: boolean
    retranslateAfter: boolean
  }) => Promise<void>
  onBatchSegmentType: (segmentType: 'dialogue' | 'lyric') => Promise<void>
  onCleanPunctuation: () => Promise<void>
  onClose: () => void
}) {
  const [lyrics, setLyrics] = useState('')
  const [minSimilarity, setMinSimilarity] = useState(0.42)
  const [loading, setLoading] = useState(true)
  const [aligning, setAligning] = useState(false)
  const [matches, setMatches] = useState<LyricMatch[] | null>(null)
  const [selected, setSelected] = useState<Record<string, boolean>>({})
  const [markLyric, setMarkLyric] = useState(true)
  const [retranslateAfter, setRetranslateAfter] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    let ignore = false
    async function load() {
      setLoading(true)
      try {
        const res = await fetch(`/api/projects/${projectId}/lyrics`)
        if (res.ok) {
          const data = await res.json() as { lyrics?: string }
          if (!ignore && data.lyrics) setLyrics(data.lyrics)
        }
      } catch { /* ignore */ }
      finally { if (!ignore) setLoading(false) }
    }
    void load()
    return () => { ignore = true }
  }, [projectId])

  async function previewAlign() {
    if (!lyrics.trim()) {
      setError('请先粘贴官方日文歌词。')
      return
    }
    setAligning(true)
    setError('')
    try {
      const res = await fetch(`/api/projects/${projectId}/lyrics/align`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ revision, lyrics, min_similarity: minSimilarity, apply: false }),
      })
      if (!res.ok) {
        const payload = await res.json().catch(() => ({}))
        throw new Error(typeof payload.detail === 'string' ? payload.detail : '歌词对齐失败。')
      }
      const data = await res.json() as { matches: LyricMatch[] }
      setMatches(data.matches)
      const nextSel: Record<string, boolean> = {}
      for (const m of data.matches) {
        nextSel[m.id] = m.similarity >= 0.52
      }
      setSelected(nextSel)
    } catch (e) { setError((e as Error).message) }
    finally { setAligning(false) }
  }

  const selectedIds = (matches ?? []).filter((m) => selected[m.id]).map((m) => m.id)

  return <section className="series-glossary lyrics-align-panel" aria-label="Live 歌词对齐与 MC/歌词分轨">
    <div className="panel-head" style={{ padding: 0, marginBottom: 8 }}>
      <h2 style={{ display: 'flex', alignItems: 'center', gap: 6, margin: 0, fontSize: 15 }}>
        <Music size={16}/> Live 官方歌词对齐与唱段管理
      </h2>
      <button type="button" className="icon" aria-label="关闭歌词对齐面板" onClick={onClose}><X size={16}/></button>
    </div>
    <p className="episode-editor-note" style={{ marginBottom: 8 }}>
      支持单曲直接粘贴，或用 <code>=== 曲名 ===</code> 分隔多首曲目歌单。自动对齐会保留 Whisper 毫秒时间码、仅纠偏命中的歌唱段并标记为「歌词」，前后 MC 对白保持原样。
    </p>
    <div className="lyrics-quick-bar">
      <button type="button" className="mini" disabled={busy} onClick={() => void onBatchSegmentType('lyric')}>整片标为歌词</button>
      <button type="button" className="mini" disabled={busy} onClick={() => void onBatchSegmentType('dialogue')}>整片标为 MC / 对白</button>
      <button type="button" className="mini" disabled={busy} onClick={() => void onCleanPunctuation()}>
        <Wand2 size={12}/> 清洗歌词句末句号
      </button>
    </div>
    <label className="manga-field" style={{ marginTop: 8 }}>
      <span>官方日文歌词（单曲直接粘贴；整场多曲目可用 === 曲名 === 分隔）</span>
      <textarea
        rows={5}
        lang="ja"
        disabled={busy || loading || aligning}
        value={lyrics}
        placeholder={'例：\n=== 赠你迷人的花束！ ===\n素敵な花束を君に贈ろう\n...'}
        onChange={(e) => setLyrics(e.target.value)}
      />
    </label>
    <div className="lyrics-controls">
      <label>
        <span>匹配阈值</span>
        <select value={minSimilarity} disabled={busy || aligning} onChange={(e) => setMinSimilarity(Number(e.target.value))}>
          <option value={0.35}>宽松（35% · 适合强伴奏）</option>
          <option value={0.42}>推荐（42%）</option>
          <option value={0.55}>严格（55% · 少误匹配）</option>
        </select>
      </label>
      <button type="button" className="secondary" disabled={busy || aligning || !lyrics.trim()} onClick={() => void previewAlign()}>
        <Sparkles size={14}/> {aligning ? '正在对齐...' : '预览自动对齐'}
      </button>
    </div>
    {error && <p className="form-error" role="alert">{error}</p>}
    {matches !== null && <div className="lyrics-matches">
      <div className="lyrics-matches-head">
        <span>匹配到 {matches.length} 条唱词（已勾选 {selectedIds.length} 条）</span>
        <div style={{ display: 'flex', gap: 6 }}>
          <button type="button" className="mini" onClick={() => {
            const all: Record<string, boolean> = {}
            for (const m of matches) all[m.id] = true
            setSelected(all)
          }}>全选</button>
          <button type="button" className="mini" onClick={() => setSelected({})}>全不选</button>
        </div>
      </div>
      {!matches.length ? <p className="fineprint">未找到相似度超过阈值的唱词，可调低匹配阈值或检查歌词语言。</p> : <div className="term-discovery-list">
        {matches.map((m) => <div key={m.id} className={`term-discovery-item ${selected[m.id] ? 'checked' : ''}`}>
          <div className="term-discovery-top">
            <label className="term-discovery-check">
              <input type="checkbox" checked={Boolean(selected[m.id])}
                onChange={(e) => setSelected((prev) => ({ ...prev, [m.id]: e.target.checked }))}/>
              <strong>{format(m.start)}</strong>
            </label>
            <span className="manga-pill">{m.song}</span>
            <span className={`manga-pill ${m.similarity >= 0.7 ? 'ok' : 'warn'}`}>{Math.round(m.similarity * 100)}%</span>
            <button type="button" className="mini" onClick={() => onListen(m.start, m.end)}><Play size={11}/> 听</button>
            <button type="button" className="mini" onClick={() => onJump(m.id)}>跳转</button>
          </div>
          <div className="lyrics-diff-row">
            <span className="lyrics-old" lang="ja">{m.original_ja}</span>
            <span className="lyrics-arrow">→</span>
            <strong className="lyrics-new" lang="ja">{m.matched_ja}</strong>
          </div>
        </div>)}
      </div>}
      {matches.length > 0 && <div className="lyrics-apply-bar">
        <label className="share-speakers">
          <input type="checkbox" checked={markLyric} onChange={(e) => setMarkLyric(e.target.checked)}/>
          同步标为「♪ 歌词」
        </label>
        {canRetranslate && <label className="share-speakers">
          <input type="checkbox" checked={retranslateAfter} onChange={(e) => setRetranslateAfter(e.target.checked)}/>
          纠偏后立即重译已选唱段
        </label>}
        <button
          type="button"
          className="primary"
          disabled={busy || !selectedIds.length}
          onClick={() => void onApplyMatches({
            lyrics,
            minSimilarity,
            selectedIds,
            markLyric,
            retranslateAfter,
          })}
        >
          <Check size={14}/> 应用选中纠偏（{selectedIds.length}）
        </button>
      </div>}
    </div>}
  </section>
}
