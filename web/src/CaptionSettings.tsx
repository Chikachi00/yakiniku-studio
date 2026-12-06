import { useId, useState } from 'react'
import { Plus, RotateCcw, Save, Trash2 } from 'lucide-react'
import { ScrubSlider } from './components/ScrubSlider'
import { PresetThumbGrid } from './components/PresetThumbGrid'
import { StudioSelect } from './components/StudioSelect'
import { StudioSwitch } from './components/StudioSwitch'
import { studioConfirm, studioPrompt } from './StudioModal'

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
export type SpeakerColor = {
  stroke: string
  fill?: string
}
export type CaptionLayout = {
  version: 1
  aspect: number
  layers: CaptionLayer[]
  lyric_style?: LyricStyle
  speaker_colors?: Record<string, SpeakerColor>
}
export type CaptionPreset = {
  id: string
  name: string
  layout: CaptionLayout
  speaker_count: number
  updated_at: string
}

export const OSHI_PALETTE: { name: string; color: string }[] = [
  { name: '樱粉', color: '#f27999' },
  { name: '草莓红', color: '#e63946' },
  { name: '蜜柑橙', color: '#f58220' },
  { name: '向日葵黄', color: '#d99b00' },
  { name: '薄荷绿', color: '#2e9e66' },
  { name: '翡翠青', color: '#1c9a92' },
  { name: '天蓝', color: '#2c8ae6' },
  { name: '群青', color: '#3658c8' },
  { name: '丁香紫', color: '#8250c4' },
  { name: '酒红', color: '#972d45' },
  { name: '银灰', color: '#6d7a8a' },
  { name: '全员金', color: '#b58016' },
]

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

export function CaptionSettings({
  id, layout, duration, pending, audioOnly = false, speakers = [],
  presets = [], onSavePreset, onDeletePreset,
  onChange, onSave, onPreview,
}: {
  id: string; layout: CaptionLayout; duration: number; pending: boolean; audioOnly?: boolean
  speakers?: string[]
  presets?: CaptionPreset[]
  onSavePreset?: (name: string, layout: CaptionLayout) => Promise<void>
  onDeletePreset?: (presetId: string) => Promise<void>
  onChange: (layout: CaptionLayout) => void; onSave: () => void; onPreview: (ms: number) => void
}) {
  const fonts = useId()
  const [selected, setSelected] = useState(layout.layers[0]?.id)
  const [newSpeaker, setNewSpeaker] = useState('')
  const [selectedPresetId, setSelectedPresetId] = useState('')
  const active = layout.layers.find((layer) => layer.id === selected) ?? layout.layers[0]
  const timed = active?.kind === 'note' || active?.kind === 'card'
  const disabled = layout.layers.length >= limit
  const speakerColors = layout.speaker_colors ?? {}
  const configuredSpeakers = Object.keys(speakerColors)
  const unconfiguredSpeakers = speakers.filter((name) => name.trim() && !speakerColors[name.trim()])

  function applyPresetById(presetId: string) {
    const preset = presets.find((p) => p.id === presetId)
    if (!preset) return
    const timedLayers = layout.layers.filter((layer) => layer.kind === 'note' || layer.kind === 'card')
    const presetTracks = preset.layout.layers.filter((layer) => layer.kind === 'ja' || layer.kind === 'zh')
    onChange({
      version: 1,
      aspect: layout.aspect,
      layers: [...presetTracks, ...timedLayers].slice(0, limit),
      lyric_style: preset.layout.lyric_style,
      speaker_colors: preset.layout.speaker_colors,
    })
  }

  function setSpeakerColor(name: string, patch: SpeakerColor) {
    const key = name.trim()
    if (!key) return
    onChange({
      ...layout,
      speaker_colors: { ...speakerColors, [key]: patch },
    })
  }

  function removeSpeakerColor(name: string) {
    const next = { ...speakerColors }
    delete next[name]
    onChange({
      ...layout,
      speaker_colors: Object.keys(next).length ? next : undefined,
    })
  }

  function addSpeakerWithNextColor(name: string) {
    const key = name.trim()
    if (!key || configuredSpeakers.length >= 32) return
    const nextColor = OSHI_PALETTE[configuredSpeakers.length % OSHI_PALETTE.length].color
    setSpeakerColor(key, { stroke: nextColor })
    setNewSpeaker('')
  }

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
    {(onSavePreset || presets.length > 0) && <div className="caption-preset-bar" aria-label="跨工程样式与应援色预设">
      <StudioSelect
        ariaLabel="选择样式与应援色预设"
        value={selectedPresetId}
        disabled={pending || !presets.length}
        options={[
          { value: '', label: presets.length ? '选择跨工程企划预设…' : '暂无已存企划预设' },
          ...presets.map((p) => ({ value: p.id, label: `${p.name}（${p.speaker_count} 色）` })),
        ]}
        onChange={(val) => setSelectedPresetId(val)}
      />
      <button type="button" className="mini" disabled={pending || !selectedPresetId}
        onClick={() => applyPresetById(selectedPresetId)}>套用预设</button>
      {onSavePreset && <button type="button" className="mini" disabled={pending} onClick={async () => {
        const defaultName = configuredSpeakers.length ? `企划预设（${configuredSpeakers.length} 色）` : '常用字幕样式'
        const name = await studioPrompt({
          title: '保存企划样式预设',
          message: '保存当前字体、位置、歌词样式与成员应援色，供其他工程一键套用。',
          defaultValue: defaultName,
          placeholder: '输入预设名称',
          confirmLabel: '保存预设',
        })
        if (name && name.trim()) void onSavePreset(name.trim(), layout)
      }}>存为企划预设</button>}
      {onDeletePreset && selectedPresetId && <button type="button" className="mini cue-delete-btn" disabled={pending}
        onClick={async () => {
          const target = presets.find((p) => p.id === selectedPresetId)
          if (!target) return
          const ok = await studioConfirm({
            title: '删除样式预设',
            message: `确定删除样式预设「${target.name}」吗？`,
            confirmLabel: '确认删除',
            danger: true,
          })
          if (ok) {
            void onDeletePreset(selectedPresetId).then(() => setSelectedPresetId(''))
          }
        }}>删除预设</button>}
    </div>}
    {active ? <>
      <div className="caption-layer-tabs" aria-label="选择字幕层">
        {layout.layers.map((layer) => <button key={layer.id} className="mini" disabled={pending}
          aria-pressed={active.id === layer.id} onClick={() => setSelected(layer.id)}>{layer.name || labels[layer.kind]}</button>)}
      </div>
      <fieldset className="caption-fields" disabled={pending}>
        <legend className="caption-sr">所选字幕层</legend>
        <label>层名称<input value={active.name} maxLength={36} onChange={(e) => update({ name: e.target.value })}/></label>
        <div className="studio-field-group">
          <span className="studio-field-label">字幕内容</span>
          <StudioSelect
            ariaLabel="字幕内容"
            value={active.kind}
            disabled={pending}
            options={Object.entries(labels).map(([value, label]) => ({ value, label }))}
            onChange={(val) => update({
              kind: val as Kind, endMs: active.endMs || Math.min(6000, duration),
            })}
          />
        </div>
        <label>字体<input list={fonts} value={active.font} maxLength={80} onChange={(e) => update({ font: e.target.value })}/></label>
        <datalist id={fonts}>{['Microsoft YaHei', 'SimHei', 'SimSun', 'DengXian', 'KaiTi', 'FangSong', 'Yu Gothic', 'Meiryo', 'Noto Sans SC', 'Noto Sans JP', 'Noto Sans CJK SC'].map(
          (font) => <option key={font} value={font}/>)}</datalist>
        <label>字体颜色<input type="color" value={active.fill} onChange={(e) => update({ fill: e.target.value })}/></label>
        <label>描边颜色<input type="color" value={active.stroke} onChange={(e) => update({ stroke: e.target.value })}/></label>
        <div className="caption-wide caption-sliders">
          <ScrubSlider label="字号" value={active.size} min={14} max={72} step={1} defaultValue={active.kind === 'ja' ? 34 : 38} unit="px" disabled={pending} onChange={(v) => update({ size: v })}/>
          <ScrubSlider label="描边宽度" value={active.outline} min={0} max={8} step={0.5} defaultValue={2} unit="px" disabled={pending} onChange={(v) => update({ outline: v })}/>
          <ScrubSlider label="阴影" value={active.shadow} min={0} max={8} step={0.5} defaultValue={1} unit="px" disabled={pending} onChange={(v) => update({ shadow: v })}/>
          <ScrubSlider label="水平位置" value={Math.round(active.x * 100)} min={0} max={100} step={1} defaultValue={50} unit="%" disabled={pending} onChange={(v) => update({ x: clampPosition(v / 100) })}/>
          <ScrubSlider label="垂直位置" value={Math.round(active.y * 100)} min={0} max={100} step={1} defaultValue={active.kind === 'ja' ? 84 : 92} unit="%" disabled={pending} onChange={(v) => update({ y: clampPosition(v / 100) })}/>
        </div>
        <div className="studio-field-group">
          <span className="studio-field-label">对齐</span>
          <StudioSelect
            ariaLabel="对齐"
            value={active.align}
            disabled={pending}
            options={[
              { value: 'left', label: '左对齐' },
              { value: 'center', label: '居中' },
              { value: 'right', label: '右对齐' },
            ]}
            onChange={(val) => update({ align: val as Align })}
          />
        </div>
        <div className="caption-switch-row">
          <StudioSwitch label="粗体" checked={active.bold} disabled={pending} onChange={(checked) => update({ bold: checked })}/>
          <StudioSwitch label="显示此层" checked={active.enabled} disabled={pending} onChange={(checked) => update({ enabled: checked })}/>
        </div>
        <div className="caption-wide" aria-label="快速样式预设">
          <PresetThumbGrid
            disabled={pending}
            items={[
              { id: 'classic', name: '经典黑边', fill: '#ffffff', stroke: '#1f232b', active: active.stroke.toLowerCase() === '#1f232b' || active.stroke.toLowerCase() === '#222222' },
              { id: 'crimson', name: '白字红边', fill: '#ffffff', stroke: '#972d45', active: active.stroke.toLowerCase() === '#972d45' },
              { id: 'gold', name: '白字金边', fill: '#ffffff', stroke: '#a97517', active: active.stroke.toLowerCase() === '#a97517' },
              { id: 'berry', name: 'Live 莓紫', fill: '#fff8fc', stroke: '#7a2e58', active: active.stroke.toLowerCase() === '#7a2e58' },
            ]}
            onSelect={(presetKey) => {
              if (presetKey === 'classic') update({ fill: '#ffffff', stroke: '#1f232b', outline: 2.5, shadow: 1.5 })
              else if (presetKey === 'crimson') update({ fill: '#ffffff', stroke: '#972d45', outline: 3, shadow: 2 })
              else if (presetKey === 'gold') update({ fill: '#ffffff', stroke: '#a97517', outline: 3, shadow: 2 })
              else if (presetKey === 'berry') update({ fill: '#fff8fc', stroke: '#7a2e58', outline: 3, shadow: 2 })
            }}
          />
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
    <div className="caption-speaker-colors" aria-label="成员与角色应援色配置">
      <div className="caption-speaker-head">
        <strong>成员 / 角色应援色（按演唱者或说话人自动换描边色）</strong>
        <small>{configuredSpeakers.length}/32</small>
      </div>
      {unconfiguredSpeakers.length > 0 && <div className="caption-speaker-quick">
        <span>本工程已标成员：</span>
        {unconfiguredSpeakers.map((name) => <button key={name} type="button" className="mini" disabled={pending || configuredSpeakers.length >= 32}
          onClick={() => addSpeakerWithNextColor(name)}>+ {name}</button>)}
      </div>}
      <div className="caption-speaker-add">
        <input
          type="text"
          maxLength={60}
          disabled={pending || configuredSpeakers.length >= 32}
          placeholder="输入成员名 / 角色名（如：花帆、梢、全员）"
          value={newSpeaker}
          onChange={(e) => setNewSpeaker(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter') {
              e.preventDefault()
              addSpeakerWithNextColor(newSpeaker)
            }
          }}
        />
        <button type="button" className="mini" disabled={pending || !newSpeaker.trim() || configuredSpeakers.length >= 32}
          onClick={() => addSpeakerWithNextColor(newSpeaker)}><Plus size={13}/> 添加成员</button>
      </div>
      {configuredSpeakers.length > 0 && <div className="speaker-color-list">
        {configuredSpeakers.map((name) => {
          const cfg = speakerColors[name]
          return <div key={name} className="speaker-color-row">
            <span
              className="speaker-preview-pill"
              style={{
                color: cfg.fill || '#ffffff',
                WebkitTextStroke: `2px ${cfg.stroke}`,
                borderColor: cfg.stroke,
              }}
              title={`预览：${name}`}
            >{name}</span>
            <div className="oshi-swatches" role="group" aria-label={`${name} 常用应援色`}>
              {OSHI_PALETTE.map((item) => <button
                key={item.color}
                type="button"
                className={`oshi-swatch ${cfg.stroke.toLowerCase() === item.color.toLowerCase() ? 'on' : ''}`}
                style={{ backgroundColor: item.color }}
                title={`${item.name}（${item.color}）`}
                disabled={pending}
                onClick={() => setSpeakerColor(name, { ...cfg, stroke: item.color })}
              />)}
            </div>
            <label className="speaker-picker">
              <span>描边</span>
              <input type="color" disabled={pending} value={cfg.stroke}
                onChange={(e) => setSpeakerColor(name, { ...cfg, stroke: e.target.value })}/>
            </label>
            <label className="speaker-picker">
              <span>字色</span>
              <input type="color" disabled={pending} value={cfg.fill || '#ffffff'}
                onChange={(e) => setSpeakerColor(name, { ...cfg, fill: e.target.value })}/>
            </label>
            {cfg.fill && <button type="button" className="mini" disabled={pending} title="恢复继承默认字色"
              onClick={() => setSpeakerColor(name, { stroke: cfg.stroke })}>默认字色</button>}
            <button type="button" className="icon" aria-label={`移除 ${name} 应援色`} disabled={pending}
              onClick={() => removeSpeakerColor(name)}><Trash2 size={14}/></button>
          </div>
        })}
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
