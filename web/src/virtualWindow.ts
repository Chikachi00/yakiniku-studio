export const VIRTUAL_THRESHOLD = 80
export const DEFAULT_ROW_HEIGHT = 76
export const DEFAULT_OVERSCAN = 8

export interface VirtualWindow {
  startIndex: number
  endIndex: number
  padTop: number
  padBottom: number
}

export function computeVirtualWindow(
  total: number,
  scrollTop: number,
  viewportHeight: number,
  itemHeight = DEFAULT_ROW_HEIGHT,
  overscan = DEFAULT_OVERSCAN,
): VirtualWindow {
  if (total <= VIRTUAL_THRESHOLD) {
    return { startIndex: 0, endIndex: total, padTop: 0, padBottom: 0 }
  }
  const safeHeight = Math.max(itemHeight, viewportHeight || 420)
  const rawStart = Math.floor(Math.max(0, scrollTop) / itemHeight)
  const visibleCount = Math.ceil(safeHeight / itemHeight)
  const startIndex = Math.max(0, rawStart - overscan)
  const endIndex = Math.min(total, rawStart + visibleCount + overscan)
  return {
    startIndex,
    endIndex,
    padTop: startIndex * itemHeight,
    padBottom: Math.max(0, (total - endIndex) * itemHeight),
  }
}
