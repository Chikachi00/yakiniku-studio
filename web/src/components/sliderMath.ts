export function clampSliderValue(raw: number, min: number, max: number, step: number): number {
  if (!Number.isFinite(raw)) return min
  const clamped = Math.min(max, Math.max(min, raw))
  const stepped = Math.round((clamped - min) / step) * step + min
  const decimals = (String(step).split('.')[1] || '').length
  return Number(Math.min(max, Math.max(min, stepped)).toFixed(decimals))
}
