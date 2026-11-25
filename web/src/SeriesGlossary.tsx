import { useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { Plus, X } from 'lucide-react'

type Term = { ja: string; zh: string; aliases: string[] }
type Draft = { id: number; ja: string; zh: string; aliases: string }
type Glossary = { revision: string; terms: Term[] }

export function SeriesGlossary({ series, title, onSaved }: {
  series: string; title: string; onSaved: () => void
}) {
  const url = `/api/radio-series/${series}/glossary`
  const nextId = useRef(0)
  const [revision, setRevision] = useState('')
  const [rows, setRows] = useState<Draft[]>([])
  const [error, setError] = useState('')
  const [status, setStatus] = useState('')
  const [pending, setPending] = useState(false)
  const [dirty, setDirty] = useState(false)
  const [reload, setReload] = useState(0)
  const [outdated, setOutdated] = useState(false)

  useEffect(() => {
    const request = new AbortController()
    void (async () => {
      try {
        const response = await fetch(url, { signal: request.signal })
        if (!response.ok) throw new Error('无法读取系列词表。')
        const data = await response.json() as Glossary
        if (request.signal.aborted) return
        setRows(data.terms.map((term) => ({ ...term, id: nextId.current++, aliases: term.aliases.join(' | ') })))
        setRevision(data.revision)
        setDirty(false)
        setOutdated(false)
      } catch (e) { if (!request.signal.aborted) setError((e as Error).message) }
    })()
    return () => request.abort()
  }, [url, reload])

  function change(id: number, field: 'ja' | 'zh' | 'aliases', value: string) {
    setRows((current) => current.map((row) => row.id === id ? { ...row, [field]: value } : row))
    setDirty(true)
    setStatus('')
  }

  async function save(event: FormEvent) {
    event.preventDefault()
    setPending(true)
    setError('')
    setStatus('')
    try {
      const terms = rows.map((row) => ({ ja: row.ja.trim(), zh: row.zh.trim(),
        aliases: row.aliases.split('|').map((alias) => alias.trim()).filter(Boolean) }))
      const response = await fetch(url, {
        method: 'PUT', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ revision, terms }),
      })
      const updated = await response.json()
      if (!response.ok) {
        if (response.status === 409) setOutdated(true)
        throw new Error(typeof updated.detail === 'string' ? updated.detail : '无法保存词表，请检查词条。')
      }
      setRevision((updated as Glossary).revision)
      setDirty(false)
      setStatus('系列词表已保存')
      onSaved()
    } catch (e) { setError((e as Error).message) }
    finally { setPending(false) }
  }

  const retry = () => { setError(''); setRevision(''); setReload((value) => value + 1) }
  return <form className="series-glossary" onSubmit={(event) => void save(event)} aria-label="系列词表">
    <h2>{title}的词表</h2>
    {!revision && !error && <p className="episode-editor-note" role="status">正在读取词表</p>}
    {!!revision && <fieldset disabled={pending || outdated}>
      {rows.length === 0 && <p className="episode-editor-note">添加角色名、作品名或固定术语，供同系列各集复用。</p>}
      {rows.map((row, i) => <div className="glossary-row" key={row.id}>
        <label>日文术语<input aria-label={`词条 ${i + 1} 日文术语`} required maxLength={120} lang="ja" value={row.ja}
          onChange={(e) => change(row.id, 'ja', e.target.value)}/></label>
        <label>简中译名<input aria-label={`词条 ${i + 1} 简中译名`} required maxLength={120} value={row.zh}
          onChange={(e) => change(row.id, 'zh', e.target.value)}/></label>
        <label className="glossary-alias">误识写法或别名<input aria-label={`词条 ${i + 1} 别名`} placeholder="多个写法用 | 分隔" maxLength={1500} value={row.aliases}
          onChange={(e) => change(row.id, 'aliases', e.target.value)}/></label>
        <button type="button" className="icon glossary-remove" aria-label={`移除词条 ${i + 1}`} onClick={() => {
          setRows((current) => current.filter((entry) => entry.id !== row.id))
          setDirty(true)
          setStatus('')
        }}><X size={16}/></button>
      </div>)}
      <div className="episode-editor-actions">
        <button type="button" className="mini episode-clear" disabled={rows.length >= 80} onClick={() => {
          const id = nextId.current++
          setRows((current) => [...current, { id, ja: '', zh: '', aliases: '' }])
          setDirty(true)
          setStatus('')
        }}><Plus size={13}/> 添加词条</button>
        <button className="primary" disabled={pending || !dirty}>{pending ? '正在保存' : '保存词表'}</button>
      </div>
    </fieldset>}
    {error && <p className="form-error" role="alert">{error}</p>}
    {((!revision && !!error) || outdated) && <button type="button" className="mini" onClick={retry}>重新加载词表</button>}
    {status && <p className="episode-editor-note" role="status">{status}</p>}
  </form>
}
