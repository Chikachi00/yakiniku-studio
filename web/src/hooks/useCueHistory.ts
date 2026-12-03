import { useRef, useState } from 'react'

export interface HistoryEntry<TCue> {
  cues: TCue[]
  dirty: string[]
}

export const MAX_HISTORY_ENTRIES = 50

export function pushHistoryEntry<TCue>(
  stack: HistoryEntry<TCue>[],
  entry: HistoryEntry<TCue>,
  limit = MAX_HISTORY_ENTRIES,
): HistoryEntry<TCue>[] {
  return [...stack.slice(-(limit - 1)), entry]
}

export function useCueHistory<TCue>() {
  const [undoStack, setUndoStack] = useState<HistoryEntry<TCue>[]>([])
  const [redoStack, setRedoStack] = useState<HistoryEntry<TCue>[]>([])
  const lastEditMeta = useRef<{ cueId: string; ts: number }>({ cueId: '', ts: 0 })

  function pushUndoSnapshot(cuesSnapshot: TCue[], dirtySnapshot: string[]) {
    setUndoStack((prev) => pushHistoryEntry(prev, { cues: cuesSnapshot, dirty: dirtySnapshot }))
    setRedoStack([])
  }

  function recordCueEdit(cueId: string, cuesSnapshot: TCue[], dirtySnapshot: string[], mergeWindowMs = 600) {
    const now = Date.now()
    const sameRecent = lastEditMeta.current.cueId === cueId && now - lastEditMeta.current.ts < mergeWindowMs
    if (!sameRecent) {
      pushUndoSnapshot(cuesSnapshot, dirtySnapshot)
    }
    lastEditMeta.current = { cueId, ts: now }
  }

  function clearHistory() {
    setUndoStack([])
    setRedoStack([])
    lastEditMeta.current = { cueId: '', ts: 0 }
  }

  function popUndo(currentCues: TCue[], currentDirty: string[]): HistoryEntry<TCue> | null {
    if (!undoStack.length) return null
    const prevEntry = undoStack[undoStack.length - 1]
    setUndoStack((stack) => stack.slice(0, -1))
    setRedoStack((stack) => pushHistoryEntry(stack, { cues: currentCues, dirty: currentDirty }))
    lastEditMeta.current = { cueId: '', ts: 0 }
    return prevEntry
  }

  function popRedo(currentCues: TCue[], currentDirty: string[]): HistoryEntry<TCue> | null {
    if (!redoStack.length) return null
    const nextEntry = redoStack[redoStack.length - 1]
    setRedoStack((stack) => stack.slice(0, -1))
    setUndoStack((stack) => pushHistoryEntry(stack, { cues: currentCues, dirty: currentDirty }))
    lastEditMeta.current = { cueId: '', ts: 0 }
    return nextEntry
  }

  return {
    undoStack,
    redoStack,
    canUndo: undoStack.length > 0,
    canRedo: redoStack.length > 0,
    pushUndoSnapshot,
    recordCueEdit,
    clearHistory,
    popUndo,
    popRedo,
  }
}
