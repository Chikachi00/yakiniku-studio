import { useLayoutEffect, useRef, useState } from 'react'
import type { KeyboardEvent, PointerEvent } from 'react'
import { clampPosition, resetPositions } from './CaptionSettings'
import type { Anchor, CaptionLayer, CaptionLayout } from './CaptionSettings'

type Dialogue = { start: number; end: number; ja: string; zh: string; speaker?: string; segment_type?: 'dialogue' | 'lyric' }
type Size = { width: number; height: number }
type Drag = { id: number; x: number; y: number; position: Anchor; text: string; moved?: boolean }

const empty: Size = { width: 0, height: 0 }
const alignOffset = { left: 0, center: 0.5, right: 1 }
const SNAP_THRESHOLD = 0.015
const within = (value: number, max: number) => Math.min(Math.max(0, value), Math.max(0, max))

function LayerView({ layer, text, size, order, fillOverride, strokeOverride, onMove, onDrag, onSnap, onEditActive }: {
  layer: CaptionLayer; text: string; size: Size; order: number
  fillOverride?: string; strokeOverride?: string
  onMove: (id: string, position: Anchor) => void
  onDrag: (id: string | null) => void
  onSnap: (guides: { x: boolean; y: boolean }) => void
  onEditActive?: () => void
}) {
  const box = useRef<HTMLDivElement>(null)
  const drag = useRef<Drag | null>(null)
  const [dragView, setDragView] = useState<Drag>()
  const [extent, setExtent] = useState(empty)
  const visibleText = dragView?.text || text
  const visible = Boolean(visibleText)
  const position = dragView?.position ?? layer
  const horizontal = alignOffset[layer.align]
  const scale = size.height / 720

  useLayoutEffect(() => {
    const item = box.current
    if (!item) return
    const measure = () => setExtent({ width: item.offsetWidth, height: item.offsetHeight })
    const observer = new ResizeObserver(measure)
    measure()
    observer.observe(item)
    return () => observer.disconnect()
  }, [visible])

  function normalized(left: number, top: number, width: number, height: number): Anchor {
    return {
      x: clampPosition((within(left, size.width - width) + horizontal * width) / Math.max(1, size.width)),
      y: clampPosition((within(top, size.height - height) + height / 2) / Math.max(1, size.height)),
    }
  }

  function start(event: PointerEvent<HTMLDivElement>) {
    if (event.button !== 0 || !event.isPrimary || drag.current) return
    const rect = event.currentTarget.getBoundingClientRect()
    const frame = event.currentTarget.parentElement?.getBoundingClientRect()
    if (!frame) return
    const session = { id: event.pointerId, x: event.clientX - rect.left, y: event.clientY - rect.top,
      position: normalized(rect.left - frame.left, rect.top - frame.top, rect.width, rect.height), text: visibleText }
    drag.current = session
    setDragView(session)
    onDrag(layer.id)
    event.currentTarget.focus({ preventScroll: true })
    event.currentTarget.setPointerCapture(event.pointerId)
  }

  function move(event: PointerEvent<HTMLDivElement>) {
    const session = drag.current
    const frame = event.currentTarget.parentElement
    if (!session || session.id !== event.pointerId || !frame) return
    const bounds = frame.getBoundingClientRect()
    const item = event.currentTarget.getBoundingClientRect()
    const raw = normalized(event.clientX - bounds.x - session.x, event.clientY - bounds.y - session.y,
      item.width, item.height)
    const snapX = !event.altKey && Math.abs(raw.x - 0.5) <= SNAP_THRESHOLD
    const snapY = !event.altKey && Math.abs(raw.y - 0.5) <= SNAP_THRESHOLD
    const position: Anchor = {
      x: snapX ? 0.5 : raw.x,
      y: snapY ? 0.5 : raw.y,
    }
    onSnap({ x: snapX, y: snapY })
    drag.current = { ...session, position, moved: true }
    setDragView(drag.current)
  }

  function finish(event: PointerEvent<HTMLDivElement>) {
    const session = drag.current
    if (session?.id !== event.pointerId) return
    drag.current = null
    setDragView(undefined)
    onDrag(null)
    onSnap({ x: false, y: false })
    if (session.moved && (session.position.x !== layer.x || session.position.y !== layer.y)) onMove(layer.id, session.position)
  }

  function key(event: KeyboardEvent<HTMLDivElement>) {
    const step = event.shiftKey ? 20 : 5
    const dx = event.key === 'ArrowRight' ? step : event.key === 'ArrowLeft' ? -step : 0
    const dy = event.key === 'ArrowDown' ? step : event.key === 'ArrowUp' ? -step : 0
    if (dx || dy) {
      event.preventDefault()
      const left = within(layer.x * size.width - horizontal * extent.width, size.width - extent.width)
      const top = within(layer.y * size.height - extent.height / 2, size.height - extent.height)
      onMove(layer.id, normalized(left + dx, top + dy, extent.width, extent.height))
    } else if (event.key === 'Home') {
      event.preventDefault()
      const [{ x, y }] = resetPositions({ version: 1, aspect: 16 / 9, layers: [layer] }).layers
      onMove(layer.id, { x, y })
    }
  }

  if (!visibleText) return null
  return <div className={'overlay' + (dragView ? ' dragging' : '')} ref={box} role="group" tabIndex={0}
    aria-label={layer.name + '，按方向键调整位置，双击编辑字幕'} title="拖动调整位置（按住 Alt 取消中线吸附）· 双击编辑当前字幕"
    lang={layer.kind === 'ja' ? 'ja' : 'zh-Hans'} data-caption-id={layer.id} data-caption-kind={layer.kind}
    style={{
      left: within(position.x * size.width - horizontal * extent.width, size.width - extent.width),
      top: within(position.y * size.height - extent.height / 2, size.height - extent.height),
      zIndex: (layer.kind === 'card' ? 30 : 0) + order + 1,
      fontFamily: JSON.stringify(layer.font) + ', "Microsoft YaHei", sans-serif',
      fontSize: Math.min(96, Math.max(12, layer.size)) * scale,
      fontWeight: layer.bold ? 700 : 400, color: fillOverride || layer.fill, textAlign: layer.align,
      WebkitTextStroke: (layer.outline * scale * 2) + 'px ' + (strokeOverride || layer.stroke),
      textShadow: layer.shadow ? (layer.shadow * scale) + 'px ' + (layer.shadow * scale) + 'px #0009' : undefined,
    }}
    onPointerDown={start} onPointerMove={move} onPointerUp={finish} onPointerCancel={finish}
    onLostPointerCapture={finish}
    onClick={(e) => e.stopPropagation()}
    onDoubleClick={(e) => {
      if ((layer.kind === 'ja' || layer.kind === 'zh') && onEditActive) {
        e.stopPropagation()
        onEditActive()
      }
    }}
    onKeyDown={key}>{visibleText}</div>
}

export function CaptionOverlay({ layout, dialogue, offset, aspect, onMove, onEditActive }: {
  layout: CaptionLayout; dialogue: Dialogue[]; offset: number; aspect: number
  onMove: (id: string, position: Anchor) => void
  onEditActive?: () => void
}) {
  const frame = useRef<HTMLDivElement>(null)
  const [stage, setStage] = useState(empty)
  const [dragging, setDragging] = useState<string | null>(null)
  const [guides, setGuides] = useState<{ x: boolean; y: boolean }>({ x: false, y: false })
  useLayoutEffect(() => {
    const parent = frame.current?.parentElement
    if (!parent) return
    const measure = () => setStage({ width: parent.clientWidth, height: parent.clientHeight })
    const observer = new ResizeObserver(measure)
    measure()
    observer.observe(parent)
    return () => observer.disconnect()
  }, [])

  const width = Math.min(stage.width, stage.height * aspect)
  const height = Math.min(stage.height, stage.width / aspect)
  const latest = dialogue.slice().reverse()
  const lyricStyle = layout.lyric_style?.enabled ? layout.lyric_style : undefined
  const speakerColors = layout.speaker_colors ?? {}
  const active = layout.layers.map((layer) => {
    if (!layer.enabled) return { text: '', fillOverride: undefined as string | undefined, strokeOverride: undefined as string | undefined }
    if (layer.kind === 'ja' || layer.kind === 'zh') {
      const language = layer.kind
      const cue = latest.find((item) => item[language].trim())
      if (!cue) return { text: '', fillOverride: undefined as string | undefined, strokeOverride: undefined as string | undefined }
      const isLyric = Boolean(lyricStyle && cue.segment_type === 'lyric')
      const raw = cue[language]
      const prefix = lyricStyle?.prefix || ''
      const text = isLyric && prefix && !raw.startsWith(prefix.trim()) ? prefix + raw : raw
      let fillOverride: string | undefined = isLyric ? lyricStyle?.fill : undefined
      let strokeOverride: string | undefined = isLyric ? lyricStyle?.stroke : undefined
      const spKey = (cue.speaker || '').trim()
      const spCfg = spKey ? speakerColors[spKey] : undefined
      if (spCfg?.stroke) {
        strokeOverride = spCfg.stroke
        if (spCfg.fill) fillOverride = spCfg.fill
      }
      return { text, fillOverride, strokeOverride }
    }
    return {
      text: layer.startMs <= offset && offset < layer.endMs ? layer.text.trim() : '',
      fillOverride: undefined as string | undefined,
      strokeOverride: undefined as string | undefined,
    }
  })
  const hasCard = layout.layers.some((layer, index) => layer.kind === 'card' && active[index].text)
  const visibleDialogue = JSON.stringify(active.map((entry) => entry.text))

  useLayoutEffect(() => {
    const parent = frame.current
    if (!parent) return
    const layers = Array.from(parent.querySelectorAll<HTMLDivElement>('.overlay:is([data-caption-kind="ja"], [data-caption-kind="zh"])'))
    const ja = layers.find((layer) => layer.dataset.captionKind === 'ja')
    const zh = layers.find((layer) => layer.dataset.captionKind === 'zh')
    const clear = () => layers.forEach((layer) => layer.style.removeProperty('--caption-shift-y'))
    if (!ja || !zh || dragging) {
      clear()
      return
    }
    const adjust = () => {
      const [upper, lower] = ja.offsetTop <= zh.offsetTop ? [ja, zh] : [zh, ja]
      const horizontalOverlap = upper.offsetLeft < lower.offsetLeft + lower.offsetWidth
        && lower.offsetLeft < upper.offsetLeft + upper.offsetWidth
      const gap = Math.max(3, height * 0.008)
      const overlap = upper.offsetTop + upper.offsetHeight + gap - lower.offsetTop
      const raise = horizontalOverlap ? within(overlap, upper.offsetTop) : 0
      const drop = horizontalOverlap ? within(overlap - raise, height - lower.offsetTop - lower.offsetHeight) : 0
      upper.style.setProperty('--caption-shift-y', `${-raise}px`)
      lower.style.setProperty('--caption-shift-y', `${drop}px`)
    }
    const observer = new ResizeObserver(adjust)
    observer.observe(ja)
    observer.observe(zh)
    adjust()
    return () => { observer.disconnect(); clear() }
  }, [dragging, hasCard, height, width, layout.layers, visibleDialogue])

  return <div className="caption-space" ref={frame}
    style={{ width, height, left: (stage.width - width) / 2, top: (stage.height - height) / 2 }}>
    {hasCard && <div className="caption-matte" aria-hidden="true"/>}
    {guides.x && <div className="caption-guide caption-guide-x" aria-hidden="true"/>}
    {guides.y && <div className="caption-guide caption-guide-y" aria-hidden="true"/>}
    {layout.layers.map((layer, order) => <LayerView key={layer.id} layer={layer}
      text={hasCard && layer.kind !== 'card' ? '' : active[order].text}
      fillOverride={active[order].fillOverride}
      strokeOverride={active[order].strokeOverride}
      size={{ width, height }} order={order} onMove={onMove} onDrag={setDragging} onSnap={setGuides} onEditActive={onEditActive}/>)}
  </div>
}
