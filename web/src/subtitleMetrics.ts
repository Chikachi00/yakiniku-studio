export type CueReadability = {
  lines: number
  maxLineChars: number
  totalChars: number
  durationSec: number
  cps: number
  isLongLine: boolean
  isFastCps: boolean
  isSevereCps: boolean
  hasWarning: boolean
}

const DEFAULT_MAX_LINE = 24
const DEFAULT_MAX_CPS = 16
const DEFAULT_SEVERE_CPS = 20

const BREAK_AFTER = new Set(['。', '！', '？', '，', '、', '；', '：', '…', '—', '!', '?', ',', ';', ':', ' ', '\t'])
const NO_LINE_START = new Set(['。', '！', '？', '，', '、', '；', '：', '…', '」', '』', '）', '】', '》', '!', '?', ',', '.', ';', ':', ')', ']'])
const NO_LINE_END = new Set(['「', '『', '（', '【', '《', '(', '['])
const CLAUSE_STARTERS = ['但是', '不过', '因为', '所以', '然后', '而且', '可是', '或者', '如果', '虽然', '其实', '另外', 'ただ', 'でも', 'けど', 'から', 'ので']

function charWeight(ch: string): number {
  const code = ch.codePointAt(0) ?? 0
  if (code <= 0x20) return 0.35
  if (code <= 0x7e) return 0.55
  return 1
}

export function visibleCharWeight(line: string): number {
  let sum = 0
  for (const ch of line.trim()) sum += charWeight(ch)
  return Math.round(sum * 10) / 10
}

export function measureCue(
  cue: { start: number; end: number; zh: string; ja?: string },
  opts?: { maxLine?: number; maxCps?: number },
): CueReadability {
  const maxLine = opts?.maxLine ?? DEFAULT_MAX_LINE
  const maxCps = opts?.maxCps ?? DEFAULT_MAX_CPS
  const text = (cue.zh || '').trim()
  const rawLines = text ? text.split(/\r?\n/).map((l) => l.trim()).filter(Boolean) : []
  const weights = rawLines.map(visibleCharWeight)
  const maxLineChars = weights.length ? Math.max(...weights) : 0
  const totalChars = Math.round(weights.reduce((acc, w) => acc + w, 0) * 10) / 10
  const durationSec = Math.max(0.2, (cue.end - cue.start) / 1000)
  const cps = totalChars > 0 ? Math.round((totalChars / durationSec) * 10) / 10 : 0
  const isLongLine = maxLineChars > maxLine
  const isFastCps = totalChars >= 6 && cps > maxCps
  const isSevereCps = totalChars >= 6 && cps >= DEFAULT_SEVERE_CPS
  return {
    lines: rawLines.length,
    maxLineChars,
    totalChars,
    durationSec,
    cps,
    isLongLine,
    isFastCps,
    isSevereCps,
    hasWarning: isLongLine || isFastCps,
  }
}

export function unwrapSubtitle(text: string): string {
  const parts = text.split(/\r?\n/).map((line) => line.trim()).filter(Boolean)
  if (parts.length <= 1) return parts[0] || ''
  let merged = parts[0]
  for (let i = 1; i < parts.length; i++) {
    const prev = merged[merged.length - 1] || ''
    const next = parts[i][0] || ''
    const bothAscii = /[A-Za-z0-9]/.test(prev) && /[A-Za-z0-9]/.test(next)
    merged += (bothAscii ? ' ' : '') + parts[i]
  }
  return merged
}

function findBestBreakIndex(flat: string): number {
  const chars = Array.from(flat)
  if (chars.length < 4) return -1
  const prefix: number[] = [0]
  for (const ch of chars) prefix.push(prefix[prefix.length - 1] + charWeight(ch))
  const total = prefix[chars.length]
  const target = total / 2

  let bestIdx = -1
  let bestScore = -Infinity

  for (let i = 2; i <= chars.length - 2; i++) {
    const leftWeight = prefix[i]
    const rightWeight = total - leftWeight
    if (leftWeight < 2 || rightWeight < 2) continue

    const leftChar = chars[i - 1]
    const rightChar = chars[i]
    let score = -Math.abs(leftWeight - target) * 2.2

    if (BREAK_AFTER.has(leftChar)) score += leftChar === ' ' ? 7 : 10
    const rest = chars.slice(i, i + 3).join('')
    if (CLAUSE_STARTERS.some((starter) => rest.startsWith(starter))) score += 5.5
    if (NO_LINE_START.has(rightChar)) score -= 18
    if (NO_LINE_END.has(leftChar)) score -= 14
    if (/[A-Za-z0-9]/.test(leftChar) && /[A-Za-z0-9]/.test(rightChar)) score -= 22

    if (score > bestScore) {
      bestScore = score
      bestIdx = i
    }
  }
  return bestIdx
}

export function autoWrapSubtitle(text: string, maxLine = 22): string {
  const flat = unwrapSubtitle(text)
  if (!flat) return ''
  if (visibleCharWeight(flat) <= maxLine && !text.includes('\n')) return flat
  const chars = Array.from(flat)
  const idx = findBestBreakIndex(flat)
  if (idx <= 0) return flat
  const left = chars.slice(0, idx).join('').trim()
  const right = chars.slice(idx).join('').trim()
  if (!left || !right) return flat
  return `${left}\n${right}`
}
