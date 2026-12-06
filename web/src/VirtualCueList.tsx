import { useEffect, useState } from 'react'
import type { ReactNode, RefObject } from 'react'
import { CueRow } from './CueRow'
import type { CueRowItem } from './CueRow'
import type { CueReadability } from './subtitleMetrics'
import { computeVirtualWindow, DEFAULT_ROW_HEIGHT, VIRTUAL_THRESHOLD } from './virtualWindow'

export interface VirtualCueListProps<TCue extends CueRowItem> {
  readonly cues: TCue[]
  readonly selectedId: string
  readonly playingId?: string
  readonly followPlayhead?: boolean
  readonly editingId?: string
  readonly containerRef: RefObject<HTMLDivElement | null>
  readonly isFlagged: (cue: TCue) => boolean
  readonly getMetric: (cueId: string) => CueReadability | undefined
  readonly getOshiColor: (cue: TCue) => string | undefined
  readonly formatTime: (ms: number) => string
  readonly onSelect: (cue: CueRowItem) => void
  readonly renderInlineEditor?: (cue: TCue) => ReactNode
}

export function VirtualCueList<TCue extends CueRowItem>({
  cues,
  selectedId,
  playingId,
  followPlayhead = false,
  editingId,
  containerRef,
  isFlagged,
  getMetric,
  getOshiColor,
  formatTime,
  onSelect,
  renderInlineEditor,
}: VirtualCueListProps<TCue>) {
  const [scrollTop, setScrollTop] = useState(0)
  const [viewportHeight, setViewportHeight] = useState(420)
  const virtualized = cues.length > VIRTUAL_THRESHOLD

  useEffect(() => {
    const el = containerRef.current
    if (!el || !virtualized) return
    const updateSize = () => setViewportHeight(el.clientHeight || 420)
    const onScroll = () => setScrollTop(el.scrollTop)
    updateSize()
    onScroll()
    el.addEventListener('scroll', onScroll, { passive: true })
    const observer = new ResizeObserver(updateSize)
    observer.observe(el)
    return () => {
      el.removeEventListener('scroll', onScroll)
      observer.disconnect()
    }
  }, [containerRef, virtualized])

  // Keep keyboard/timeline selected cue scrolled into view even when virtualized.
  useEffect(() => {
    const el = containerRef.current
    if (!el || !selectedId) return
    if (virtualized) {
      const idx = cues.findIndex((c) => c.id === selectedId)
      if (idx < 0) return
      const rowTop = idx * DEFAULT_ROW_HEIGHT
      const rowBottom = rowTop + DEFAULT_ROW_HEIGHT
      if (rowTop < el.scrollTop) {
        el.scrollTop = Math.max(0, rowTop - DEFAULT_ROW_HEIGHT)
      } else if (rowBottom > el.scrollTop + el.clientHeight) {
        el.scrollTop = Math.max(0, rowBottom - el.clientHeight + DEFAULT_ROW_HEIGHT)
      }
      return
    }
    const target = el.querySelector<HTMLElement>(`#cue-${CSS.escape(selectedId)}`)
    target?.scrollIntoView({ block: 'nearest' })
  }, [containerRef, cues, selectedId, editingId, virtualized])

  // Follow playhead smoothly both during playback and when scrubbing/dragging the timeline.
  useEffect(() => {
    const el = containerRef.current
    if (!el || !followPlayhead || !playingId) return
    const activeTag = document.activeElement?.tagName
    if (activeTag === 'TEXTAREA' || activeTag === 'INPUT') return
    const idx = cues.findIndex((c) => c.id === playingId)
    if (idx < 0) return
    if (virtualized) {
      const rowTop = idx * DEFAULT_ROW_HEIGHT
      const rowBottom = rowTop + DEFAULT_ROW_HEIGHT
      if (rowTop < el.scrollTop + DEFAULT_ROW_HEIGHT || rowBottom > el.scrollTop + el.clientHeight - DEFAULT_ROW_HEIGHT) {
        const centered = Math.max(0, rowTop - el.clientHeight / 2 + DEFAULT_ROW_HEIGHT / 2)
        const jumpDistance = Math.abs(centered - el.scrollTop)
        el.scrollTo({ top: centered, behavior: jumpDistance > el.clientHeight * 1.5 ? 'auto' : 'smooth' })
      }
      return
    }
    const target = el.querySelector<HTMLElement>(`#cue-${CSS.escape(playingId)}`)
    target?.scrollIntoView({ block: 'center', behavior: 'smooth' })
  }, [containerRef, cues, playingId, followPlayhead, virtualized])

  const win = computeVirtualWindow(cues.length, scrollTop, viewportHeight)
  const slice = cues.slice(win.startIndex, win.endIndex)

  return <>
    {win.padTop > 0 && <div className="cue-virtual-spacer" style={{ height: win.padTop }} aria-hidden="true"/>}
    {slice.map((cue) => {
      if (editingId && cue.id === editingId && renderInlineEditor) {
        return <div key={cue.id} id={`cue-${cue.id}`} className="inline-cue-editor-slot">
          {renderInlineEditor(cue)}
        </div>
      }
      return <CueRow
        key={cue.id}
        cue={cue}
        selected={cue.id === selectedId}
        playing={Boolean(playingId && cue.id === playingId)}
        isFlagged={isFlagged(cue)}
        metric={getMetric(cue.id)}
        oshiColor={getOshiColor(cue)}
        timeLabel={formatTime(cue.start)}
        onSelect={onSelect}
      />
    })}
    {win.padBottom > 0 && <div className="cue-virtual-spacer" style={{ height: win.padBottom }} aria-hidden="true"/>}
  </>
}
