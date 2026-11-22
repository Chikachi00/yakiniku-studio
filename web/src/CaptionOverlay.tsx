import { useLayoutEffect, useRef, useState } from 'react'
import type { KeyboardEvent, PointerEvent } from 'react'

type Position = { x: number; y: number }
type Caption = { ja: string; zh: string }
type Size = { width: number; height: number }
type Drag = { pointerId: number; offsetX: number; offsetY: number }

const defaultPosition: Position = { x: 0.5, y: 0.105 }
const storageKey = (project: string) => `yakiniku.caption-position.${project}`
const clamp = (value: number) => Math.min(1, Math.max(0, value))

function readPosition(project: string): Position {
  try {
    const saved = localStorage.getItem(storageKey(project))
    if (saved) {
      const position = JSON.parse(saved)
      if (position && Number.isFinite(position.x) && Number.isFinite(position.y)) {
        return { x: clamp(position.x), y: clamp(position.y) }
      }
    }
  } catch {
    // The preview is usable when browser storage is disabled.
  }
  return defaultPosition
}

function savePosition(project: string, position: Position) {
  try { localStorage.setItem(storageKey(project), JSON.stringify(position)) }
  catch { /* The current tab still retains the position. */ }
}

export function resetCaptionPosition(project: string) {
  savePosition(project, defaultPosition)
}

export function CaptionOverlay({ project, cue, aspect }: { project: string; cue?: Caption; aspect?: number }) {
  const frame = useRef<HTMLDivElement>(null)
  const box = useRef<HTMLDivElement>(null)
  const drag = useRef<Drag | null>(null)
  const [position, setPosition] = useState(() => readPosition(project))
  const lastPosition = useRef(position)
  const [draggedCue, setDraggedCue] = useState<Caption>()
  const [stageSize, setStageSize] = useState<Size>({ width: 0, height: 0 })
  const [boxSize, setBoxSize] = useState<Size>({ width: 0, height: 0 })
  const visibleCue = draggedCue || cue
  const visible = Boolean(visibleCue)

  useLayoutEffect(() => {
    const stage = frame.current?.parentElement
    if (!stage) return
    const measure = () => {
      const { width, height } = stage.getBoundingClientRect()
      setStageSize({ width, height })
    }
    const observer = new ResizeObserver(measure)
    measure()
    observer.observe(stage)
    return () => observer.disconnect()
  }, [])

  useLayoutEffect(() => {
    const element = box.current
    if (!element) return
    const measure = () => {
      const { width, height } = element.getBoundingClientRect()
      setBoxSize({ width, height })
    }
    const observer = new ResizeObserver(measure)
    measure()
    observer.observe(element)
    return () => observer.disconnect()
  }, [visible])

  const width = aspect ? Math.min(stageSize.width, stageSize.height * aspect) : stageSize.width
  const height = aspect ? Math.min(stageSize.height, stageSize.width / aspect) : stageSize.height

  function moveTo(next: Position, persist = false) {
    const adjusted = { x: clamp(next.x), y: clamp(next.y) }
    lastPosition.current = adjusted
    setPosition(adjusted)
    if (persist) savePosition(project, adjusted)
  }

  function pointerDown(event: PointerEvent<HTMLDivElement>) {
    if (event.button !== 0 || !event.isPrimary || !visibleCue || drag.current) return
    const node = event.currentTarget
    const rect = node.getBoundingClientRect()
    drag.current = { pointerId: event.pointerId, offsetX: event.clientX - rect.left, offsetY: event.clientY - rect.top }
    setDraggedCue(visibleCue)
    node.focus({ preventScroll: true })
    node.setPointerCapture(event.pointerId)
  }

  function pointerMove(event: PointerEvent<HTMLDivElement>) {
    const session = drag.current
    if (!session || session.pointerId !== event.pointerId || !frame.current) return
    const bounds = frame.current.getBoundingClientRect()
    const rect = event.currentTarget.getBoundingClientRect()
    const travelX = Math.max(0, bounds.width - rect.width)
    const travelY = Math.max(0, bounds.height - rect.height)
    moveTo({
      x: travelX ? (event.clientX - bounds.left - session.offsetX) / travelX : position.x,
      y: travelY ? (event.clientY - bounds.top - session.offsetY) / travelY : position.y,
    })
  }

  function finish(event: PointerEvent<HTMLDivElement>) {
    if (drag.current?.pointerId !== event.pointerId) return
    drag.current = null
    savePosition(project, lastPosition.current)
    setDraggedCue(undefined)
  }

  function moveWithKeys(event: KeyboardEvent<HTMLDivElement>) {
    const step = event.shiftKey ? 24 : 8
    const horizontal = event.key === 'ArrowLeft' ? -step : event.key === 'ArrowRight' ? step : 0
    const vertical = event.key === 'ArrowUp' ? -step : event.key === 'ArrowDown' ? step : 0
    if (horizontal || vertical) {
      event.preventDefault()
      moveTo({
        x: position.x + horizontal / Math.max(1, width - boxSize.width),
        y: position.y + vertical / Math.max(1, height - boxSize.height),
      }, true)
    } else if (event.key === 'Home') {
      event.preventDefault()
      moveTo(defaultPosition, true)
    }
  }

  return <div className="caption-space" ref={frame} style={{
    width, height, left: (stageSize.width - width) / 2, top: (stageSize.height - height) / 2,
  }}>
    {visibleCue && <div
      className={`overlay ${draggedCue ? 'dragging' : ''}`}
      ref={box}
      role="group"
      tabIndex={0}
      aria-label="可移动字幕，按方向键调整位置"
      title="拖动字幕以调整位置"
      style={{
        left: position.x * Math.max(0, width - boxSize.width),
        top: position.y * Math.max(0, height - boxSize.height),
      }}
      onPointerDown={pointerDown}
      onPointerMove={pointerMove}
      onPointerUp={finish}
      onPointerCancel={finish}
      onLostPointerCapture={finish}
      onKeyDown={moveWithKeys}
    >
      <span lang="ja">{visibleCue.ja}</span>
      {visibleCue.zh && <strong>{visibleCue.zh}</strong>}
    </div>}
  </div>
}
