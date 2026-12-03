import { useRef, useState } from 'react'
import type { KeyboardEvent, PointerEvent as ReactPointerEvent } from 'react'
import { clampSliderValue } from './sliderMath'

export interface ScrubSliderProps {
  readonly label: string
  readonly value: number
  readonly min: number
  readonly max: number
  readonly step?: number
  readonly defaultValue?: number
  readonly unit?: string
  readonly disabled?: boolean
  readonly formatValue?: (value: number) => string
  readonly onChange: (value: number) => void
}

export function ScrubSlider({
  label,
  value,
  min,
  max,
  step = 1,
  defaultValue,
  unit = '',
  disabled = false,
  formatValue,
  onChange,
}: ScrubSliderProps) {
  const trackRef = useRef<HTMLDivElement>(null)
  const [dragging, setDragging] = useState(false)

  const range = Math.max(1e-6, max - min)
  const ratio = Math.min(1, Math.max(0, (value - min) / range))
  const displayValue = formatValue ? formatValue(value) : `${value}${unit}`
  const canReset = defaultValue !== undefined && Math.abs(value - defaultValue) > 1e-6 && !disabled

  function updateFromClientX(clientX: number) {
    const track = trackRef.current
    if (!track || disabled) return
    const rect = track.getBoundingClientRect()
    if (rect.width <= 0) return
    const nextRatio = Math.min(1, Math.max(0, (clientX - rect.left) / rect.width))
    const nextValue = clampSliderValue(min + nextRatio * range, min, max, step)
    if (nextValue !== value) onChange(nextValue)
  }

  function handlePointerDown(event: ReactPointerEvent<HTMLDivElement>) {
    if (disabled || event.button !== 0) return
    setDragging(true)
    event.currentTarget.setPointerCapture(event.pointerId)
    event.currentTarget.focus({ preventScroll: true })
    updateFromClientX(event.clientX)
  }

  function handlePointerMove(event: ReactPointerEvent<HTMLDivElement>) {
    if (!dragging) return
    updateFromClientX(event.clientX)
  }

  function handlePointerUp() {
    if (dragging) setDragging(false)
  }

  function handleKeyDown(event: KeyboardEvent<HTMLDivElement>) {
    if (disabled) return
    const mult = event.shiftKey ? 5 : 1
    let next: number | null = null
    if (event.key === 'ArrowRight' || event.key === 'ArrowUp') next = value + step * mult
    else if (event.key === 'ArrowLeft' || event.key === 'ArrowDown') next = value - step * mult
    else if (event.key === 'Home') next = min
    else if (event.key === 'End') next = max
    if (next === null) return
    event.preventDefault()
    const clamped = clampSliderValue(next, min, max, step)
    if (clamped !== value) onChange(clamped)
  }

  return <div className={`scrub-slider${disabled ? ' disabled' : ''}${dragging ? ' dragging' : ''}`}>
    <div className="scrub-slider-head">
      <span className="scrub-slider-label">{label}</span>
      {canReset && <button
        type="button"
        className="scrub-slider-reset"
        onClick={() => onChange(defaultValue)}
      >重置</button>}
    </div>
    <div className="scrub-slider-row">
      <div
        ref={trackRef}
        className="scrub-slider-track"
        role="slider"
        tabIndex={disabled ? -1 : 0}
        aria-label={label}
        aria-valuemin={min}
        aria-valuemax={max}
        aria-valuenow={value}
        aria-valuetext={displayValue}
        aria-disabled={disabled}
        onPointerDown={handlePointerDown}
        onPointerMove={handlePointerMove}
        onPointerUp={handlePointerUp}
        onPointerCancel={handlePointerUp}
        onDoubleClick={() => { if (canReset) onChange(defaultValue) }}
        onKeyDown={handleKeyDown}
      >
        <div className="scrub-slider-fill" style={{ width: `${(ratio * 100).toFixed(2)}%` }}>
          <span className="scrub-slider-thumb" aria-hidden="true"/>
        </div>
      </div>
      <span className="scrub-slider-value">{displayValue}</span>
    </div>
  </div>
}
