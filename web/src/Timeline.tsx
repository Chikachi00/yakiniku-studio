import { useEffect, useRef, useState } from 'react'
import type { CSSProperties, RefObject } from 'react'
import { Film } from 'lucide-react'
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
  onInsertRange,
}: TimelineProps) {
  const [zoom, setZoom] = useState<1 | 2 | 5>(1)
  const timeline = useRef<HTMLElement>(null)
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
  const tickSegments = 5 * zoom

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
        <div className="timeline-zoom-group" role="group" aria-label="时间轴缩放">
          {([1, 2, 5] as const).map((level) => (
            <button
              key={level}
              type="button"
              className={zoom === level ? 'tag active' : 'tag'}
              aria-pressed={zoom === level}
              title={`时间轴缩放 ${level} 倍`}
              onClick={() => setZoom(level)}
            >{level}×</button>
          ))}
        </div>
        <span className="timeline-range">{formatTime(start)} 至 {formatTime(end)}</span>
      </div>
    </div>
    <div className="timeline-scroll">
    <div className="timeline-inner" style={zoom > 1 ? { width: `${zoom * 100}%` } : undefined}>
      <div className="timeline-playhead-area" aria-hidden="true"><div className="playhead"/></div>
      <div className="axis-name">原片时间</div>
      <div className="axis">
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
        <div className={`lane ${track.kind}`}>
          {cues.filter((cue) => cue[track.kind]).map((cue) => {
            const widthPct = percentage(cue.end) - percentage(cue.start)
            return <button key={cue.id} className={`clip ${selected === cue.id ? 'selected' : ''} ${isFlagged(cue) ? 'flagged' : ''}`}
              style={{ left: `${percentage(cue.start)}%`, width: `${widthPct}%` }} title={`${formatTime(cue.start)} ${cue[track.kind]}`}
              aria-label={`${track.label}字幕 ${formatTime(cue.start)}`} tabIndex={-1} onClick={() => focus(cue, true)}>
              {widthPct * zoom >= 3.2 && <span className="clip-label">{cue[track.kind]}</span>}
            </button>
          })}
        </div>
      </div>)}
    </div>
    </div>
  </section>
}
