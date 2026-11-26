import { useRef, useState } from 'react'
import type { PointerEvent } from 'react'

export type MangaBox = [number, number, number, number]
type Point = [number, number]

export function boxPosition([left, top, right, bottom]: MangaBox, [width, height]: Point) {
  return {
    left: `${left / width * 100}%`,
    top: `${top / height * 100}%`,
    width: `${(right - left) / width * 100}%`,
    height: `${(bottom - top) / height * 100}%`,
  }
}

export function MangaRegionDrawing({ size, boxes, disabled, onDraw }: {
  size: Point
  boxes: MangaBox[]
  disabled: boolean
  onDraw: (box: MangaBox) => void
}) {
  const start = useRef<{ point: Point; pointer: number } | null>(null)
  const [active, setActive] = useState<MangaBox>()

  function point(event: PointerEvent<HTMLDivElement>): Point {
    const bounds = event.currentTarget.getBoundingClientRect()
    const x = Math.max(0, Math.min(1, (event.clientX - bounds.left) / bounds.width))
    const y = Math.max(0, Math.min(1, (event.clientY - bounds.top) / bounds.height))
    return [Math.round(x * size[0]), Math.round(y * size[1])]
  }

  function currentBox(event: PointerEvent<HTMLDivElement>): MangaBox | undefined {
    if (start.current?.pointer !== event.pointerId) return
    const [x, y] = point(event)
    const [firstX, firstY] = start.current.point
    return [Math.min(x, firstX), Math.min(y, firstY), Math.max(x, firstX), Math.max(y, firstY)]
  }

  function cancel() {
    start.current = null
    setActive(undefined)
  }

  return <div className="manga-draw-layer" aria-label="日文原图画框区域"
    onPointerDown={(event) => {
      if (disabled || event.button !== 0 || start.current) return
      start.current = { point: point(event), pointer: event.pointerId }
      event.currentTarget.setPointerCapture(event.pointerId)
    }}
    onPointerMove={(event) => {
      const box = currentBox(event)
      if (box) setActive(box)
    }}
    onPointerUp={(event) => {
      const box = currentBox(event)
      if (!box) return
      cancel()
      if (box[2] - box[0] >= 24 && box[3] - box[1] >= 24) onDraw(box)
    }}
    onLostPointerCapture={cancel}
    onPointerCancel={cancel}
  >
    {boxes.map((box, index) => <span key={index} className="manga-drawn-box" style={boxPosition(box, size)}>
      {index + 1}
    </span>)}
    {active && <span className="manga-drawn-box active" style={boxPosition(active, size)}/>}
  </div>
}
