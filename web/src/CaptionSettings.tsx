import { useId, useState } from 'react'
import { Plus, RotateCcw, Save, Trash2 } from 'lucide-react'

export type Anchor = { x: number; y: number }
type Kind = 'ja' | 'zh' | 'note' | 'card'
type Align = 'left' | 'center' | 'right'
export type CaptionLayer = Anchor & {
  id: string; name: string; kind: Kind; align: Align; font: string; size: number
  fill: string; stroke: string; outline: number; shadow: number; bold: boolean; enabled: boolean
  text: string; startMs: number; endMs: number
}
export type LyricStyle = {
  enabled: boolean
  prefix: string
  fill: string
  stroke: string
}
export type CaptionLayout = { version: 1; aspect: number; layers: CaptionLayer[]; lyric_style?: LyricStyle }

const limit = 8
const base = {
  font: 'Microsoft YaHei', size: 38, fill: '#ffffff', stroke: '#222222', outline: 2, shadow: 1,
  align: 'center' as const, x: 0.5, bold: true, enabled: true, text: '', startMs: 0, endMs: 0,
}
const position = { ja: 0.13, zh: 0.19, note: 0.83, card: 0.45 }
const audioPosition = { ja: 0.84, zh: 0.73, note: 0.12, card: 0.45 }
const labels: Record<Kind, string> = { ja: '日语字幕', zh: '简中字幕', note: '自定义文字', card: '观前说明' }
const storage = (project: string) => 'yakiniku.caption-layout.' + project
export const clampPosition = (value: number) => Math.min(1, Math.max(0, value))

export function defaultLiveLayout(): CaptionLayout {
  return {
    version: 1,
    aspect: 16 / 9,
    layers: [
      { ...base, id: 'zh', name: labels.zh, kind: 'zh', y: 0.84, size: 36, bold: true },
      { ...base, id: 'ja', name: labels.ja, kind: 'ja', y: 0.91, size: 28, bold: false, fill: '#f4e6ef' },
    ],
    lyric_style: { enabled: true, prefix: '♪ ', fill: '#fff8fc', stroke: '#7a2e58' },
  }
}

export function defaultLayout(audioOnly = false): CaptionLayout {
  if (audioOnly) {
    return { version: 1, aspect: 16 / 9, layers: [
      { ...base, id: 'zh', name: labels.zh, kind: 'zh', y: audioPosition.zh, size: 38, bold: true },
      { ...base, id: 'ja', name: labels.ja, kind: 'ja', y: audioPosition.ja, size: 30, bold: false, fill: '#f3dce6' },
    ] }
  }
  return { version: 1, aspect: 16 / 9, layers: [
    { ...base, id: 'ja', name: labels.ja, kind: 'ja', y: position.ja, size: 34, bold: false },
    { ...base, id: 'zh', name: labels.zh, kind: 'zh', y: position.zh },
  ] }
}

export function readLayout(project: string, saved?: CaptionLayout | null, audioOnly = false): CaptionLayout {
  try {
    const draft = JSON.parse(localStorage.getItem(storage(project)) || 'null') as CaptionLayout | null
    if (draft?.version === 1 && Array.isArray(draft.layers)) return draft
    if (saved) return saved
    const legacy = JSON.parse(localStorage.getItem('yakiniku.caption-position.' + project) || 'null') as Anchor | null
    if (legacy && Number.isFinite(legacy.x) && Number.isFinite(legacy.y)) {
      const layout = defaultLayout(audioOnly)
      return { ...layout, layers: layout.layers.map((layer, index) => ({
        ...layer, x: clampPosition(legacy.x), y: clampPosition(legacy.y + 0.025 + 0.06 * index),
      })) }
    }
  } catch { /* Server settings still work when browser storage is unavailable. */ }
  return saved ?? defaultLayout(audioOnly)
}

export function storeLayout(project: string, layout: CaptionLayout | null) {
  try {
    if (layout) localStorage.setItem(storage(project), JSON.stringify(layout))
    else localStorage.removeItem(storage(project))
  } catch { /* Editing and saving still work in the current tab. */ }
}

export function resetPositions(layout: CaptionLayout, audioOnly = false): CaptionLayout {
  const defaults = audioOnly ? audioPosition : position
  return { ...layout, layers: layout.layers.map((layer) => ({
    ...layer, x: layer.align === 'left' ? 0.04 : layer.align === 'right' ? 0.96 : 0.5,
    y: layer.kind === 'card' ? (layer.size >= 42 ? 0.31 : 0.55) : defaults[layer.kind],
  })) }
}

function newLayer(kind: Kind, duration: number, audioOnly = false): CaptionLayer {
  const defaults = audioOnly ? audioPosition : position
  return { ...base, id: crypto.randomUUID(), name: labels[kind], kind, y: defaults[kind],
    endMs: Math.min(6000, duration) }
}

export function CaptionSettings({ id, layout, duration, pending, audioOnly = false, onChange, onSave, onPreview }: {
  id: string; layout: CaptionLayout; duration: number; pending: boolean; audioOnly?: boolean
  onChange: (layout: CaptionLayout) => void; onSave: () => void; onPreview: (ms: number) => void
}) {
  const fonts = useId()
  const [selected, setSelected] = useState(layout.layers[0]?.id)
  const active = layout.layers.find((layer) => layer.id === selected) ?? layout.layers[0]
  const timed = active?.kind === 'note' || active?.kind === 'card'
  const disabled = layout.layers.length >= limit

  function update(patch: Partial<CaptionLayer>) {
    onChange({ ...layout, layers: layout.layers.map((layer) => layer.id === active?.id ? { ...layer, ...patch } : layer) })
  }

  function append(layers: CaptionLayer[]) {
    onChange({ ...layout, layers: [...layout.layers, ...layers] })
    setSelected(layers[0].id)
  }

  function addCard() {
    const heading = { ...newLayer('card', duration, audioOnly), name: '说明标题', text: '观前说明', size: 60, y: 0.31,
      fill: '#80b8ee' }
    const body = { ...newLayer('card', duration, audioOnly), name: '说明正文', text: '字幕由日语转写和简中翻译生成，欢迎指正。',
      y: 0.55, size: 35, bold: false }
    append([heading, body])
    onPreview(0)
  }

  return <section id={id} className="caption-settings" aria-label="字幕样式">
    <div className="caption-settings-head">
      <h3>字幕层 <small>{layout.layers.length}/{limit}</small></h3>
      <div className="caption-settings-actions">
        <button className="mini" disabled={disabled || pending} onClick={() => append([newLayer('note', duration, audioOnly)])}><Plus size={14}/>添加字幕层</button>
        <button className="mini" disabled={layout.layers.length > limit - 2 || pending} onClick={addCard}>添加观前说明</button>
        {!audioOnly && <button className="mini" disabled={pending} onClick={() => onChange(defaultLiveLayout())}>载入 Live 演出预设</button>}
      </div>
    </div>
    {active ? <>
      <div className="caption-layer-tabs" aria-label="选择字幕层">
        {layout.layers.map((layer) => <button key={layer.id} className="mini" disabled={pending}
          aria-pressed={active.id === layer.id} onClick={() => setSelected(layer.id)}>{layer.name || labels[layer.kind]}</button>)}
      </div>
      <fieldset className="caption-fields" disabled={pending}>
        <legend className="caption-sr">所选字幕层</legend>
        <label>层名称<input value={active.name} maxLength={36} onChange={(e) => update({ name: e.target.value })}/></label>
        <label>字幕内容<select aria-label="字幕内容" value={active.kind} onChange={(e) => update({
          kind: e.target.value as Kind, endMs: active.endMs || Math.min(6000, duration),
        })}>{Object.entries(labels).map(([value, label]) => <option value={value} key={value}>{label}</option>)}</select></label>
        <label>字体<input list={fonts} value={active.font} maxLength={80} onChange={(e) => update({ font: e.target.value })}/></label>
        <datalist id={fonts}>{['Microsoft YaHei', 'SimHei', 'SimSun', 'DengXian', 'KaiTi', 'FangSong', 'Yu Gothic', 'Meiryo', 'Noto Sans SC', 'Noto Sans JP', 'Noto Sans CJK SC'].map(
          (font) => <option key={font} value={font}/>)}</datalist>
        <label>字号<input type="number" min={12} max={96} value={active.size} onChange={(e) => update({ size: Number(e.target.value) })}/></label>
        <label>字体颜色<input type="color" value={active.fill} onChange={(e) => update({ fill: e.target.value })}/></label>
        <label>描边颜色<input type="color" value={active.stroke} onChange={(e) => update({ stroke: e.target.value })}/></label>
        <label>描边宽度<input type="number" min={0} max={8} step={0.5} value={active.outline} onChange={(e) => update({ outline: Number(e.target.value) })}/></label>
        <label>阴影<input type="number" min={0} max={8} step={0.5} value={active.shadow} onChange={(e) => update({ shadow: Number(e.target.value) })}/></label>
        <label>水平位置（%）<input type="number" min={0} max={100} value={Math.round(active.x * 100)} onChange={(e) => update({ x: clampPosition(Number(e.target.value) / 100) })}/></label>
        <label>垂直位置（%）<input type="number" min={0} max={100} value={Math.round(active.y * 100)} onChange={(e) => update({ y: clampPosition(Number(e.target.value) / 100) })}/></label>
        <label>对齐<select aria-label="对齐" value={active.align} onChange={(e) => update({ align: e.target.value as Align })}>
          <option value="left">左对齐</option><option value="center">居中</option><option value="right">右对齐</option>
        </select></label>
        <label className="caption-check"><input type="checkbox" checked={active.bold} onChange={(e) => update({ bold: e.target.checked })}/>粗体</label>
        <label className="caption-check"><input type="checkbox" checked={active.enabled} onChange={(e) => update({ enabled: e.target.checked })}/>显示此层</label>
        <div className="caption-wide caption-presets" aria-label="描边预设">
          <button className="mini" onClick={() => update({ fill: '#ffffff', stroke: '#972d45', outline: 3, shadow: 2 })}>白字红边</button>
          <button className="mini" onClick={() => update({ fill: '#ffffff', stroke: '#a97517', outline: 3, shadow: 2 })}>白字金边</button>
        </div>
        {timed && <>
          <label className="caption-wide">自定义文字<textarea aria-label="自定义文字" value={active.text} rows={3} maxLength={400}
            onChange={(e) => update({ text: e.target.value })}/></label>
          <label>开始秒数<input type="number" min={0} max={duration / 1000} step={0.01}
            value={active.startMs / 1000} onChange={(e) => update({ startMs: Math.round(Number(e.target.value) * 1000) })}/></label>
          <label>结束秒数<input type="number" min={0.02} max={duration / 1000} step={0.01}
            value={active.endMs / 1000} onChange={(e) => update({ endMs: Math.round(Number(e.target.value) * 1000) })}/></label>
          <div className="caption-wide caption-timing"><small>时间从本段开头计。观前说明显示在黑底上。</small>
            <button className="mini" onClick={() => onPreview(active.startMs)}>跳到此层</button></div>
        </>}
      </fieldset>
    </> : <p className="caption-empty">添加字幕层即可在原片上预览。</p>}
    <div className="caption-lyric-style">
      <label className="caption-check">
        <input
          type="checkbox"
          disabled={pending}
          checked={Boolean(layout.lyric_style?.enabled)}
          onChange={(e) => onChange({
            ...layout,
            lyric_style: {
              enabled: e.target.checked,
              prefix: layout.lyric_style?.prefix ?? '♪ ',
              fill: layout.lyric_style?.fill ?? '#fff8fc',
              stroke: layout.lyric_style?.stroke ?? '#7a2e58',
            },
          })}
        />
        Live 歌词专属样式（与 MC 区分）
      </label>
      {layout.lyric_style?.enabled && <div className="caption-lyric-fields">
        <label>前缀<input type="text" maxLength={8} disabled={pending} value={layout.lyric_style.prefix}
          onChange={(e) => onChange({ ...layout, lyric_style: { ...layout.lyric_style!, prefix: e.target.value } })}/></label>
        <label>歌词字色<input type="color" disabled={pending} value={layout.lyric_style.fill}
          onChange={(e) => onChange({ ...layout, lyric_style: { ...layout.lyric_style!, fill: e.target.value } })}/></label>
        <label>歌词描边<input type="color" disabled={pending} value={layout.lyric_style.stroke}
          onChange={(e) => onChange({ ...layout, lyric_style: { ...layout.lyric_style!, stroke: e.target.value } })}/></label>
      </div>}
    </div>
    <div className="caption-settings-footer">
      {active && <button className="mini caption-remove" disabled={pending}
        onClick={() => onChange({ ...layout, layers: layout.layers.filter((layer) => layer.id !== active.id) })}><Trash2 size={14}/>移除此层</button>}
      <button className="mini" disabled={pending} onClick={() => onChange(defaultLayout(audioOnly))}><RotateCcw size={14}/>恢复默认</button>
      <button className="primary" disabled={pending} onClick={onSave}><Save size={15}/>{pending ? '正在保存' : '保存样式'}</button>
    </div>
  </section>
}
