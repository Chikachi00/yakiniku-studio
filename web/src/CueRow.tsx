import { memo } from 'react'
import { Flag, Play } from 'lucide-react'
import type { CueReadability } from './subtitleMetrics'

export interface CueRowItem {
  id: string
  start: number
  end: number
  ja: string
  zh: string
  speaker: string
  segment_type?: 'dialogue' | 'lyric'
}

export interface CueRowProps {
  readonly cue: CueRowItem
  readonly selected: boolean
  readonly playing?: boolean
  readonly isFlagged: boolean
  readonly metric?: CueReadability
  readonly oshiColor?: string
  readonly timeLabel: string
  readonly onSelect: (cue: CueRowItem) => void
}

export const CueRow = memo(function CueRow({
  cue,
  selected,
  playing = false,
  isFlagged,
  metric,
  oshiColor,
  timeLabel,
  onSelect,
}: CueRowProps) {
  return <button
    id={`cue-${cue.id}`}
    className={`cue ${selected ? 'current' : ''} ${playing ? 'speaking' : ''}`}
    title="点击原地编辑字幕"
    onClick={() => onSelect(cue)}
  >
    <span className="cue-time">
      {timeLabel}
      {cue.segment_type === 'lyric' && <span className="cue-lyric-badge" title="歌词唱段">♪</span>}
      {isFlagged && <Flag size={12} aria-label="待复核"/>}
      {metric?.isLongLine && <span className="cue-metric-badge" title={`单行最宽 ${metric.maxLineChars} 字`}>{Math.round(metric.maxLineChars)}字</span>}
      {metric?.isFastCps && <span className={`cue-metric-badge ${metric.isSevereCps ? 'severe' : ''}`} title={`语速 ${metric.cps} 字/秒`}>{metric.cps}/s</span>}
    </span>
    <span className="cue-text">
      {cue.speaker && (
        <span
          className="cue-speaker"
          style={oshiColor ? { borderLeft: `3px solid ${oshiColor}`, paddingLeft: 6 } : undefined}
        >
          {cue.speaker}
        </span>
      )}
      <strong>{cue.zh || '待填中文'}</strong>
      <span lang="ja">{cue.ja}</span>
    </span>
    {(selected || playing) && <Play size={12} className="cue-play" fill="currentColor"/>}
  </button>
})
