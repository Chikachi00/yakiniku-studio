import { useEffect, useMemo, useState } from 'react'
import { ArrowRight, CheckSquare, Search, Square, X } from 'lucide-react'
import { StudioSelect } from './components/StudioSelect'

type SearchRegion = {
  id: string
  layout_id?: string
  ja: string
  zh: string
  enabled: boolean
}

type SearchPage = {
  index: number
  file: string
  regions: SearchRegion[]
}

export type BatchReplaceItem = {
  page_index: number
  region_id: string
  ja?: string
  zh?: string
}

type MatchHit = {
  key: string
  pageIndex: number
  pageFile: string
  regionId: string
  label: string
  enabled: boolean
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

export function MangaSearchReplace({
  pages,
  busy,
  onJump,
  onApply,
  onClose,
}: {
  pages: SearchPage[]
  busy: boolean
  onJump: (pageIndex: number, regionId: string) => void
  onApply: (updates: BatchReplaceItem[]) => Promise<void>
  onClose: () => void
}) {
  const [query, setQuery] = useState('')
  const [replacement, setReplacement] = useState('')
  const [field, setField] = useState<'zh' | 'ja'>('zh')
  const [caseSensitive, setCaseSensitive] = useState(false)
  const [excluded, setExcluded] = useState<Set<string>>(() => new Set())

  const hits = useMemo<MatchHit[]>(() => {
    if (!query) return []
    const found: MatchHit[] = []
    for (const page of pages) {
      page.regions.forEach((region, idx) => {
        const before = field === 'zh' ? (region.zh || '') : (region.ja || '')
        if (!before) return
        const { after, count } = replaceText(before, query, replacement, caseSensitive)
        if (count > 0) {
          found.push({
            key: `${page.index}:${region.id}`,
            pageIndex: page.index,
            pageFile: page.file,
            regionId: region.id,
            label: region.layout_id || `#${idx + 1}`,
            enabled: region.enabled,
            before,
            after,
            matchCount: count,
          })
        }
      })
    }
    return found
  }, [pages, query, replacement, field, caseSensitive])

  useEffect(() => {
    setExcluded(new Set())
  }, [query, field, caseSensitive])

  const selectedHits = useMemo(
    () => hits.filter((hit) => !excluded.has(hit.key)),
    [hits, excluded],
  )
  const affectedPages = useMemo(
    () => Array.from(new Set(selectedHits.map((hit) => hit.pageIndex))).sort((a, b) => a - b),
    [selectedHits],
  )
  const totalPagesHit = useMemo(
    () => new Set(hits.map((hit) => hit.pageIndex)).size,
    [hits],
  )
  const allSelected = hits.length > 0 && selectedHits.length === hits.length
  const canApply = Boolean(
    !busy && query && selectedHits.length > 0 && selectedHits.some((hit) => hit.before !== hit.after),
  )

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
    const updates: BatchReplaceItem[] = selectedHits
      .filter((hit) => hit.before !== hit.after)
      .map((hit) => ({
        page_index: hit.pageIndex,
        region_id: hit.regionId,
        ...(field === 'zh' ? { zh: hit.after } : { ja: hit.after }),
      }))
    if (!updates.length) return
    await onApply(updates)
  }

  return <section className="manga-search-panel" aria-label="全册搜索替换">
    <div className="manga-search-head">
      <div className="manga-search-title">
        <Search size={16}/>
        <h2>全册搜索替换</h2>
        <span className="episode-editor-note">跨页查找、逐条勾选并批量保存，仅重嵌受影响的页面</span>
      </div>
      <button type="button" className="icon" aria-label="关闭全册搜索替换" onClick={onClose}><X size={16}/></button>
    </div>

    <div className="manga-search-controls">
      <label className="manga-field">
        <span>查找内容</span>
        <input value={query} placeholder="输入要查找的译文或日文" autoFocus
          onChange={(e) => setQuery(e.target.value)}/>
      </label>
      <label className="manga-field">
        <span>替换为</span>
        <input value={replacement} placeholder="输入替换后的内容（留空可删除命中词）"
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
      <div>
        {!query ? <span>请输入关键词开始跨页查找。</span>
          : hits.length === 0 ? <span>全册未找到匹配「{query}」的气泡。</span>
          : <>
            <strong>共命中 {hits.length} 个气泡（涉及 {totalPagesHit} 页）</strong>
            <span className="manga-search-selected">已选 {selectedHits.length} 处 · 将重嵌 {affectedPages.length} 页</span>
          </>}
      </div>
      <div className="manga-search-actions">
        {hits.length > 0 && <button type="button" className="mini" onClick={toggleAll}>
          {allSelected ? <><Square size={13}/> 取消全选</> : <><CheckSquare size={13}/> 全选命中</>}
        </button>}
        <button type="button" className="primary" disabled={!canApply} onClick={() => void submit()}>
          {busy ? '正在批量保存与重嵌...' : `批量替换已选（${selectedHits.length} 处）`}
        </button>
      </div>
    </div>

    {hits.length > 0 && <div className="manga-search-results" role="list">
      {hits.map((hit) => {
        const checked = !excluded.has(hit.key)
        return <div key={hit.key} role="listitem" className={`manga-search-item ${checked ? '' : 'unchecked'}`}>
          <label className="manga-search-check">
            <input type="checkbox" checked={checked} onChange={() => toggleHit(hit.key)}
              aria-label={`选择第 ${hit.pageIndex} 页 ${hit.label}`}/>
            <span className="manga-search-loc">第 {hit.pageIndex} 页 · {hit.label}</span>
            <small>{hit.matchCount} 处{!hit.enabled ? ' · 未嵌字' : ''}</small>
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
          <button type="button" className="mini" onClick={() => onJump(hit.pageIndex, hit.regionId)}>定位</button>
        </div>
      })}
    </div>}
  </section>
}
