import { useEffect, useState } from 'react'
import { Check, Play, RefreshCw, Sparkles, X } from 'lucide-react'
import { StudioSelect } from './components/StudioSelect'

export type DiscoveredExample = {
  id: string
  start?: number
  end?: number
  page_index?: number
  ja: string
  zh: string
  low_confidence?: boolean
}

export type DiscoveredCandidate = {
  term: string
  category: string
  category_label: string
  count: number
  low_confidence_count: number
  cue_ids: string[]
  examples: DiscoveredExample[]
}

export type ConfirmedTermEntry = {
  ja: string
  zh: string
  aliases: string[]
}

type DraftRow = {
  checked: boolean
  ja: string
  zh: string
  aliases: string
}

export function TermDiscoveryPanel({
  mode,
  fetchUrl,
  busy,
  hasSeries = false,
  canRetranslate = false,
  format,
  onListen,
  onJump,
  onApply,
  onClose,
}: {
  mode: 'subtitle' | 'manga'
  fetchUrl: string
  busy: boolean
  hasSeries?: boolean
  canRetranslate?: boolean
  format?: (ms: number, fractions?: boolean) => string
  onListen?: (start: number, end: number) => void
  onJump: (example: DiscoveredExample) => void
  onApply: (payload: {
    terms: ConfirmedTermEntry[]
    target: 'shared' | 'series'
    applyJaFixes: boolean
    retranslateAfter: boolean
  }) => Promise<void>
  onClose: () => void
}) {
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [candidates, setCandidates] = useState<DiscoveredCandidate[]>([])
  const [existingCount, setExistingCount] = useState(0)
  const [drafts, setDrafts] = useState<Record<string, DraftRow>>({})
  const [target, setTarget] = useState<'shared' | 'series'>(hasSeries ? 'series' : 'shared')
  const [applyJaFixes, setApplyJaFixes] = useState(true)
  const [retranslateAfter, setRetranslateAfter] = useState(true)
  const [reloadTick, setReloadTick] = useState(0)

  useEffect(() => {
    let active = true
    setLoading(true)
    setError('')
    void fetch(fetchUrl)
      .then(async (res) => {
        if (!res.ok) {
          const data = await res.json().catch(() => ({}))
          throw new Error(typeof data.detail === 'string' ? data.detail : '无法扫描专名候选。')
        }
        return res.json() as Promise<{ candidates: DiscoveredCandidate[]; existing_count: number }>
      })
      .then((data) => {
        if (!active) return
        setCandidates(data.candidates)
        setExistingCount(data.existing_count)
        const nextDrafts: Record<string, DraftRow> = {}
        for (const item of data.candidates) {
          nextDrafts[item.term] = { checked: false, ja: item.term, zh: '', aliases: '' }
        }
        setDrafts(nextDrafts)
      })
      .catch((e) => { if (active) setError((e as Error).message) })
      .finally(() => { if (active) setLoading(false) })
    return () => { active = false }
  }, [fetchUrl, reloadTick])

  function updateRow(key: string, patch: Partial<DraftRow>) {
    setDrafts((curr) => {
      const prev = curr[key] || { checked: false, ja: key, zh: '', aliases: '' }
      const next = { ...prev, ...patch }
      if (patch.zh !== undefined && patch.zh.trim() && !prev.checked) {
        next.checked = true
      }
      return { ...curr, [key]: next }
    })
  }

  const readyTerms: ConfirmedTermEntry[] = candidates
    .map((item) => drafts[item.term])
    .filter((row): row is DraftRow => Boolean(row && row.checked && row.ja.trim() && row.zh.trim()))
    .map((row) => ({
      ja: row.ja.trim(),
      zh: row.zh.trim(),
      aliases: row.aliases.split(/[|｜,，]/).map((s) => s.trim()).filter(Boolean),
    }))

  async function submit() {
    if (!readyTerms.length || busy) return
    setError('')
    try {
      await onApply({
        terms: readyTerms,
        target,
        applyJaFixes,
        retranslateAfter: mode === 'subtitle' && applyJaFixes && retranslateAfter && canRetranslate,
      })
      setReloadTick((v) => v + 1)
    } catch (e) {
      setError((e as Error).message)
    }
  }

  return <section className="manga-search-panel term-discovery-panel" aria-label="专名与高频词提取向导">
    <div className="manga-search-head">
      <div className="manga-search-title">
        <Sparkles size={16}/>
        <h2>专名与高频词提取向导</h2>
        <span className="episode-editor-note">
          自动扫描全片高频片假名、人名称谓、地名与低置信重复词（已过滤 {existingCount} 条已知词表）
        </span>
      </div>
      <div className="manga-search-actions">
        <button type="button" className="mini" disabled={loading || busy} onClick={() => setReloadTick((v) => v + 1)}>
          <RefreshCw size={12}/> 重新扫描
        </button>
        <button type="button" className="icon" aria-label="关闭专名提取向导" onClick={onClose}><X size={16}/></button>
      </div>
    </div>

    {error && <p className="form-error" role="alert">{error}</p>}
    {loading ? <p className="episode-editor-note" role="status">正在扫描高频片假名与疑似专名...</p>
      : !candidates.length ? <p className="episode-editor-note">未发现新的高频专名或低置信重复词。</p>
      : <>
        <div className="term-discovery-list" role="list">
          {candidates.map((item) => {
            const row = drafts[item.term] || { checked: false, ja: item.term, zh: '', aliases: '' }
            const ex = item.examples[0]
            return <div key={item.term} role="listitem" className={`term-discovery-item ${row.checked ? 'checked' : ''}`}>
              <div className="term-discovery-top">
                <label className="manga-search-check">
                  <input type="checkbox" checked={row.checked} onChange={(e) => updateRow(item.term, { checked: e.target.checked })}/>
                  <strong lang="ja">{item.term}</strong>
                </label>
                <span className="manga-pill">{item.category_label}</span>
                <span className="manga-pill">{item.count} 处</span>
                {item.low_confidence_count > 0 && <span className="manga-pill warn">低置信 {item.low_confidence_count} 处</span>}
                {ex && <div className="term-discovery-ex">
                  {mode === 'subtitle' && ex.start !== undefined && ex.end !== undefined && onListen && (
                    <button type="button" className="mini" onClick={() => onListen(ex.start!, ex.end!)}><Play size={11}/> 回听</button>
                  )}
                  <button type="button" className="mini" onClick={() => onJump(ex)}>
                    {mode === 'manga' && ex.page_index ? `跳到第 ${ex.page_index} 页` : ex.start !== undefined && format ? `定位 ${format(ex.start)}` : '定位'}
                  </button>
                  <span lang="ja" title={ex.ja}>{ex.ja}</span>
                </div>}
              </div>
              <div className="term-discovery-fields">
                <input aria-label={`${item.term} 标准日文`} placeholder="标准日文（可改误识）" lang="ja"
                  value={row.ja} onChange={(e) => {
                    const nextJa = e.target.value
                    const autoAlias = nextJa.trim() && nextJa.trim() !== item.term && !row.aliases ? item.term : row.aliases
                    updateRow(item.term, { ja: nextJa, aliases: autoAlias })
                  }}/>
                <input aria-label={`${item.term} 简中译名`} placeholder="填写简中译名（填完自动勾选）"
                  value={row.zh} onChange={(e) => updateRow(item.term, { zh: e.target.value })}/>
                <input aria-label={`${item.term} 误识别名`} placeholder="误识别名（选填，用 | 分隔）" lang="ja"
                  value={row.aliases} onChange={(e) => updateRow(item.term, { aliases: e.target.value })}/>
              </div>
            </div>
          })}
        </div>

        <div className="manga-search-summary term-discovery-foot">
          <div className="sub-search-meta">
            {mode === 'subtitle' && (
              <>
                <div className="sub-retranslate-opt studio-inline-select">
                  <span>写入目标</span>
                  <StudioSelect
                    ariaLabel="写入目标"
                    value={target}
                    options={hasSeries
                      ? [
                        { value: 'shared', label: '工程绑定通用术语库' },
                        { value: 'series', label: '当前广播剧系列词表' },
                      ]
                      : [{ value: 'shared', label: '工程绑定通用术语库' }]}
                    onChange={(val) => setTarget(val as 'shared' | 'series')}
                  />
                </div>
                <label className="manga-check sub-retranslate-opt">
                  <input type="checkbox" checked={applyJaFixes} onChange={(e) => setApplyJaFixes(e.target.checked)}/>
                  <span>按别名自动修正本工程日文误识</span>
                </label>
                {applyJaFixes && canRetranslate && (
                  <label className="manga-check sub-retranslate-opt">
                    <input type="checkbox" checked={retranslateAfter} onChange={(e) => setRetranslateAfter(e.target.checked)}/>
                    <span>修正后立即重译命中句</span>
                  </label>
                )}
              </>
            )}
            {mode === 'manga' && <span>确认后将自动合并写入本册工程词表 <code>glossary.tsv</code> 并刷新术语提示。</span>}
          </div>
          <button type="button" className="primary" disabled={busy || !readyTerms.length} onClick={() => void submit()}>
            <Check size={14}/> {busy ? '正在写入...' : `写入词表（${readyTerms.length} 条）`}
          </button>
        </div>
      </>}
  </section>
}
