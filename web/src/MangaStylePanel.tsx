import { useEffect, useState } from 'react'
import { RotateCcw, X } from 'lucide-react'
import { StudioSelect } from './components/StudioSelect'

export type MangaStyle = {
  font: string
  font_size: number | null
  fill: string
  outline: 'auto' | 'always' | 'off'
  outline_color: string
}
export type MangaTypeface = { id: string; label: string }

export function MangaStylePanel({ style, typefaces, recommended, previewPath, revision, previewLabel,
  saving, changed, onChange, onSave, onClose }: {
  style: MangaStyle
  typefaces: MangaTypeface[]
  recommended?: MangaStyle
  previewPath: string
  revision: string
  previewLabel: string
  saving: boolean
  changed: boolean
  onChange: (style: MangaStyle) => void
  onSave: () => void
  onClose: () => void
}) {
  const [preview, setPreview] = useState('')
  const [previewFailed, setPreviewFailed] = useState('')
  const [blocked, setBlocked] = useState(false)
  const available = typefaces.some((font) => font.id === style.font)
  const valid = available && (style.font_size === null || (Number.isInteger(style.font_size)
    && style.font_size >= 14 && style.font_size <= 120))
  const payload = JSON.stringify({ revision, ...style })

  useEffect(() => {
    if (!valid) return
    const controller = new AbortController()
    let objectUrl = ''
    setPreview('')
    setBlocked(false)
    setPreviewFailed('')
    const timer = window.setTimeout(async () => {
      try {
        const response = await fetch(previewPath, {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: payload, signal: controller.signal,
        })
        if (!response.ok) {
          const error = await response.json().catch(() => null)
          throw new Error(typeof error?.detail === 'string' ? error.detail : '无法加载样式预览。')
        }
        const blob = await response.blob()
        if (controller.signal.aborted) return
        objectUrl = URL.createObjectURL(blob)
        setBlocked(response.headers.get('X-Manga-Style-Blocked') === '1')
        setPreview(objectUrl)
      } catch (error) {
        if (!controller.signal.aborted) setPreviewFailed((error as Error).message)
      }
    }, 200)
    return () => {
      window.clearTimeout(timer)
      controller.abort()
      if (objectUrl) URL.revokeObjectURL(objectUrl)
    }
  }, [previewPath, payload, valid])

  return <section className="manga-style-panel" aria-labelledby="manga-style-title">
    <div className="manga-style-heading">
      <h2 id="manga-style-title">嵌字样式</h2>
      <button type="button" className="icon" aria-label="关闭嵌字样式" disabled={saving} onClick={onClose}><X size={17}/></button>
    </div>
    <form className="manga-style-grid" onSubmit={(event) => { event.preventDefault(); if (valid && changed) onSave() }}>
      <fieldset className="manga-style-fields" disabled={saving} aria-label="整册嵌字设置">
        <div className="manga-field studio-field-group">
          <span className="studio-field-label">字体</span>
          <StudioSelect
            ariaLabel="嵌字字体"
            value={style.font}
            disabled={saving}
            options={[
              ...(!available ? [{ value: style.font, label: '原字体在本机不可用' }] : []),
              ...typefaces.map(({ id, label }) => ({ value: id, label })),
            ]}
            onChange={(val) => onChange({ ...style, font: val })}
          />
        </div>
        <div className="manga-style-row">
          <label className="manga-field">字号上限（px）
            <input type="number" value={style.font_size ?? ''} placeholder="自动" min={14} max={120} step={1}
              aria-describedby="manga-style-size-help"
              onChange={(event) => onChange({ ...style, font_size: event.target.value === '' ? null : Number(event.target.value) })}/>
          </label>
          <label className="manga-field">字色
            <input type="color" value={style.fill} onChange={(event) => onChange({ ...style, fill: event.target.value })}/>
          </label>
        </div>
        <p className="fineprint" id="manga-style-size-help">留空自动适配。气泡较小时会缩小文字。</p>
        <div className="manga-style-row">
          <div className="manga-field studio-field-group">
            <span className="studio-field-label">描边</span>
            <StudioSelect
              ariaLabel="描边模式"
              value={style.outline}
              disabled={saving}
              options={[
                { value: 'auto', label: '自动（浅色字框加描边）' },
                { value: 'always', label: '启用' },
                { value: 'off', label: '关闭' },
              ]}
              onChange={(val) => onChange({ ...style, outline: val as MangaStyle['outline'] })}
            />
          </div>
          <label className="manga-field">描边色
            <input type="color" value={style.outline_color} disabled={style.outline === 'off'}
              onChange={(event) => onChange({ ...style, outline_color: event.target.value })}/>
          </label>
        </div>
        {recommended && <div className="manga-style-recommend">
          <button type="button" className="mini" onClick={() => onChange({ ...recommended })}><RotateCcw size={13}/> 载入推荐样式</button>
        </div>}
      </fieldset>
      <div className="manga-style-preview">
        <span>{previewLabel}</span>
        <div className="manga-style-preview-image" aria-busy={valid && !preview && !previewFailed}>
          {valid && preview ? <img src={preview} alt="所选样式的实际嵌字预览"/>
            : <p>{!available ? '选一款本机字体即可预览。' : !valid ? '字号范围为 14–120 px。'
              : previewFailed || '正在生成预览…'}</p>}
        </div>
        {valid && blocked && <p className="fineprint" role="status">预览范围内有文字留原，原因可在待复核中查看。</p>}
      </div>
      <div className="manga-style-footer">
        <button type="button" className="secondary" disabled={saving} onClick={onClose}>取消</button>
        <button type="submit" className="primary" disabled={saving || !valid || !changed}>
          {saving ? '正在重嵌整册…' : '应用到整册'}
        </button>
      </div>
    </form>
  </section>
}
