import { useEffect, useRef, useState } from 'react'

type Waveform = { peaks: number[] } | { failed: true }

type Props = {
  projectId: string
  start: number
  end: number
  clock: number
  clockLabel: string
  marker: number
  selection?: { left: number; width: number }
  seek: (ms: number) => void
}

export function WaveformTrack({ projectId, start, end, clock, clockLabel, marker, selection, seek }: Props) {
  const [request, setRequest] = useState(0)
  const [data, setData] = useState<Waveform>()
  const canvas = useRef<HTMLCanvasElement>(null)

  useEffect(() => {
    const controller = new AbortController()
    async function load() {
      try {
        const response = await fetch(`/api/projects/${projectId}/waveform`, { signal: controller.signal })
        if (!response.ok) throw new Error('Waveform unavailable')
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
      const bars = Math.min(peaks.length, Math.max(1, Math.floor(width / 2)))
      const spacing = width / bars
      context.strokeStyle = getComputedStyle(element).color
      context.lineWidth = Math.min(2, spacing * 0.65)
      context.beginPath()
      for (let i = 0; i < bars; i++) {
        const first = Math.floor(i * peaks.length / bars)
        const last = Math.floor((i + 1) * peaks.length / bars)
        const peak = Math.max(...peaks.slice(first, last))
        const amplitude = Math.max(0.5, Math.sqrt(peak / 1000) * (height / 2 - 4))
        const x = (i + 0.5) * spacing
        context.moveTo(x, height / 2 - amplitude)
        context.lineTo(x, height / 2 + amplitude)
      }
      context.stroke()
    }

    const observer = new ResizeObserver(draw)
    observer.observe(element)
    draw()
    return () => observer.disconnect()
  }, [peaks])

  return <div className="track waveform-track">
    <span>波形</span>
    <div className="waveform-lane">
      {selection && <div className="waveform-selection" aria-hidden="true"
        style={{ left: `${selection.left}%`, width: `${selection.width}%` }}/>}
      {peaks && <canvas className="waveform-canvas" ref={canvas} aria-hidden="true"/>}
      <input type="range" min={start} max={end} step={50}
        value={Math.min(end, Math.max(start, clock))} aria-label="跳转音频时间" aria-valuetext={clockLabel}
        onChange={(event) => seek(Number(event.target.value))}/>
      <div className="playhead" style={{ left: `${marker}%` }} aria-hidden="true"/>
      {!data && <span className="waveform-status" role="status">正在读取波形</span>}
      {data && 'failed' in data && <button type="button" className="mini waveform-retry" onClick={() => {
        setData(undefined)
        setRequest((value) => value + 1)
      }}>波形读取失败，重试</button>}
    </div>
  </div>
}
