import { useEffect, useRef, useState } from 'react'
import { Check, Music, Play, Sparkles, Upload, Wand2, X } from 'lucide-react'
import { StudioSelect } from './components/StudioSelect'

export type LyricMatch = {
  id: string
  start: number
  end: number
  song: string
  original_ja: string
  matched_ja: string
  matched_zh?: string
  matched_speaker?: string
  similarity: number
  changed: boolean
  current_segment_type: 'dialogue' | 'lyric'
}

export type SongTitleCard = {
  title: string
  start_ms: number
  end_ms: number
  cue_count: number
}

type CueBrief = {
  id: string
  start: number
  end: number
  ja: string
  segment_type?: 'dialogue' | 'lyric'
}

export function LyricsAlignPanel({
  projectId,
  revision,
  cues,
  selectedCueId,
  speakers = [],
  busy,
  canRetranslate,
  format,
  onListen,
  onJump,
  onApplyMatches,
  onBatchSegmentType,
  onBatchSpeaker,
  onCleanPunctuation,
  onInsertSongCards,
  onClose,
}: {
  projectId: string
  revision: string
  cues: CueBrief[]
  selectedCueId: string
  speakers?: string[]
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
    applyZh: boolean
    applySpeaker: boolean
    retranslateAfter: boolean
  }) => Promise<void>
  onBatchSegmentType: (segmentType: 'dialogue' | 'lyric', ids?: string[]) => Promise<void>
  onBatchSpeaker?: (speaker: string, ids: string[]) => Promise<void>
  onCleanPunctuation: () => Promise<void>
  onInsertSongCards: (cards: SongTitleCard[]) => Promise<void>
  onClose: () => void
}) {
  const fileInputRef = useRef<HTMLInputElement>(null)
  const [lyrics, setLyrics] = useState('')
  const [minSimilarity, setMinSimilarity] = useState(0.42)
  const [loading, setLoading] = useState(true)
  const [aligning, setAligning] = useState(false)
  const [matches, setMatches] = useState<LyricMatch[] | null>(null)
  const [songCards, setSongCards] = useState<SongTitleCard[]>([])
  const [selected, setSelected] = useState<Record<string, boolean>>({})
  const [markLyric, setMarkLyric] = useState(true)
  const [applyZh, setApplyZh] = useState(true)
  const [applySpeaker, setApplySpeaker] = useState(true)
  const [retranslateAfter, setRetranslateAfter] = useState(false)
  const [rangeStartId, setRangeStartId] = useState(() => cues[0]?.id || '')
  const [rangeEndId, setRangeEndId] = useState(() => cues[cues.length - 1]?.id || '')
  const [rangeSpeaker, setRangeSpeaker] = useState('')
  const [error, setError] = useState('')

  useEffect(() => {
    if (!cues.length) return
    if (!cues.some((c) => c.id === rangeStartId)) setRangeStartId(cues[0].id)
    if (!cues.some((c) => c.id === rangeEndId)) setRangeEndId(cues[cues.length - 1].id)
  }, [cues, rangeStartId, rangeEndId])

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
      setError('请先粘贴官方歌词，或导入 .lrc / .txt 歌词文件。')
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
      const data = await res.json() as { matches: LyricMatch[]; song_cards?: SongTitleCard[] }
      setMatches(data.matches)
      setSongCards(data.song_cards ?? [])
      const nextSel: Record<string, boolean> = {}
      for (const m of data.matches) {
        nextSel[m.id] = m.similarity >= 0.52
      }
      setSelected(nextSel)
    } catch (e) { setError((e as Error).message) }
    finally { setAligning(false) }
  }

  function rangeCueIds(): string[] {
    if (!cues.length) return []
    const a = cues.findIndex((c) => c.id === rangeStartId)
    const b = cues.findIndex((c) => c.id === rangeEndId)
    if (a < 0 || b < 0) return []
    const lo = Math.min(a, b)
    const hi = Math.max(a, b)
    return cues.slice(lo, hi + 1).map((c) => c.id)
  }

  const selectedIds = (matches ?? []).filter((m) => selected[m.id]).map((m) => m.id)
  const bilingualCount = (matches ?? []).filter((m) => Boolean(m.matched_zh)).length
  const speakerCount = (matches ?? []).filter((m) => Boolean(m.matched_speaker)).length
  const rangeIds = rangeCueIds()

  return <section className="series-glossary lyrics-align-panel" aria-label="Live 歌词对齐与 MC/歌词分轨">
    <div className="panel-head inline-panel-head">
      <h2 className="inline-panel-title">
        <Music size={16}/> Live 官方歌词对齐与唱段管理
      </h2>
      <button type="button" className="icon" aria-label="关闭歌词对齐面板" onClick={onClose}><X size={16}/></button>
    </div>
    <p className="episode-editor-note inline-panel-note">
      支持单曲直接粘贴、<code>=== 曲名 ===</code> 多曲目歌单、<strong>中日双语对照</strong>（交替行或 <code>日文 || 中文</code>）及带时间戳的 <strong>.lrc</strong> 文件；命中后保留 Whisper 毫秒时间码并可直接填入对照中文译文。
    </p>
    <div className="lyrics-quick-bar">
      <button type="button" className="mini" disabled={busy} onClick={() => void onBatchSegmentType('lyric')}>整片标为歌词</button>
      <button type="button" className="mini" disabled={busy} onClick={() => void onBatchSegmentType('dialogue')}>整片标为 MC / 对白</button>
      <button type="button" className="mini" disabled={busy} onClick={() => void onCleanPunctuation()}>
        <Wand2 size={12}/> 清洗歌词句末句号
      </button>
      <input
        ref={fileInputRef}
        type="file"
        hidden
        accept=".lrc,.txt,text/plain"
        onChange={async (e) => {
          const file = e.target.files?.[0]
          e.target.value = ''
          if (!file) return
          try {
            const text = await file.text()
            if (text.trim()) {
              setLyrics(text)
              setError('')
            }
          } catch {
            setError('读取歌词文件失败，请确认文件为 UTF-8 编码的 .lrc 或 .txt。')
          }
        }}
      />
      <button type="button" className="mini" disabled={busy || aligning} onClick={() => fileInputRef.current?.click()}>
        <Upload size={12}/> 导入 .lrc / .txt 歌词
      </button>
    </div>

    {cues.length > 1 && <div className="lyrics-range-bar" aria-label="区间批量标记歌词或 MC">
      <span className="lyrics-range-label">区间批量标记：</span>
      <StudioSelect
        ariaLabel="区间起始字幕"
        value={rangeStartId}
        disabled={busy}
        options={cues.map((c, idx) => ({ value: c.id, label: `#${idx + 1} ${format(c.start)} · ${c.ja.slice(0, 14)}` }))}
        onChange={(val) => setRangeStartId(val)}
      />
      {selectedCueId && <button type="button" className="mini" disabled={busy} onClick={() => setRangeStartId(selectedCueId)}>起点取当前</button>}
      <span>至</span>
      <StudioSelect
        ariaLabel="区间结束字幕"
        value={rangeEndId}
        disabled={busy}
        options={cues.map((c, idx) => ({ value: c.id, label: `#${idx + 1} ${format(c.start)} · ${c.ja.slice(0, 14)}` }))}
        onChange={(val) => setRangeEndId(val)}
      />
      {selectedCueId && <button type="button" className="mini" disabled={busy} onClick={() => setRangeEndId(selectedCueId)}>终点取当前</button>}
      <button type="button" className="mini" disabled={busy || !rangeIds.length} onClick={() => void onBatchSegmentType('lyric', rangeIds)}>
        标为 ♪ 歌词（{rangeIds.length}）
      </button>
      <button type="button" className="mini" disabled={busy || !rangeIds.length} onClick={() => void onBatchSegmentType('dialogue', rangeIds)}>
        标为 MC（{rangeIds.length}）
      </button>
      {onBatchSpeaker && <>
        <input
          type="text"
          list="lyrics-range-speakers"
          maxLength={60}
          disabled={busy}
          className="lyrics-range-speaker-input"
          placeholder="区间演唱者（留空清除）"
          value={rangeSpeaker}
          onChange={(e) => setRangeSpeaker(e.target.value)}
        />
        <datalist id="lyrics-range-speakers">{speakers.map((s) => <option key={s} value={s}/>)}</datalist>
        <button type="button" className="mini" disabled={busy || !rangeIds.length}
          onClick={() => void onBatchSpeaker(rangeSpeaker.trim(), rangeIds)}>
          设成员（{rangeIds.length}）
        </button>
      </>}
    </div>}

    <label className="manga-field inline-panel-field">
      <span>官方歌词（支持日文单语、中日对照或 .lrc 时间轴）</span>
      <textarea
        rows={5}
        lang="ja"
        disabled={busy || loading || aligning}
        value={lyrics}
        placeholder={'例 1（多曲目 + 中日对照）：\n=== 赠你迷人的花束！ ===\n素敵な花束を君に贈ろう\n将迷人的花束赠予你\n\n例 2（.lrc）：\n[ti:赠你迷人的花束！]\n[00:03.28]飛び切りな花束を'}
        onChange={(e) => setLyrics(e.target.value)}
      />
    </label>
    <div className="lyrics-controls">
      <div className="studio-field-group">
        <span className="studio-field-label">匹配阈值</span>
        <StudioSelect
          ariaLabel="匹配阈值"
          value={String(minSimilarity)}
          disabled={busy || aligning}
          options={[
            { value: '0.35', label: '宽松（35% · 适合强伴奏）' },
            { value: '0.42', label: '推荐（42%）' },
            { value: '0.55', label: '严格（55% · 少误匹配）' },
          ]}
          onChange={(val) => setMinSimilarity(Number(val))}
        />
      </div>
      <button type="button" className="secondary" disabled={busy || aligning || !lyrics.trim()} onClick={() => void previewAlign()}>
        <Sparkles size={14}/> {aligning ? '正在对齐...' : '预览自动对齐'}
      </button>
      {songCards.length > 0 && <button type="button" className="secondary" disabled={busy} onClick={() => void onInsertSongCards(songCards)}>
        <Music size={14}/> 一键生成 ♪ 歌名角标（{songCards.length} 首）
      </button>}
    </div>
    {error && <p className="form-error" role="alert">{error}</p>}
    {matches !== null && <div className="lyrics-matches">
      <div className="lyrics-matches-head">
        <span>
          匹配到 {matches.length} 条唱词（已勾选 {selectedIds.length} 条{bilingualCount > 0 ? ` · ${bilingualCount} 条含对照中文` : ''}）
        </span>
        <div className="inline-btn-row">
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
            {m.matched_speaker && <span className="manga-pill">演唱：{m.matched_speaker}</span>}
            <span className={`manga-pill ${m.similarity >= 0.7 ? 'ok' : 'warn'}`}>{Math.round(m.similarity * 100)}%</span>
            <button type="button" className="mini" onClick={() => onListen(m.start, m.end)}><Play size={11}/> 听</button>
            <button type="button" className="mini" onClick={() => onJump(m.id)}>跳转</button>
          </div>
          <div className="lyrics-diff-row">
            <span className="lyrics-old" lang="ja">{m.original_ja}</span>
            <span className="lyrics-arrow">→</span>
            <strong className="lyrics-new" lang="ja">{m.matched_ja}</strong>
          </div>
          {m.matched_zh && <div className="lyrics-zh-preview">
            <span>对照中文：</span>
            <strong>{m.matched_zh}</strong>
          </div>}
        </div>)}
      </div>}
      {matches.length > 0 && <div className="lyrics-apply-bar">
        <label className="share-speakers">
          <input type="checkbox" checked={markLyric} onChange={(e) => setMarkLyric(e.target.checked)}/>
          同步标为「♪ 歌词」
        </label>
        {bilingualCount > 0 && <label className="share-speakers">
          <input type="checkbox" checked={applyZh} onChange={(e) => setApplyZh(e.target.checked)}/>
          同步填入对照中文译文
        </label>}
        {speakerCount > 0 && <label className="share-speakers">
          <input type="checkbox" checked={applySpeaker} onChange={(e) => setApplySpeaker(e.target.checked)}/>
          同步写入分唱成员（匹配应援色）
        </label>}
        {canRetranslate && <label className="share-speakers">
          <input type="checkbox" checked={retranslateAfter} onChange={(e) => setRetranslateAfter(e.target.checked)}/>
          纠偏后重译未含官方译文的唱段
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
            applyZh: bilingualCount > 0 ? applyZh : false,
            applySpeaker: speakerCount > 0 ? applySpeaker : false,
            retranslateAfter,
          })}
        >
          <Check size={14}/> 应用选中纠偏（{selectedIds.length}）
        </button>
      </div>}
    </div>}
  </section>
}
