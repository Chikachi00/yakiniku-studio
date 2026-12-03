import { useEffect, useState } from 'react'
import type { RefObject } from 'react'
import { CueRow } from './CueRow'
import type { CueRowItem } from './CueRow'
import type { CueReadability } from './subtitleMetrics'
import { computeVirtualWindow, DEFAULT_ROW_HEIGHT, VIRTUAL_THRESHOLD } from './virtualWindow'

export interface VirtualCueListProps<TCue extends CueRowItem> {
  readonly cues: TCue[]
  readonly selectedId: string
  readonly containerRef: RefObject<HTMLDivElement | null>
  readonly isFlagged: (cue: TCue) => boolean
  readonly getMetric: (cueId: string) => CueReadability | undefined
  readonly getOshiColor: (cue: TCue) => string | undefined
  readonly formatTime: (ms: number) => string
  readonly onSelect: (cue: CueRowItem) => void
}

export function VirtualCueList<TCue extends CueRowItem>({
  cues,
  selectedId,
  containerRef,
  isFlagged,
  getMetric,
  getOshiColor,
  formatTime,
  onSelect,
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
    if (!el || !selectedId || !virtualized) return
    const idx = cues.findIndex((c) => c.id === selectedId)
    if (idx < 0) return
    const rowTop = idx * DEFAULT_ROW_HEIGHT
    const rowBottom = rowTop + DEFAULT_ROW_HEIGHT
    if (rowTop < el.scrollTop) {
      el.scrollTop = Math.max(0, rowTop - DEFAULT_ROW_HEIGHT)
    } else if (rowBottom > el.scrollTop + el.clientHeight) {
      el.scrollTop = Math.max(0, rowBottom - el.clientHeight + DEFAULT_ROW_HEIGHT)
    }
  }, [containerRef, cues, selectedId, virtualized])

  const win = computeVirtualWindow(cues.length, scrollTop, viewportHeight)
  const slice = cues.slice(win.startIndex, win.endIndex)

  return <>
    {win.padTop > 0 && <div className="cue-virtual-spacer" style={{ height: win.padTop }} aria-hidden="true"/>}
    {slice.map((cue) => (
      <CueRow
        key={cue.id}
        cue={cue}
        selected={cue.id === selectedId}
        isFlagged={isFlagged(cue)}
        metric={getMetric(cue.id)}
        oshiColor={getOshiColor(cue)}
        timeLabel={formatTime(cue.start)}
        onSelect={onSelect}
      />
    ))}
    {win.padBottom > 0 && <div className="cue-virtual-spacer" style={{ height: win.padBottom }} aria-hidden="true"/>}
  </>
}
