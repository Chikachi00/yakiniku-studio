import { useEffect, useRef, useState } from 'react'
import type { PointerEvent as ReactPointerEvent } from 'react'
import { Eraser, Paintbrush, RotateCcw, Save, Undo2, X } from 'lucide-react'

export type MaskStroke = {
  mode: 'erase' | 'keep'
  radius: number
  points: [number, number][]
}

export function MangaMaskEditor({
  originalSrc,
  maskSrc,
  box,
  regionLabel,
  busy,
  onSave,
  onClose,
}: {
  originalSrc: string
  maskSrc: string
  box: [number, number, number, number]
  regionLabel: string
  busy: boolean
  onSave: (strokes: MaskStroke[]) => Promise<void>
  onClose: () => void
}) {
  const [mode, setMode] = useState<'erase' | 'keep'>('erase')
  const [radius, setRadius] = useState(10)
  const [strokes, setStrokes] = useState<MaskStroke[]>([])
  const [loaded, setLoaded] = useState(false)
  const [loadError, setLoadError] = useState('')
  const canvasRef = useRef<HTMLCanvasElement>(null)
  const origImgRef = useRef<HTMLImageElement | null>(null)
  const baseMaskRef = useRef<HTMLCanvasElement | null>(null)
  const activeStroke = useRef<MaskStroke | null>(null)

  const [bx, by, br, bb] = box
  const maskW = Math.max(1, br - bx)
  const maskH = Math.max(1, bb - by)

  useEffect(() => {
    let cancelled = false
    setLoaded(false)
    setLoadError('')
    setStrokes([])
    const orig = new Image()
    const mask = new Image()
    let readyCount = 0
    const onDone = () => {
      readyCount += 1
      if (readyCount < 2 || cancelled) return
      origImgRef.current = orig
      const off = document.createElement('canvas')
      off.width = maskW
      off.height = maskH
      const ctx = off.getContext('2d')
      if (ctx) ctx.drawImage(mask, 0, 0, maskW, maskH)
      baseMaskRef.current = off
      setLoaded(true)
    }
    const onErr = () => {
      if (!cancelled) setLoadError('未能读取原图或清字掩码。')
    }
    orig.onload = onDone
    mask.onload = onDone
    orig.onerror = onErr
    mask.onerror = onErr
    orig.src = originalSrc
    mask.src = maskSrc
    return () => { cancelled = true }
  }, [originalSrc, maskSrc, maskW, maskH])

  function redraw(list: MaskStroke[], live?: MaskStroke | null) {
    const canvas = canvasRef.current
    const orig = origImgRef.current
    const baseMask = baseMaskRef.current
    if (!canvas || !orig || !baseMask) return
    const ctx = canvas.getContext('2d')
    if (!ctx) return

    const work = document.createElement('canvas')
    work.width = maskW
    work.height = maskH
    const wctx = work.getContext('2d')
    if (!wctx) return
    wctx.drawImage(baseMask, 0, 0)
    const all = live ? [...list, live] : list
    wctx.lineCap = 'round'
    wctx.lineJoin = 'round'
    for (const s of all) {
      if (!s.points.length) continue
      wctx.strokeStyle = s.mode === 'erase' ? '#ffffff' : '#000000'
      wctx.fillStyle = wctx.strokeStyle
      wctx.lineWidth = Math.max(2, s.radius * 2)
      if (s.points.length === 1) {
        wctx.beginPath()
        wctx.arc(s.points[0][0], s.points[0][1], s.radius, 0, Math.PI * 2)
        wctx.fill()
      } else {
        wctx.beginPath()
        wctx.moveTo(s.points[0][0], s.points[0][1])
        for (let i = 1; i < s.points.length; i++) wctx.lineTo(s.points[i][0], s.points[i][1])
        wctx.stroke()
      }
    }

    const maskImg = wctx.getImageData(0, 0, maskW, maskH)
    const d = maskImg.data
    for (let i = 0; i < d.length; i += 4) {
      const lum = d[i]
      if (lum > 16) {
        d[i] = 218
        d[i + 1] = 118
        d[i + 2] = 38
        d[i + 3] = Math.round((lum / 255) * 165)
      } else {
        d[i + 3] = 0
      }
    }
    wctx.putImageData(maskImg, 0, 0)

    ctx.clearRect(0, 0, maskW, maskH)
    ctx.drawImage(orig, bx, by, maskW, maskH, 0, 0, maskW, maskH)
    ctx.drawImage(work, 0, 0)
  }

  useEffect(() => {
    if (loaded) redraw(strokes)
  }, [loaded, strokes])

  function toMaskPoint(event: ReactPointerEvent<HTMLCanvasElement>): [number, number] {
    const rect = event.currentTarget.getBoundingClientRect()
    const x = Math.max(0, Math.min(maskW, ((event.clientX - rect.left) / Math.max(1, rect.width)) * maskW))
    const y = Math.max(0, Math.min(maskH, ((event.clientY - rect.top) / Math.max(1, rect.height)) * maskH))
    return [Math.round(x * 10) / 10, Math.round(y * 10) / 10]
  }

  function onPointerDown(event: ReactPointerEvent<HTMLCanvasElement>) {
    if (busy || !loaded || event.button !== 0) return
    event.currentTarget.setPointerCapture(event.pointerId)
    const pt = toMaskPoint(event)
    const stroke: MaskStroke = { mode, radius, points: [pt] }
    activeStroke.current = stroke
    redraw(strokes, stroke)
  }

  function onPointerMove(event: ReactPointerEvent<HTMLCanvasElement>) {
    if (!activeStroke.current) return
    const pt = toMaskPoint(event)
    const pts = activeStroke.current.points
    const last = pts[pts.length - 1]
    if (Math.hypot(pt[0] - last[0], pt[1] - last[1]) < 1.2) return
    pts.push(pt)
    redraw(strokes, activeStroke.current)
  }

  function onPointerUp(event: ReactPointerEvent<HTMLCanvasElement>) {
    if (!activeStroke.current) return
    if (event.currentTarget.hasPointerCapture(event.pointerId)) {
      event.currentTarget.releasePointerCapture(event.pointerId)
    }
    const finished = activeStroke.current
    activeStroke.current = null
    setStrokes((prev) => [...prev, finished])
  }

  return <section className="series-glossary mask-editor-panel" aria-label="清字掩码精修">
    <div className="panel-head" style={{ padding: 0, marginBottom: 8 }}>
      <h2 style={{ display: 'flex', alignItems: 'center', gap: 6, margin: 0, fontSize: 15 }}>
        <Paintbrush size={16}/> 精修清字掩码 · {regionLabel}
      </h2>
      <button type="button" className="icon" aria-label="关闭掩码精修" onClick={onClose}><X size={16}/></button>
    </div>
    <p className="episode-editor-note" style={{ marginBottom: 8 }}>
      橙色区域为将被擦除的文字范围：用「补擦画笔」涂抹漏擦的标点/笔画，用「保留橡皮」擦回误伤的对话框线条，保存后自动重嵌本页。
    </p>
    <div className="mask-editor-tools">
      <div className="manga-seg" role="group" aria-label="掩码画笔模式">
        <button type="button" className={mode === 'erase' ? 'on' : ''} onClick={() => setMode('erase')}>
          <Paintbrush size={12}/> 补擦画笔
        </button>
        <button type="button" className={mode === 'keep' ? 'on' : ''} onClick={() => setMode('keep')}>
          <Eraser size={12}/> 保留橡皮
        </button>
      </div>
      <label className="mask-radius-label">
        <span>笔刷 {radius}px</span>
        <input type="range" min={3} max={40} step={1} value={radius} onChange={(e) => setRadius(Number(e.target.value))}/>
      </label>
      <button type="button" className="mini" disabled={busy || !strokes.length}
        onClick={() => setStrokes((prev) => prev.slice(0, -1))}><Undo2 size={12}/> 撤销一笔</button>
      <button type="button" className="mini" disabled={busy || !strokes.length}
        onClick={() => setStrokes([])}><RotateCcw size={12}/> 清空</button>
      <button type="button" className="primary" disabled={busy || !strokes.length}
        onClick={() => void onSave(strokes)}><Save size={14}/> 保存掩码并重嵌</button>
    </div>
    <div className="mask-editor-stage">
      {loadError && <p className="form-error">{loadError}</p>}
      {!loaded && !loadError && <p className="fineprint">正在加载气泡原图与掩码...</p>}
      <canvas
        ref={canvasRef}
        width={maskW}
        height={maskH}
        className="mask-editor-canvas"
        style={{ display: loaded ? 'block' : 'none' }}
        onPointerDown={onPointerDown}
        onPointerMove={onPointerMove}
        onPointerUp={onPointerUp}
        onPointerCancel={() => { activeStroke.current = null; redraw(strokes) }}
      />
    </div>
  </section>
}
