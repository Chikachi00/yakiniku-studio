import test from 'node:test'
import assert from 'node:assert/strict'
import { autoWrapSubtitle, measureCue, unwrapSubtitle, visibleCharWeight } from '../src/subtitleMetrics.ts'
import { clampSplitPct, resolveInitialTheme } from '../src/hooks/useStudioPreferences.ts'
import { MAX_HISTORY_ENTRIES, pushHistoryEntry } from '../src/hooks/useCueHistory.ts'
import { computeVirtualWindow, VIRTUAL_THRESHOLD } from '../src/virtualWindow.ts'
import { clampSliderValue } from '../src/components/sliderMath.ts'
import { normalizeEngineUrl, resolveApiUrl } from '../src/engineConfig.ts'

test('subtitleMetrics measures CJK width, CPS, and natural wrapping', () => {
  assert.equal(visibleCharWeight('你好世界'), 4)
  assert.ok(visibleCharWeight('Hi 世界') < 4)

  const longFast = measureCue({
    start: 0,
    end: 1000,
    zh: '这是一句特别长而且语速非常快的中文字幕测试用来验证超宽和高速告警',
  })
  assert.equal(longFast.isLongLine, true)
  assert.equal(longFast.isFastCps, true)
  assert.equal(longFast.isSevereCps, true)
  assert.equal(longFast.hasWarning, true)

  const wrapped = autoWrapSubtitle('今天天气真不错，我们一起去海边散步吧！', 12)
  assert.equal(wrapped.includes('\n'), true)
  assert.equal(unwrapSubtitle(wrapped), '今天天气真不错，我们一起去海边散步吧！')
})

test('clampSplitPct keeps split pane ratio within 40-72%', () => {
  assert.equal(clampSplitPct(10), 40)
  assert.equal(clampSplitPct(95), 72)
  assert.equal(clampSplitPct(Number.NaN), 58)
  assert.equal(clampSplitPct(54.34), 54.3)
})

test('pushHistoryEntry caps undo stack at 50 entries FIFO', () => {
  let stack: { cues: number[]; dirty: string[] }[] = []
  for (let i = 0; i < 60; i++) {
    stack = pushHistoryEntry(stack, { cues: [i], dirty: [`u${i}`] })
  }
  assert.equal(stack.length, MAX_HISTORY_ENTRIES)
  assert.deepEqual(stack[0].cues, [10])
  assert.deepEqual(stack[stack.length - 1].cues, [59])
})

test('computeVirtualWindow bypasses small lists and slices large cue lists accurately', () => {
  const small = computeVirtualWindow(VIRTUAL_THRESHOLD, 300, 420)
  assert.deepEqual(small, { startIndex: 0, endIndex: VIRTUAL_THRESHOLD, padTop: 0, padBottom: 0 })

  const mid = computeVirtualWindow(1000, 7600, 456, 76, 8)
  assert.equal(mid.startIndex, 92)
  assert.equal(mid.endIndex, 114)
  assert.equal(mid.padTop, 92 * 76)
  assert.equal(mid.padBottom, (1000 - 114) * 76)
})

test('clampSliderValue clamps bounds and snaps to fractional steps', () => {
  assert.equal(clampSliderValue(-5, 0, 8, 0.5), 0)
  assert.equal(clampSliderValue(12, 0, 8, 0.5), 8)
  assert.equal(clampSliderValue(2.3, 0, 8, 0.5), 2.5)
  assert.equal(clampSliderValue(Number.NaN, 14, 72, 1), 14)
})

test('resolveApiUrl prefixes companion engine URL and appends token for media URLs', () => {
  assert.equal(normalizeEngineUrl('127.0.0.1:8765/'), 'http://127.0.0.1:8765')
  assert.equal(resolveApiUrl('/api/library', '', 'tok123', false), '/api/library')
  assert.equal(resolveApiUrl('/api/library', 'http://127.0.0.1:8765/', 'tok123', false), 'http://127.0.0.1:8765/api/library')
  assert.equal(
    resolveApiUrl('/api/media/abc?track=1', 'http://127.0.0.1:8765', 'tok 123', true),
    'http://127.0.0.1:8765/api/media/abc?track=1&token=tok%20123',
  )
})

test('resolveInitialTheme follows system prefers-color-scheme with light default unless manually overridden', () => {
  assert.equal(resolveInitialTheme(null, false), 'light')
  assert.equal(resolveInitialTheme(null, true), 'dark')
  assert.equal(resolveInitialTheme('light', true), 'light')
  assert.equal(resolveInitialTheme('dark', false), 'dark')
})
