import { useEffect, useMemo, useState } from 'react'
import { ArrowRight, CheckSquare, RefreshCw, Search, Square, X } from 'lucide-react'
import { StudioSelect } from './components/StudioSelect'

type SearchCue = {
  id: string
  start: number
  end: number
  ja: string
  zh: string
  speaker?: string
}

export type SubtitleReplaceItem = {
  id: string
  ja?: string
  zh?: string
}

type MatchHit = {
  key: string
  cueId: string
  start: number
  speaker: string
  before: string
  after: string
  matchCount: number
}

function escapeRegExp(text: string) {
  return text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
}

function replaceText(source: string, query: string, replacement: string, caseSensitive: boolean) {
  if (!query) return { after: source, count: 0 }
  const re = new RegExp(escapeRegExp(query), caseSensitive ? 'g' : 'gi')
  let count = 0
  const after = source.replace(re, () => {
    count += 1
    return replacement
  })
  return { after, count }
}

function HighlightText({ text, query, caseSensitive, kind }: {
  text: string
  query: string
  caseSensitive: boolean
  kind: 'before' | 'after'
}) {
  if (!query) return <>{text}</>
  const re = new RegExp(`(${escapeRegExp(query)})`, caseSensitive ? 'g' : 'gi')
  const parts = text.split(re)
  return <>
    {parts.map((part, idx) => idx % 2 === 1
      ? <mark key={idx} className={kind === 'before' ? 'manga-hit-old' : 'manga-hit-new'}>{part}</mark>
      : <span key={idx}>{part}</span>)}
  </>
}

export function SubtitleSearchReplace({
  cues,
  busy,
  localTranslationReady,
  cloudTranslationReady,
  cloudModel,
  format,
  onJump,
  onApply,
  onRetranslate,
  onClose,
}: {
  cues: SearchCue[]
  busy: boolean
  localTranslationReady: boolean
  cloudTranslationReady: boolean
  cloudModel?: string
  format: (ms: number, fractions?: boolean) => string
  onJump: (cueId: string) => void
  onApply: (updates: SubtitleReplaceItem[], options: { retranslateAfter: boolean; provider: 'local' | 'cloud' }) => Promise<void>
  onRetranslate: (ids: string[], provider: 'local' | 'cloud') => Promise<void>
  onClose: () => void
}) {
  const [query, setQuery] = useState('')
  const [replacement, setReplacement] = useState('')
  const [field, setField] = useState<'zh' | 'ja'>('zh')
  const [caseSensitive, setCaseSensitive] = useState(false)
  const [retranslateAfter, setRetranslateAfter] = useState(true)
  const [provider, setProvider] = useState<'local' | 'cloud'>(() => (!localTranslationReady && cloudTranslationReady ? 'cloud' : 'local'))
  const [excluded, setExcluded] = useState<Set<string>>(() => new Set())

  const canRetranslateAny = localTranslationReady || cloudTranslationReady
  const effectiveProvider: 'local' | 'cloud' = provider === 'cloud' && cloudTranslationReady
    ? 'cloud'
    : localTranslationReady ? 'local' : 'cloud'

  const hits = useMemo<MatchHit[]>(() => {
    if (!query) return []
    const found: MatchHit[] = []
    for (const cue of cues) {
      const before = field === 'zh' ? (cue.zh || '') : (cue.ja || '')
      if (!before) continue
      const { after, count } = replaceText(before, query, replacement, caseSensitive)
      if (count > 0) {
        found.push({
          key: cue.id,
          cueId: cue.id,
          start: cue.start,
          speaker: cue.speaker || '',
          before,
          after,
          matchCount: count,
        })
      }
    }
    return found
  }, [cues, query, replacement, field, caseSensitive])

  useEffect(() => {
    setExcluded(new Set())
  }, [query, field, caseSensitive])

  const selectedHits = useMemo(
    () => hits.filter((hit) => !excluded.has(hit.key)),
    [hits, excluded],
  )
  const allSelected = hits.length > 0 && selectedHits.length === hits.length
  const canApply = Boolean(
    !busy && query && selectedHits.length > 0 && selectedHits.some((hit) => hit.before !== hit.after && (field !== 'ja' || hit.after.trim())),
  )
  const willRetranslate = field === 'ja' && retranslateAfter && canRetranslateAny

  function toggleHit(key: string) {
    setExcluded((prev) => {
      const next = new Set(prev)
      if (next.has(key)) next.delete(key)
      else next.add(key)
      return next
    })
  }

  function toggleAll() {
    if (allSelected) {
      setExcluded(new Set(hits.map((h) => h.key)))
    } else {
      setExcluded(new Set())
    }
  }

  async function submit() {
    const updates: SubtitleReplaceItem[] = selectedHits
      .filter((hit) => hit.before !== hit.after && (field !== 'ja' || hit.after.trim()))
      .map((hit) => ({
        id: hit.cueId,
        ...(field === 'zh' ? { zh: hit.after } : { ja: hit.after }),
      }))
    if (!updates.length) return
    await onApply(updates, { retranslateAfter: willRetranslate, provider: effectiveProvider })
  }

  return <section className="manga-search-panel" aria-label="字幕批量查找替换">
    <div className="manga-search-head">
      <div className="manga-search-title">
        <Search size={16}/>
        <h2>字幕批量查找替换</h2>
        <span className="episode-editor-note">跨句查找日文或简中、勾选预览差异并批量保存，改错日文后可一键局部重译</span>
      </div>
      <button type="button" className="icon" aria-label="关闭字幕批量查找替换" onClick={onClose}><X size={16}/></button>
    </div>

    <div className="manga-search-controls">
      <label className="manga-field">
        <span>查找内容</span>
        <input value={query} placeholder="输入要查找的译文或日文" autoFocus
          onChange={(e) => setQuery(e.target.value)}/>
      </label>
      <label className="manga-field">
        <span>替换为</span>
        <input value={replacement} placeholder="输入替换后的内容"
          onChange={(e) => setReplacement(e.target.value)}/>
      </label>
      <div className="manga-field studio-field-group">
        <span className="studio-field-label">查找范围</span>
        <StudioSelect
          ariaLabel="查找范围"
          value={field}
          options={[
            { value: 'zh', label: '简中译文' },
            { value: 'ja', label: '日文原文' },
          ]}
          onChange={(val) => setField(val as 'zh' | 'ja')}
        />
      </div>
      <label className="manga-check manga-search-case">
        <input type="checkbox" checked={caseSensitive} onChange={(e) => setCaseSensitive(e.target.checked)}/>
        <span>区分大小写</span>
      </label>
    </div>

    <div className="manga-search-summary">
      <div className="sub-search-meta">
        {!query ? <span>请输入关键词开始跨句查找。</span>
          : hits.length === 0 ? <span>未找到匹配「{query}」的字幕。</span>
          : <>
            <strong>共命中 {hits.length} 条字幕</strong>
            <span className="manga-search-selected">已选 {selectedHits.length} 条</span>
          </>}
        {field === 'ja' && canRetranslateAny && (
          <label className="manga-check sub-retranslate-opt">
            <input type="checkbox" checked={retranslateAfter} onChange={(e) => setRetranslateAfter(e.target.checked)}/>
            <span>替换日文后立即重译已选句子</span>
          </label>
        )}
        {localTranslationReady && cloudTranslationReady && (
          <div className="sub-retranslate-opt studio-inline-select">
            <span>重译引擎</span>
            <StudioSelect
              ariaLabel="重译引擎"
              value={effectiveProvider}
              options={[
                { value: 'local', label: '本地 HY-MT' },
                { value: 'cloud', label: `在线 API（${cloudModel || '上下文'}）` },
              ]}
              onChange={(val) => setProvider(val as 'local' | 'cloud')}
            />
          </div>
        )}
      </div>
      <div className="manga-search-actions">
        {hits.length > 0 && <button type="button" className="mini" onClick={toggleAll}>
          {allSelected ? <><Square size={13}/> 取消全选</> : <><CheckSquare size={13}/> 全选命中</>}
        </button>}
        {canRetranslateAny && selectedHits.length > 0 && (
          <button type="button" className="secondary" disabled={busy}
            onClick={() => void onRetranslate(selectedHits.map((hit) => hit.cueId), effectiveProvider)}>
            <RefreshCw size={13}/> {busy ? '处理中...' : effectiveProvider === 'cloud'
              ? `API 润色已选（${selectedHits.length} 条）`
              : `仅重译已选（${selectedHits.length} 条）`}
          </button>
        )}
        <button type="button" className="primary" disabled={!canApply} onClick={() => void submit()}>
          {busy ? '正在处理...' : willRetranslate
            ? `批量替换并重译已选（${selectedHits.length} 条）`
            : `批量替换已选（${selectedHits.length} 条）`}
        </button>
      </div>
    </div>

    {hits.length > 0 && <div className="manga-search-results" role="list">
      {hits.map((hit) => {
        const checked = !excluded.has(hit.key)
        return <div key={hit.key} role="listitem" className={`manga-search-item ${checked ? '' : 'unchecked'}`}>
          <label className="manga-search-check">
            <input type="checkbox" checked={checked} onChange={() => toggleHit(hit.key)}
              aria-label={`选择 ${format(hit.start, true)}`}/>
            <span className="manga-search-loc">{format(hit.start, true)}</span>
            {hit.speaker && <span className="cue-speaker">{hit.speaker}</span>}
            <small>{hit.matchCount} 处</small>
          </label>
          <div className="manga-search-diff" lang={field === 'ja' ? 'ja' : undefined}>
            <span className="manga-diff-line">
              <HighlightText text={hit.before} query={query} caseSensitive={caseSensitive} kind="before"/>
            </span>
            <ArrowRight size={13} className="manga-diff-arrow" aria-hidden="true"/>
            <span className="manga-diff-line">
              {replacement
                ? <HighlightText text={hit.after} query={replacement} caseSensitive={caseSensitive} kind="after"/>
                : hit.after || '（空）'}
            </span>
          </div>
          <button type="button" className="mini" onClick={() => onJump(hit.cueId)}>定位</button>
        </div>
      })}
    </div>}
  </section>
}
