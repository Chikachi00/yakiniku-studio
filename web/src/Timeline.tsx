import { useEffect, useRef, useState } from 'react'
import type { CSSProperties, RefObject } from 'react'
import { Crosshair, Film } from 'lucide-react'
import { WaveformTrack } from './WaveformTrack'

export interface TimelineCue {
  id: string
  start: number
  end: number
  ja: string
  zh: string
  flag: string
  resolved: boolean
}

export interface TimelineGap {
  id: string
  start: number
  end: number
  ja: string
  kind?: 'gap' | 'short-gap' | 'in-cue' | 'overlap' | 'turn' | 'disagreement'
}

export interface TimelineProps {
  readonly projectId: string
  readonly media: string | null
  readonly mediaRef: RefObject<HTMLMediaElement | null>
  readonly audioOnly: boolean
  readonly start: number
  readonly end: number
  readonly cues: TimelineCue[]
  readonly clock: number
  readonly selected: string
  readonly findings: TimelineGap[]
  readonly showWaveform: boolean
  readonly drawMode: boolean
  readonly busy: boolean
  readonly formatTime: (ms: number, fractions?: boolean) => string
  readonly findingLabel: (kind?: TimelineGap['kind']) => string
  readonly isFlagged: (cue: TimelineCue) => boolean
  readonly seek: (ms: number) => void
  readonly focus: (cue: TimelineGap, edit?: boolean) => void
  readonly review: (hit: TimelineGap) => void
  readonly onToggleWaveform: () => void
  readonly onToggleDrawMode: () => void
  readonly onRetimeStart: () => void
  readonly onRetime: (cueId: string, field: 'start' | 'end', nextMs: number) => void
  readonly onMoveCue?: (cueId: string, nextStartMs: number, nextEndMs: number) => void
  readonly onInsertRange: (startMs: number, endMs: number) => void
}

export function Timeline({
  projectId,
  media,
  mediaRef,
  audioOnly,
  start,
  end,
  cues,
  clock,
  selected,
  findings,
  showWaveform,
  drawMode,
  busy,
  formatTime,
  findingLabel,
  isFlagged,
  seek,
  focus,
  review,
  onToggleWaveform,
  onToggleDrawMode,
  onRetimeStart,
  onRetime,
  onMoveCue,
  onInsertRange,
}: TimelineProps) {
  const [zoom, setZoom] = useState<number>(1)
  const [dragTip, setDragTip] = useState<{ leftPct: number; label: string } | null>(null)
  const timeline = useRef<HTMLElement>(null)
  const scrollRef = useRef<HTMLDivElement>(null)
  const axisScrubbing = useRef(false)
  const suppressClipClick = useRef(false)
  const dragRef = useRef<{
    cueId: string
    mode: 'start' | 'end' | 'move'
    laneRect: DOMRect
    minStart: number
    maxEnd: number
    startMs: number
    endMs: number
    originX: number
    moved: boolean
  } | null>(null)
  const duration = Math.max(1, end - start)
  const percentage = (ms: number) => Math.min(100, Math.max(0, (ms - start) / duration * 100))
  const marker = percentage(clock)
  const hasMedia = Boolean(media)
  const audio = audioOnly && hasMedia
  const waveformVisible = hasMedia && (audio || showWaveform)
  const activeIdx = cues.findIndex((cue) => cue.id === selected)
  const active = activeIdx >= 0 ? cues[activeIdx] : undefined
  const activeRange = active ? {
    id: active.id,
    start: active.start,
    end: active.end,
    minStart: activeIdx > 0 ? Math.max(start, cues[activeIdx - 1].end) : start,
    maxEnd: activeIdx + 1 < cues.length ? Math.min(end, cues[activeIdx + 1].start) : end,
  } : undefined
  const tracks = [{ label: '日文', kind: 'ja' }, { label: '简中', kind: 'zh' }] as const
  const tickSegments = Math.max(5, Math.round(5 * zoom))

  useEffect(() => {
    const element = mediaRef.current
    const track = timeline.current
    if (!element || !track) return
    let frame = 0
    const sync = () => {
      const progress = Math.min(100, Math.max(0, (element.currentTime * 1000 - start) / duration * 100))
      track.style.setProperty('--media-position', `${progress}%`)
    }
    const stop = () => {
      cancelAnimationFrame(frame)
      frame = 0
      sync()
    }
    const tick = () => {
      sync()
      frame = element.paused || element.ended ? 0 : requestAnimationFrame(tick)
    }
    const play = () => { if (!frame) tick() }
    element.addEventListener('playing', play)
    element.addEventListener('pause', stop)
    element.addEventListener('ended', stop)
    element.addEventListener('waiting', stop)
    element.addEventListener('seeking', sync)
    element.addEventListener('seeked', sync)
    element.addEventListener('loadedmetadata', sync)
    if (!element.paused && !element.ended) play()
    return () => {
      cancelAnimationFrame(frame)
      track.style.removeProperty('--media-position')
      element.removeEventListener('playing', play)
      element.removeEventListener('pause', stop)
      element.removeEventListener('ended', stop)
      element.removeEventListener('waiting', stop)
      element.removeEventListener('seeking', sync)
      element.removeEventListener('seeked', sync)
      element.removeEventListener('loadedmetadata', sync)
    }
  }, [duration, media, mediaRef, projectId, start])

  // Keep playhead visually instant when scrubbing/seeking while paused (don't wait for video keyframe decode).
  useEffect(() => {
    const element = mediaRef.current
    const track = timeline.current
    if (!track) return
    if (!element || element.paused || element.readyState === 0) {
      track.style.setProperty('--media-position', `${marker}%`)
    }
  }, [marker, mediaRef])

  // Native non-passive wheel listener: Ctrl/Cmd+Wheel zooms timeline (never browser page!),
  // and plain/Shift wheel pans horizontally when zoomed in.
  useEffect(() => {
    const scroller = scrollRef.current
    if (!scroller) return
    const onWheel = (e: WheelEvent) => {
      if (e.ctrlKey || e.metaKey) {
        e.preventDefault()
        const delta = e.deltaY < 0 ? 0.5 : -0.5
        setZoom((cur) => Math.round(Math.min(8, Math.max(1, cur + delta)) * 10) / 10)
        return
      }
      if (scroller.scrollWidth > scroller.clientWidth + 2 && Math.abs(e.deltaY) > Math.abs(e.deltaX)) {
        e.preventDefault()
        scroller.scrollLeft += e.deltaY
      }
    }
    scroller.addEventListener('wheel', onWheel, { passive: false })
    return () => scroller.removeEventListener('wheel', onWheel)
  }, [])

  return <section className="timeline" ref={timeline} aria-label="字幕时间轴" style={{ '--cue-position': `${marker}%` } as CSSProperties}>
    <div className="panel-head">
      <h2><Film size={17}/> 时间轴</h2>
      <div className="timeline-tools">
        {hasMedia && !audio && <button type="button" className={showWaveform ? 'tag active' : 'tag'}
          aria-pressed={showWaveform} onClick={onToggleWaveform}>波形</button>}
        {waveformVisible && <button type="button" className={drawMode ? 'tag active' : 'tag'}
          aria-pressed={drawMode} disabled={busy}
          title="开启后在波形上拖选任意区间新建字幕（平时按住 Shift 拖选同样生效）"
          onClick={onToggleDrawMode}>{drawMode ? '正在框选加句（取消）' : '框选加句'}</button>}
        <div className="timeline-zoom-group" role="group" aria-label="时间轴缩放（支持 Ctrl + 滚轮缩放）" title="支持 Ctrl + 滚轮丝滑缩放">
          {([1, 2, 5] as const).map((level) => (
            <button
              key={level}
              type="button"
              className={Math.abs(zoom - level) < 0.05 ? 'tag active' : 'tag'}
              aria-pressed={Math.abs(zoom - level) < 0.05}
              title={`时间轴缩放 ${level} 倍`}
              onClick={() => setZoom(level)}
            >{level}×</button>
          ))}
          {![1, 2, 5].some((level) => Math.abs(zoom - level) < 0.05) && (
            <span className="tag active" aria-live="polite">{zoom.toFixed(1)}×</span>
          )}
          <button
            type="button"
            className="tag"
            title="放大至 3× 并居中定位到当前字幕 / 播放头"
            aria-label="聚焦当前字幕"
            onClick={() => {
              const targetMs = active ? (active.start + active.end) / 2 : clock
              const targetRatio = Math.min(1, Math.max(0, (targetMs - start) / duration))
              const nextZoom = zoom < 2.5 ? 3 : zoom
              setZoom(nextZoom)
              requestAnimationFrame(() => {
                const scroller = scrollRef.current
                if (!scroller) return
                const totalWidth = scroller.scrollWidth
                const targetX = targetRatio * totalWidth - scroller.clientWidth / 2
                scroller.scrollTo({ left: Math.max(0, targetX), behavior: 'smooth' })
              })
            }}
          ><Crosshair size={12}/> 聚焦</button>
        </div>
        <span className="timeline-range">{formatTime(start)} 至 {formatTime(end)}</span>
      </div>
    </div>
    <div
      ref={scrollRef}
      className="timeline-scroll"
    >
    <div className="timeline-inner" style={zoom > 1 ? { width: `${zoom * 100}%` } : undefined}>
      <div className="timeline-playhead-area" aria-hidden="true"><div className="playhead"/></div>
      <div className="axis-name">原片时间</div>
      <div
        className="axis"
        title="点击或拖动时间标尺跳转视频位置"
        onPointerDown={(e) => {
          if (e.button !== 0 || (e.target as HTMLElement).tagName === 'INPUT') return
          const rect = e.currentTarget.getBoundingClientRect()
          if (rect.width <= 0) return
          axisScrubbing.current = true
          e.currentTarget.setPointerCapture(e.pointerId)
          const ratio = Math.min(1, Math.max(0, (e.clientX - rect.left) / rect.width))
          seek(Math.round(start + ratio * duration))
        }}
        onPointerMove={(e) => {
          if (!axisScrubbing.current) return
          const rect = e.currentTarget.getBoundingClientRect()
          if (rect.width <= 0) return
          const ratio = Math.min(1, Math.max(0, (e.clientX - rect.left) / rect.width))
          seek(Math.round(start + ratio * duration))
        }}
        onPointerUp={(e) => {
          if (!axisScrubbing.current) return
          axisScrubbing.current = false
          if (e.currentTarget.hasPointerCapture(e.pointerId)) {
            e.currentTarget.releasePointerCapture(e.pointerId)
          }
        }}
        onPointerCancel={() => { axisScrubbing.current = false }}
      >
        {Array.from({ length: tickSegments + 1 }, (_, i) => (
          <span key={i} style={{ left: `${(i / tickSegments) * 100}%` }}>{formatTime(start + duration * i / tickSegments)}</span>
        ))}
        <div className="axis-dots" aria-hidden="true">
          {Array.from({ length: tickSegments * 4 }, (_, i) => (
            <i key={i} className={i % 4 === 0 ? 'major' : 'minor'} style={{ left: `${(i / (tickSegments * 4)) * 100}%` }}/>
          ))}
        </div>
        {!waveformVisible && <input type="range" min={start} max={end} step={50} value={Math.min(end, Math.max(start, clock))} aria-label="跳转原片时间" aria-valuetext={formatTime(clock, true)} onChange={(e) => seek(Number(e.target.value))}/>}
      </div>
      {waveformVisible && <WaveformTrack
        key={projectId}
        projectId={projectId}
        start={start}
        end={end}
        clock={clock}
        clockLabel={formatTime(clock, true)}
        seek={seek}
        format={formatTime}
        drawMode={drawMode}
        disabled={busy}
        selection={active && { left: percentage(active.start), width: Math.max(0.25, percentage(active.end) - percentage(active.start)) }}
        activeCue={activeRange}
        onRetimeStart={onRetimeStart}
        onRetime={active ? (field, nextMs) => onRetime(active.id, field, nextMs) : undefined}
        onInsertRange={onInsertRange}
      />}
      {audio && findings.length > 0 && <div className="track">
        <span>疑点</span>
        <div className="lane dialogue-lane">
          {findings.map((hit) => <button type="button" key={hit.id}
            className={`dialogue-marker ${hit.kind || 'gap'} ${hit.id === selected ? 'selected' : ''}`}
            style={{ left: `${percentage(hit.start)}%`, width: `${percentage(hit.end) - percentage(hit.start)}%` }}
            title={`${findingLabel(hit.kind)} ${formatTime(hit.start, true)}`} aria-label={`回听${findingLabel(hit.kind)} ${formatTime(hit.start, true)}`}
            tabIndex={-1} onClick={() => review(hit)}/>)}
        </div>
      </div>}
      {tracks.map((track) => <div className="track" key={track.kind}>
        <span>{track.label}</span>
        <div
          className={`lane ${track.kind}`}
          onDoubleClick={(e) => {
            if (busy || (e.target as HTMLElement).closest('.clip')) return
            const rect = e.currentTarget.getBoundingClientRect()
            if (rect.width <= 0) return
            const ratio = Math.min(1, Math.max(0, (e.clientX - rect.left) / rect.width))
            const clickMs = Math.round(start + ratio * duration)
            const nextEnd = Math.min(end, clickMs + 1500)
            if (nextEnd - clickMs >= 200) onInsertRange(clickMs, nextEnd)
          }}
        >
          {dragTip && track.kind === 'ja' && (
            <div className="timeline-drag-tip" style={{ left: `${dragTip.leftPct}%` }} aria-live="polite">
              {dragTip.label}
            </div>
          )}
          {cues.filter((cue) => cue[track.kind]).map((cue) => {
            const widthPct = percentage(cue.end) - percentage(cue.start)
            const isSelected = selected === cue.id
            const beginDrag = (mode: 'start' | 'end' | 'move') => (e: React.PointerEvent<HTMLElement>) => {
              if (busy) return
              if (mode !== 'move') {
                e.stopPropagation()
                e.preventDefault()
              } else if (!isSelected || !onMoveCue) {
                return
              }
              const lane = e.currentTarget.closest('.lane')
              if (!lane) return
              const laneRect = lane.getBoundingClientRect()
              const idx = cues.findIndex((c) => c.id === cue.id)
              const minStart = idx > 0 ? Math.max(start, cues[idx - 1].end) : start
              const maxEnd = idx >= 0 && idx + 1 < cues.length ? Math.min(end, cues[idx + 1].start) : end
              dragRef.current = {
                cueId: cue.id,
                mode,
                laneRect,
                minStart,
                maxEnd,
                startMs: cue.start,
                endMs: cue.end,
                originX: e.clientX,
                moved: mode !== 'move',
              }
              if (mode !== 'move') onRetimeStart()
              e.currentTarget.setPointerCapture(e.pointerId)
            }
            const moveDrag = (e: React.PointerEvent<HTMLElement>) => {
              const drag = dragRef.current
              if (!drag || drag.cueId !== cue.id || drag.laneRect.width <= 0) return
              if (drag.mode === 'move') {
                if (!drag.moved && Math.abs(e.clientX - drag.originX) < 5) return
                if (!drag.moved) {
                  drag.moved = true
                  onRetimeStart()
                }
                const deltaMs = Math.round(((e.clientX - drag.originX) / drag.laneRect.width) * duration)
                const len = drag.endMs - drag.startMs
                const clampedStart = Math.min(drag.maxEnd - len, Math.max(drag.minStart, drag.startMs + deltaMs))
                const clampedEnd = clampedStart + len
                onMoveCue?.(drag.cueId, clampedStart, clampedEnd)
                setDragTip({
                  leftPct: percentage((clampedStart + clampedEnd) / 2),
                  label: `${formatTime(clampedStart, true)} → ${formatTime(clampedEnd, true)}`,
                })
                return
              }
              e.stopPropagation()
              const ratio = Math.min(1, Math.max(0, (e.clientX - drag.laneRect.left) / drag.laneRect.width))
              const rawMs = Math.round(start + ratio * duration)
              const clamped = drag.mode === 'start'
                ? Math.min(drag.endMs - 150, Math.max(drag.minStart, rawMs))
                : Math.max(drag.startMs + 150, Math.min(drag.maxEnd, rawMs))
              onRetime(drag.cueId, drag.mode, clamped)
              const nextStart = drag.mode === 'start' ? clamped : drag.startMs
              const nextEnd = drag.mode === 'end' ? clamped : drag.endMs
              setDragTip({
                leftPct: percentage(clamped),
                label: `${formatTime(clamped, true)} · ${((nextEnd - nextStart) / 1000).toFixed(2)}s`,
              })
            }
            const endDrag = (e: React.PointerEvent<HTMLElement>) => {
              const drag = dragRef.current
              if (!drag) return
              if (drag.moved) suppressClipClick.current = true
              if (drag.mode !== 'move') e.stopPropagation()
              dragRef.current = null
              setDragTip(null)
              if (e.currentTarget.hasPointerCapture(e.pointerId)) {
                e.currentTarget.releasePointerCapture(e.pointerId)
              }
            }
            return <button key={cue.id} className={`clip ${isSelected ? 'selected' : ''} ${isFlagged(cue) ? 'flagged' : ''}`}
              style={{ left: `${percentage(cue.start)}%`, width: `${widthPct}%` }} title={`${formatTime(cue.start)} ${cue[track.kind]}`}
              aria-label={`${track.label}字幕 ${formatTime(cue.start)}`} tabIndex={-1}
              onPointerDown={beginDrag('move')} onPointerMove={moveDrag} onPointerUp={endDrag} onPointerCancel={endDrag}
              onClick={() => {
                if (suppressClipClick.current) {
                  suppressClipClick.current = false
                  return
                }
                focus(cue, true)
              }}>
              {isSelected && !busy && <span className="clip-edge start" title="拖动调整开始时间"
                onPointerDown={beginDrag('start')} onPointerMove={moveDrag} onPointerUp={endDrag} onPointerCancel={endDrag}/>}
              {widthPct * zoom >= 3.2 && <span className="clip-label">{cue[track.kind]}</span>}
              {isSelected && !busy && <span className="clip-edge end" title="拖动调整结束时间"
                onPointerDown={beginDrag('end')} onPointerMove={moveDrag} onPointerUp={endDrag} onPointerCancel={endDrag}/>}
            </button>
          })}
        </div>
      </div>)}
    </div>
    </div>
  </section>
}
