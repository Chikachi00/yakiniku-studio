import { useState } from 'react'
import { Headphones, Scissors, X } from 'lucide-react'

type Text = { ja: string; zh: string }
export type SplitHint = { at_ms: number; reason: string; left: Text; right: Text }
export type SplitInfo = { hints: SplitHint[]; min_part_ms: number }
export type SplitPayload = Pick<SplitHint, 'at_ms' | 'left' | 'right'>
type Cue = Text & { start: number; end: number }

type Props = {
  cue: Cue
  info: SplitInfo
  clock: number
  busy: boolean
  format: (ms: number, fractions?: boolean) => string
  onPreview: (at: number) => void
  onApply: (payload: SplitPayload) => void
  onClose: () => void
}

export function SplitEditor({ cue, info, clock, busy, format, onPreview, onApply, onClose }: Props) {
  const first = info.hints[0]
  const min = cue.start + info.min_part_ms
  const max = cue.end - info.min_part_ms
  const [seconds, setSeconds] = useState(String((first?.at_ms ?? Math.round((cue.start + cue.end) / 2)) / 1000))
  const [left, setLeft] = useState<Text>(first?.left ?? { ja: cue.ja, zh: cue.zh })
  const [right, setRight] = useState<Text>(first?.right ?? { ja: '', zh: '' })
  const at = seconds.trim() ? Math.round(Number(seconds) * 1000) : NaN
  const valid = Number.isFinite(at) && at >= min && at <= max

  function useHint(hint: SplitHint) {
    setSeconds(String(hint.at_ms / 1000))
    setLeft(hint.left)
    setRight(hint.right)
  }

  return <form className="editor split-editor" aria-label="拆分字幕" onSubmit={(event) => {
    event.preventDefault()
    if (valid && left.ja.trim() && right.ja.trim()) onApply({ at_ms: at, left, right })
  }}>
    <div className="edit-head"><strong><Scissors size={14}/> 拆分字幕</strong><span>{format(cue.start)} 至 {format(cue.end)}</span>
      <button type="button" className="icon" aria-label="关闭拆分" onClick={onClose}><X size={15}/></button>
    </div>
    {info.hints.length > 0 && <div className="split-hints" aria-label="拆分候选">
      {info.hints.map((hint) => <button key={hint.at_ms} type="button" disabled={busy} aria-pressed={at === hint.at_ms}
        onClick={() => useHint(hint)}><strong>{format(hint.at_ms, true)}</strong><span>{hint.reason}</span></button>)}
    </div>}
    <div className="split-timing">
      <label htmlFor="split-at">拆分点（秒）</label>
      <input id="split-at" type="number" min={min / 1000} max={max / 1000} step=".001" required
        value={seconds} disabled={busy} onChange={(event) => setSeconds(event.target.value)}/>
      <button type="button" className="mini" disabled={busy || clock < min || clock > max} onClick={() => setSeconds(String(clock / 1000))}>用播放头</button>
      <button type="button" className="mini" disabled={busy || !valid} onClick={() => onPreview(at)}><Headphones size={13}/> 回听</button>
    </div>
    <div className="split-parts">
      {([['前段', left, setLeft], ['后段', right, setRight]] as const).map(([label, part, update]) =>
        <fieldset key={label}><legend>{label}</legend>
          <label>日文<textarea aria-label={`${label}日文`} rows={2} lang="ja" required disabled={busy}
            value={part.ja} onChange={(event) => update({ ...part, ja: event.target.value })}/></label>
          <label>简中<textarea aria-label={`${label}简中`} rows={2} disabled={busy}
            value={part.zh} onChange={(event) => update({ ...part, zh: event.target.value })}/></label>
        </fieldset>)}
    </div>
    <div className="split-submit"><button className="primary" disabled={busy || !valid || !left.ja.trim() || !right.ja.trim()}>确认拆分</button></div>
  </form>
}
