import { useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { BookMarked, Copy, Plus, Trash2, X } from 'lucide-react'
import { studioConfirm } from './StudioModal'

export type SharedTerm = { ja: string; zh: string; aliases: string[] }
export type SharedGlossary = {
  id: string
  name: string
  terms: SharedTerm[]
  tsv: string
  count: number
  updated_at: string
  revision: string
}

export type BuiltinGlossary = {
  id: string
  scene: 'livestream' | 'live'
  name: string
  description: string
  terms: SharedTerm[]
  count: number
}

type DraftRow = { id: number; ja: string; zh: string; aliases: string }

export function GlossaryLibrary({ onClose, onChanged }: {
  onClose: () => void
  onChanged?: (glossaries: SharedGlossary[]) => void
}) {
  const nextId = useRef(0)
  const [glossaries, setGlossaries] = useState<SharedGlossary[]>([])
  const [builtins, setBuiltins] = useState<BuiltinGlossary[]>([])
  const [selectedId, setSelectedId] = useState<string>('')
  const [selectedBuiltinId, setSelectedBuiltinId] = useState<string>('')
  const [name, setName] = useState('')
  const [rows, setRows] = useState<DraftRow[]>([])
  const [creating, setCreating] = useState(false)
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const [status, setStatus] = useState('')

  const selected = glossaries.find((item) => item.id === selectedId)
  const selectedBuiltin = builtins.find((item) => item.id === selectedBuiltinId)

  function loadEditor(item?: SharedGlossary) {
    if (!item) {
      setName('')
      setRows([{ id: nextId.current++, ja: '', zh: '', aliases: '' }])
      return
    }
    setName(item.name)
    setRows(item.terms.length
      ? item.terms.map((term) => ({ id: nextId.current++, ja: term.ja, zh: term.zh, aliases: term.aliases.join(' | ') }))
      : [{ id: nextId.current++, ja: '', zh: '', aliases: '' }])
  }

  async function refresh(preferId?: string) {
    setLoading(true)
    setError('')
    try {
      const response = await fetch('/api/glossaries')
      if (!response.ok) throw new Error('无法读取通用术语库。')
      const data = await response.json() as { glossaries: SharedGlossary[]; builtin_glossaries?: BuiltinGlossary[] }
      setGlossaries(data.glossaries)
      setBuiltins(data.builtin_glossaries ?? [])
      onChanged?.(data.glossaries)
      const target = data.glossaries.find((item) => item.id === (preferId ?? selectedId)) ?? data.glossaries[0]
      if (target) {
        setCreating(false)
        setSelectedBuiltinId('')
        setSelectedId(target.id)
        loadEditor(target)
      } else {
        setCreating(true)
        setSelectedBuiltinId('')
        setSelectedId('')
        loadEditor(undefined)
      }
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => { void refresh() }, [])

  function selectGlossary(item: SharedGlossary) {
    setCreating(false)
    setSelectedBuiltinId('')
    setSelectedId(item.id)
    setError('')
    setStatus('')
    loadEditor(item)
  }

  function selectBuiltin(item: BuiltinGlossary) {
    setCreating(false)
    setSelectedId('')
    setSelectedBuiltinId(item.id)
    setError('')
    setStatus('')
  }

  function copyBuiltinToCustom(item: BuiltinGlossary) {
    setCreating(true)
    setSelectedId('')
    setSelectedBuiltinId('')
    setError('')
    setStatus('已载入内置场景词库副本，可自由增删后点击「创建术语库」保存。')
    setName(`${item.name}（自定义）`)
    setRows(item.terms.map((term) => ({
      id: nextId.current++,
      ja: term.ja,
      zh: term.zh,
      aliases: term.aliases.join(' | '),
    })))
  }

  function startCreate() {
    setCreating(true)
    setSelectedId('')
    setSelectedBuiltinId('')
    setError('')
    setStatus('')
    loadEditor(undefined)
  }

  function changeRow(id: number, field: 'ja' | 'zh' | 'aliases', value: string) {
    setRows((current) => current.map((row) => row.id === id ? { ...row, [field]: value } : row))
    setStatus('')
  }

  async function save(event: FormEvent) {
    event.preventDefault()
    setSaving(true)
    setError('')
    setStatus('')
    try {
      const terms = rows
        .filter((row) => row.ja.trim() || row.zh.trim() || row.aliases.trim())
        .map((row) => ({
          ja: row.ja.trim(),
          zh: row.zh.trim(),
          aliases: row.aliases.split('|').map((alias) => alias.trim()).filter(Boolean),
        }))
      const url = creating || !selected ? '/api/glossaries' : `/api/glossaries/${selected.id}`
      const method = creating || !selected ? 'POST' : 'PUT'
      const body = creating || !selected
        ? { name: name.trim(), terms }
        : { revision: selected.revision, name: name.trim(), terms }
      const response = await fetch(url, {
        method,
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      })
      const payload = await response.json().catch(() => ({}))
      if (!response.ok) {
        throw new Error(typeof payload.detail === 'string' ? payload.detail : '保存术语库失败，请检查词条。')
      }
      const saved = payload as SharedGlossary
      setStatus('通用术语库已保存（字幕与漫画工作台均可直接选用）')
      await refresh(saved.id)
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setSaving(false)
    }
  }

  async function remove() {
    if (!selected) return
    const ok = await studioConfirm({
      title: '删除通用术语库',
      message: `确定删除术语库「${selected.name}」吗？已有工程内的词表快照不受影响。`,
      confirmLabel: '确认删除',
      danger: true,
    })
    if (!ok) return
    setSaving(true)
    setError('')
    setStatus('')
    try {
      const response = await fetch(`/api/glossaries/${selected.id}`, { method: 'DELETE' })
      if (!response.ok) throw new Error('删除术语库失败。')
      setStatus('已删除术语库')
      await refresh('')
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setSaving(false)
    }
  }

  return <section className="utility-drawer" aria-label="跨工程通用术语库">
    <div className="utility-drawer-head">
      <h2><BookMarked size={17}/> 跨工程通用术语库</h2>
      <div className="utility-drawer-actions">
        <button type="button" className="mini" onClick={startCreate}><Plus size={13}/> 新建术语库</button>
        <button type="button" className="icon" aria-label="关闭术语库" onClick={onClose}><X size={17}/></button>
      </div>
    </div>
    <p className="utility-drawer-sub">一次维护作品名、角色名与常见误识别名，新建字幕工程、工程内热叠加词库或校对漫画时均可一键复用。</p>
    <div className="glossary-lib-layout">
      <div className="glossary-lib-list" role="list" aria-label="已有术语库">
        {loading && <p className="episode-editor-note">正在读取…</p>}
        {!loading && glossaries.length === 0 && <p className="episode-editor-note">暂无自定义术语库</p>}
        {glossaries.map((item) => <button
          key={item.id}
          type="button"
          className={`glossary-lib-item ${!creating && !selectedBuiltinId && selectedId === item.id ? 'chosen' : ''}`}
          onClick={() => selectGlossary(item)}
        >
          <strong>{item.name}</strong>
          <small>{item.count} 条术语</small>
        </button>)}
        {builtins.length > 0 && <div className="builtin-glossary-section">
          <div className="builtin-glossary-heading">内置场景基础词库</div>
          {builtins.map((item) => <button
            key={item.id}
            type="button"
            className={`glossary-lib-item builtin ${selectedBuiltinId === item.id ? 'chosen' : ''}`}
            onClick={() => selectBuiltin(item)}
          >
            <strong>{item.name}</strong>
            <small>{item.count} 条 · 自动叠加</small>
          </button>)}
        </div>}
      </div>

      {selectedBuiltin ? <div className="glossary-lib-editor">
        <div className="glossary-lib-name-row">
          <div>
            <strong className="builtin-title">{selectedBuiltin.name}</strong>
            <p className="episode-editor-note builtin-desc">{selectedBuiltin.description}</p>
          </div>
          <button type="button" className="primary" onClick={() => copyBuiltinToCustom(selectedBuiltin)}>
            <Copy size={13}/> 复制为自定义术语库
          </button>
        </div>
        <div className="builtin-terms-grid">
          {selectedBuiltin.terms.map((t) => <div key={t.ja} className="builtin-term-chip">
            <span lang="ja">{t.ja}</span>
            <span>→</span>
            <strong>{t.zh}</strong>
            {t.aliases.length > 0 && <small>（{t.aliases.join(' / ')}）</small>}
          </div>)}
        </div>
      </div> : <form className="glossary-lib-editor" onSubmit={(event) => void save(event)}>
        <fieldset disabled={saving}>
          <div className="glossary-lib-name-row">
            <label>术语库名称
              <input required maxLength={80} placeholder="例如：LoveLive! 莲之空 / 某作品全卷" value={name}
                onChange={(e) => { setName(e.target.value); setStatus('') }}/>
            </label>
            {!creating && selected && <button type="button" className="mini danger-btn" onClick={() => void remove()}>
              <Trash2 size={13}/> 删除
            </button>}
          </div>
          {rows.map((row, idx) => <div className="glossary-row" key={row.id}>
            <label>日文术语<input maxLength={120} lang="ja" placeholder="日文原词" value={row.ja}
              onChange={(e) => changeRow(row.id, 'ja', e.target.value)}/></label>
            <label>简中译名<input maxLength={120} placeholder="统一中文译名" value={row.zh}
              onChange={(e) => changeRow(row.id, 'zh', e.target.value)}/></label>
            <label className="glossary-alias">误识别名<input maxLength={1500} placeholder="多个用 | 分隔" value={row.aliases}
              onChange={(e) => changeRow(row.id, 'aliases', e.target.value)}/></label>
            <button type="button" className="icon glossary-remove" aria-label={`移除第 ${idx + 1} 行`} onClick={() => {
              setRows((current) => current.length > 1 ? current.filter((item) => item.id !== row.id) : [{ id: nextId.current++, ja: '', zh: '', aliases: '' }])
            }}><X size={16}/></button>
          </div>)}
          <div className="episode-editor-actions">
            <button type="button" className="mini episode-clear" disabled={rows.length >= 80} onClick={() => {
              setRows((current) => [...current, { id: nextId.current++, ja: '', zh: '', aliases: '' }])
            }}><Plus size={13}/> 添加词条</button>
            <button type="submit" className="primary" disabled={saving || !name.trim()}>
              {saving ? '正在保存…' : creating ? '创建术语库' : '保存术语库'}
            </button>
          </div>
        </fieldset>
        {error && <p className="form-error" role="alert">{error}</p>}
        {status && <p className="episode-editor-note" role="status">{status}</p>}
      </form>}
    </div>
  </section>
}
