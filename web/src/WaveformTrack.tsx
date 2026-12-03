import { useEffect, useRef, useState } from 'react'
import type { PointerEvent as ReactPointerEvent } from 'react'

type Waveform = { peaks: number[] } | { failed: true; reason?: string }

export type ActiveCueRange = {
  id: string
  start: number
  end: number
  minStart: number
  maxEnd: number
}

type Props = {
  projectId: string
  start: number
  end: number
  clock: number
  clockLabel: string
  selection?: { left: number; width: number }
  activeCue?: ActiveCueRange
  drawMode?: boolean
  disabled?: boolean
  format?: (ms: number, fractions?: boolean) => string
  seek: (ms: number) => void
  onRetimeStart?: () => void
  onRetime?: (field: 'start' | 'end', nextMs: number) => void
  onInsertRange?: (startMs: number, endMs: number) => void
}

const SNAP_MS = 120
const MIN_CUE_MS = 100
const MIN_DRAW_MS = 200

export function WaveformTrack({
  projectId, start, end, clock, clockLabel, selection,
  activeCue, drawMode = false, disabled = false, format,
  seek, onRetimeStart, onRetime, onInsertRange,
}: Props) {
  const [request, setRequest] = useState(0)
  const [data, setData] = useState<Waveform>()
  const [dragState, setDragState] = useState<
    | null
    | { kind: 'handle'; edge: 'start' | 'end'; ms: number }
    | { kind: 'draw'; anchorMs: number; currentMs: number }
    | { kind: 'seek' }
  >(null)
  const canvas = useRef<HTMLCanvasElement>(null)
  const lane = useRef<HTMLDivElement>(null)

  useEffect(() => {
    const controller = new AbortController()
    async function load() {
      try {
        const response = await fetch(`/api/projects/${projectId}/waveform`, { signal: controller.signal })
        if (!response.ok) {
          let detail = ''
          try {
            const payload = await response.json() as { detail?: string }
            if (typeof payload.detail === 'string') detail = payload.detail
          } catch {
            // ignore non-JSON error body
          }
          if (!controller.signal.aborted) setData({ failed: true, reason: detail || `HTTP ${response.status}` })
          return
        }
        const waveform = await response.json() as { peaks: number[] }
        if (!controller.signal.aborted) setData(waveform)
      } catch {
        if (!controller.signal.aborted) setData({ failed: true })
      }
    }
    void load()
    return () => controller.abort()
  }, [projectId, request])

  const peaks = data && 'peaks' in data ? data.peaks : undefined
  useEffect(() => {
    const element = canvas.current
    const context = element?.getContext('2d')
    if (!element || !context || !peaks?.length) return

    function draw() {
      if (!element || !context || !peaks) return
      const width = element.clientWidth
      const height = element.clientHeight
      if (!width || !height) return
      const scale = window.devicePixelRatio || 1
      element.width = Math.round(width * scale)
      element.height = Math.round(height * scale)
      context.scale(scale, scale)
      const bars = Math.min(peaks.length, Math.max(1, Math.floor(width / 3)))
      const spacing = width / bars
      const barWidth = Math.max(1.4, Math.min(2.4, spacing * 0.58))
      const baseColor = getComputedStyle(element).color
      const grad = context.createLinearGradient(0, 4, 0, height - 4)
      grad.addColorStop(0, baseColor)
      grad.addColorStop(0.5, baseColor)
      grad.addColorStop(1, baseColor)
      context.fillStyle = grad
      context.clearRect(0, 0, width, height)
      for (let i = 0; i < bars; i++) {
        const first = Math.floor(i * peaks.length / bars)
        const last = Math.max(first + 1, Math.floor((i + 1) * peaks.length / bars))
        const peak = Math.max(...peaks.slice(first, last))
        const amplitude = Math.max(1.5, Math.sqrt(peak / 1000) * (height / 2 - 4))
        const x = i * spacing + (spacing - barWidth) / 2
        const y = height / 2 - amplitude
        const barH = amplitude * 2
        context.beginPath()
        if (typeof context.roundRect === 'function') {
          context.roundRect(x, y, barWidth, barH, barWidth / 2)
        } else {
          context.rect(x, y, barWidth, barH)
        }
        context.fill()
      }
    }

    const observer = new ResizeObserver(draw)
    observer.observe(element)
    const themeObserver = new MutationObserver(draw)
    themeObserver.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] })
    draw()
    return () => {
      observer.disconnect()
      themeObserver.disconnect()
    }
  }, [peaks])

  const duration = Math.max(1, end - start)
  const pct = (ms: number) => Math.min(100, Math.max(0, (ms - start) / duration * 100))

  function clientXToMs(clientX: number): number {
    const rect = lane.current?.getBoundingClientRect()
    if (!rect || rect.width <= 0) return start
    const ratio = Math.min(1, Math.max(0, (clientX - rect.left) / rect.width))
    return Math.round((start + ratio * duration) / 10) * 10
  }

  function clampEdge(edge: 'start' | 'end', rawMs: number, freeOverlap: boolean): number {
    if (!activeCue) return rawMs
    if (edge === 'start') {
      const upper = activeCue.end - MIN_CUE_MS
      let next = Math.min(upper, Math.max(start, rawMs))
      if (!freeOverlap) {
        if (Math.abs(next - activeCue.minStart) <= SNAP_MS || next < activeCue.minStart) {
          next = Math.min(upper, activeCue.minStart)
        }
      }
      return Math.max(start, Math.round(next))
    }
    const lower = activeCue.start + MIN_CUE_MS
    let next = Math.max(lower, Math.min(end, rawMs))
    if (!freeOverlap) {
      if (Math.abs(next - activeCue.maxEnd) <= SNAP_MS || next > activeCue.maxEnd) {
        next = Math.max(lower, activeCue.maxEnd)
      }
    }
    return Math.min(end, Math.round(next))
  }

  function handleEdgePointerDown(edge: 'start' | 'end', event: ReactPointerEvent<HTMLButtonElement>) {
    if (disabled || !activeCue || !onRetime) return
    event.stopPropagation()
    event.preventDefault()
    lane.current?.setPointerCapture(event.pointerId)
    onRetimeStart?.()
    const ms = edge === 'start' ? activeCue.start : activeCue.end
    setDragState({ kind: 'handle', edge, ms })
  }

  function handleLanePointerDown(event: ReactPointerEvent<HTMLDivElement>) {
    if (event.button !== 0) return
    const target = event.target as HTMLElement
    if (target.closest('button')) return
    const ms = clientXToMs(event.clientX)
    event.currentTarget.setPointerCapture(event.pointerId)
    if (!disabled && onInsertRange && (drawMode || event.shiftKey)) {
      setDragState({ kind: 'draw', anchorMs: ms, currentMs: ms })
      return
    }
    seek(ms)
    setDragState({ kind: 'seek' })
  }

  function handleLanePointerMove(event: ReactPointerEvent<HTMLDivElement>) {
    if (!dragState) return
    const ms = clientXToMs(event.clientX)
    if (dragState.kind === 'handle' && onRetime) {
      const clamped = clampEdge(dragState.edge, ms, event.altKey)
      setDragState({ ...dragState, ms: clamped })
      onRetime(dragState.edge, clamped)
    } else if (dragState.kind === 'draw') {
      setDragState({ ...dragState, currentMs: ms })
    } else if (dragState.kind === 'seek') {
      seek(ms)
    }
  }

  function handleLanePointerUp(event: ReactPointerEvent<HTMLDivElement>) {
    if (!dragState) return
    if (event.currentTarget.hasPointerCapture(event.pointerId)) {
      event.currentTarget.releasePointerCapture(event.pointerId)
    }
    if (dragState.kind === 'draw' && onInsertRange) {
      const first = Math.min(dragState.anchorMs, dragState.currentMs)
      const last = Math.max(dragState.anchorMs, dragState.currentMs)
      if (last - first >= MIN_DRAW_MS) {
        onInsertRange(first, last)
      } else {
        seek(first)
      }
    }
    setDragState(null)
  }

  const drawBox = dragState?.kind === 'draw' ? {
    first: Math.min(dragState.anchorMs, dragState.currentMs),
    last: Math.max(dragState.anchorMs, dragState.currentMs),
  } : null

  const fmt = (ms: number) => format ? format(ms, true) : `${(ms / 1000).toFixed(2)}s`

  return <div className="track waveform-track">
    <span>波形</span>
    <div
      ref={lane}
      className={`waveform-lane ${drawMode ? 'draw-mode' : ''} ${dragState ? 'dragging' : ''}`}
      onPointerDown={handleLanePointerDown}
      onPointerMove={handleLanePointerMove}
      onPointerUp={handleLanePointerUp}
      onPointerCancel={() => setDragState(null)}
    >
      {selection && <div className="waveform-selection"
        style={{ left: `${selection.left}%`, width: `${selection.width}%` }}>
        {activeCue && onRetime && !disabled && <>
          <button
            type="button"
            className="waveform-handle left"
            aria-label="拖动调整当前字幕开始时间"
            title="拖动调整开始时间（自动防重叠，按住 Alt 可自由重叠）"
            onPointerDown={(e) => handleEdgePointerDown('start', e)}
          />
          <button
            type="button"
            className="waveform-handle right"
            aria-label="拖动调整当前字幕结束时间"
            title="拖动调整结束时间（自动防重叠，按住 Alt 可自由重叠）"
            onPointerDown={(e) => handleEdgePointerDown('end', e)}
          />
        </>}
      </div>}
      {drawBox && <div
        className="waveform-draw-box"
        style={{ left: `${pct(drawBox.first)}%`, width: `${Math.max(0.4, pct(drawBox.last) - pct(drawBox.first))}%` }}
      >
        <span className="waveform-drag-tip">{fmt(drawBox.first)} – {fmt(drawBox.last)}</span>
      </div>}
      {dragState?.kind === 'handle' && <span
        className="waveform-drag-tip handle-tip"
        style={{ left: `${pct(dragState.ms)}%` }}
      >{dragState.edge === 'start' ? '起 ' : '止 '}{fmt(dragState.ms)}</span>}
      {peaks && <canvas className="waveform-canvas" ref={canvas} aria-hidden="true"/>}
      <input
        type="range"
        className="waveform-sr-range"
        min={start}
        max={end}
        step={50}
        value={Math.min(end, Math.max(start, clock))}
        aria-label="跳转音频时间"
        aria-valuetext={clockLabel}
        onChange={(event) => seek(Number(event.target.value))}
      />
      {!data && <span className="waveform-status" role="status">正在读取波形</span>}
      {data && 'failed' in data && <button type="button" className="mini waveform-retry" title={data.reason || '点击重新加载波形'} onClick={() => {
        setData(undefined)
        setRequest((value) => value + 1)
      }}>{data.reason ? `波形读取失败（${data.reason}），重试` : '波形读取失败，重试'}</button>}
    </div>
  </div>
}
