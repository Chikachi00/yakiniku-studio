import { Check, Flag, GitMerge, Music, Play, RefreshCw, Scissors, Sparkles, Trash2, X } from 'lucide-react'
import { autoWrapSubtitle, unwrapSubtitle } from './subtitleMetrics'
import type { CueReadability } from './subtitleMetrics'

export interface EditableCue {
  id: string
  start: number
  end: number
  ja: string
  zh: string
  note: string
  speaker: string
  segment_type?: 'dialogue' | 'lyric'
  flag: string
  resolved: boolean
  suggestion?: { ja: string; zh: string } | null
}

export interface SemanticIssue {
  kind: string
  detail: string
  related?: string
}

export interface CueTermHint {
  source: string
  suggested: string
  terms: { ja: string; zh: string }[]
}

export interface CueEditorProps {
  readonly cue: EditableCue
  readonly nextCue?: EditableCue
  readonly allCues: EditableCue[]
  readonly audioOnly: boolean
  readonly hasMedia: boolean
  readonly clock: number
  readonly busy: boolean
  readonly localTranslation: boolean
  readonly cloudTranslation: boolean
  readonly cloudModel?: string
  readonly speakers: string[]
  readonly readability?: CueReadability
  readonly termHint?: CueTermHint | null
  readonly semanticHints: SemanticIssue[]
  readonly suggestion?: { ja: string; zh: string } | null
  readonly formatTime: (ms: number, fractions?: boolean) => string
  readonly parseTimeInput: (raw: string) => number | null
  readonly onChange: (id: string, patch: Partial<EditableCue>) => void
  readonly onAdjustTime: (cue: EditableCue, field: 'start' | 'end', nextMs: number) => void
  readonly onPreviewWindow: (startMs: number, endMs: number) => void
  readonly onBeginSplit: (cue: EditableCue) => void
  readonly onRetranslate: (ids: string[], provider: 'local' | 'cloud') => void
  readonly onMergeNext: (cue: EditableCue, next: EditableCue) => void
  readonly onDelete: (cue: EditableCue) => void
  readonly onOpenNeighbor: (cue: EditableCue) => void
  readonly onResolveAndNext: () => void
  readonly onOpenGeminiReview: (cue: EditableCue) => void
  readonly onClose: () => void
}

export function CueEditor({
  cue,
  nextCue,
  allCues,
  audioOnly,
  hasMedia,
  clock,
  busy,
  localTranslation,
  cloudTranslation,
  cloudModel,
  speakers,
  readability,
  termHint,
  semanticHints,
  suggestion,
  formatTime,
  parseTimeInput,
  onChange,
  onAdjustTime,
  onPreviewWindow,
  onBeginSplit,
  onRetranslate,
  onMergeNext,
  onDelete,
  onOpenNeighbor,
  onResolveAndNext,
  onOpenGeminiReview,
  onClose,
}: CueEditorProps) {
  return <div className="editor" aria-label="编辑字幕">
    <div className="edit-head">
      <strong>编辑字幕</strong>
      <span>{formatTime(cue.start, true)}</span>
      {!audioOnly && <button
        type="button"
        className={`mini ${cue.segment_type === 'lyric' ? 'lyric-on' : ''}`}
        disabled={busy}
        title="切换当前字幕类型：歌词唱段（诗意译风 + ♪ 样式）或 MC/对白"
        onClick={() => onChange(cue.id, { segment_type: cue.segment_type === 'lyric' ? 'dialogue' : 'lyric' })}
      ><Music size={12}/> {cue.segment_type === 'lyric' ? '歌词' : 'MC/对白'}</button>}
      {audioOnly && hasMedia && !cue.flag && !cue.note && !semanticHints.length &&
        <button type="button" className="mini" onClick={() => onPreviewWindow(cue.start, cue.end)}><Play size={12}/> 回听原句</button>}
      <button type="button" className="mini" disabled={busy || cue.end - cue.start < 200}
        onClick={() => onBeginSplit(cue)}><Scissors size={13}/> 拆分</button>
      {localTranslation && <button type="button" className="mini" disabled={busy}
        title="用本地 HY-MT 模型与词表重新翻译这一条的日文"
        onClick={() => onRetranslate([cue.id], 'local')}><RefreshCw size={12}/> 局部重译</button>}
      {cloudTranslation && <button type="button" className="mini" disabled={busy}
        title={`用在线模型（${cloudModel || 'API'}）带前后 5 句上下文润色此句`}
        onClick={() => onRetranslate([cue.id], 'cloud')}><Sparkles size={12}/> API 润色</button>}
      <button type="button" className="mini" disabled={busy || !nextCue}
        title={nextCue ? `与下一句（${formatTime(nextCue.start)}）合并` : '已是最后一条字幕'}
        onClick={() => nextCue && onMergeNext(cue, nextCue)}><GitMerge size={13}/> 合并下句</button>
      <button type="button" className="mini cue-delete-btn" disabled={busy || allCues.length <= 1}
        title={allCues.length <= 1 ? '至少保留一条字幕' : '删除此条字幕（可随时恢复）'}
        onClick={() => onDelete(cue)}><Trash2 size={13}/> 删除</button>
      <button type="button" className="icon" aria-label="收起编辑" onClick={onClose}><X size={15}/></button>
    </div>

    <div className="cue-timing" aria-label="字幕起止时间微调">
      <div className="cue-time-field">
        <span>开始</span>
        <button type="button" className="mini" disabled={busy} aria-label="开始提前 100 毫秒"
          onClick={() => onAdjustTime(cue, 'start', cue.start - 100)}>-0.1s</button>
        <input key={`start-${cue.id}-${cue.start}`} type="text" aria-label="开始时间"
          disabled={busy} defaultValue={formatTime(cue.start, true)}
          onBlur={(e) => {
            const parsed = parseTimeInput(e.target.value)
            if (parsed !== null) onAdjustTime(cue, 'start', parsed)
            else e.target.value = formatTime(cue.start, true)
          }}
          onKeyDown={(e) => { if (e.key === 'Enter') e.currentTarget.blur() }}/>
        <button type="button" className="mini" disabled={busy} aria-label="开始延后 100 毫秒"
          onClick={() => onAdjustTime(cue, 'start', cue.start + 100)}>+0.1s</button>
        <button type="button" className="mini" disabled={busy} title="设为当前播放头时间"
          onClick={() => onAdjustTime(cue, 'start', clock)}>取当前</button>
      </div>
      <div className="cue-time-field">
        <span>结束</span>
        <button type="button" className="mini" disabled={busy} aria-label="结束提前 100 毫秒"
          onClick={() => onAdjustTime(cue, 'end', cue.end - 100)}>-0.1s</button>
        <input key={`end-${cue.id}-${cue.end}`} type="text" aria-label="结束时间"
          disabled={busy} defaultValue={formatTime(cue.end, true)}
          onBlur={(e) => {
            const parsed = parseTimeInput(e.target.value)
            if (parsed !== null) onAdjustTime(cue, 'end', parsed)
            else e.target.value = formatTime(cue.end, true)
          }}
          onKeyDown={(e) => { if (e.key === 'Enter') e.currentTarget.blur() }}/>
        <button type="button" className="mini" disabled={busy} aria-label="结束延后 100 毫秒"
          onClick={() => onAdjustTime(cue, 'end', cue.end + 100)}>+0.1s</button>
        <button type="button" className="mini" disabled={busy} title="设为当前播放头时间"
          onClick={() => onAdjustTime(cue, 'end', clock)}>取当前</button>
      </div>
      <span className="cue-duration">时长 {((cue.end - cue.start) / 1000).toFixed(2)}s</span>
    </div>

    <label>日文
      <textarea aria-label="日文" rows={2} lang="ja" disabled={busy} value={cue.ja}
        onChange={(e) => onChange(cue.id, { ja: e.target.value })}/>
    </label>
    <label>
      <span className="zh-label-bar">
        <span>简中</span>
        {readability && readability.totalChars > 0 && <span className="zh-metrics">
          <span className={`cue-metric-badge ${readability.isLongLine ? 'warn' : 'muted'}`}>
            最宽 {readability.maxLineChars} 字
          </span>
          <span className={`cue-metric-badge ${readability.isSevereCps ? 'severe' : readability.isFastCps ? 'warn' : 'muted'}`}>
            {readability.cps} 字/秒
          </span>
        </span>}
        <span className="zh-wrap-actions">
          <button type="button" className="mini" disabled={busy || !cue.zh.trim()}
            title="按标点与语义居中自动断成两行"
            onClick={() => onChange(cue.id, { zh: autoWrapSubtitle(cue.zh) })}>自然断行</button>
          {cue.zh.includes('\n') && <button type="button" className="mini" disabled={busy}
            onClick={() => onChange(cue.id, { zh: unwrapSubtitle(cue.zh) })}>合并单行</button>}
        </span>
      </span>
      <textarea aria-label="简中" rows={cue.zh.includes('\n') ? 3 : 2} disabled={busy} value={cue.zh}
        onChange={(e) => onChange(cue.id, { zh: e.target.value })}/>
    </label>

    {termHint && <div className="cue-term-hints" aria-label="系列词表提示">
      <dl>{termHint.terms.map((term) => <div key={term.ja}><dt lang="ja">{term.ja}</dt><dd>{term.zh}</dd></div>)}</dl>
      {termHint.suggested && <button type="button" className="mini" disabled={busy}
        onClick={() => onChange(cue.id, { ja: termHint.suggested })}>采用词表日文</button>}
    </div>}

    <label className="speaker-field">{audioOnly ? '角色' : '演唱者 / 说话人'}
      <input type="text" list="project-speakers" maxLength={60}
        placeholder={audioOnly ? '输入角色名' : '输入成员名或说话人（在字幕样式中配置应援色后自动变色）'}
        disabled={busy}
        value={cue.speaker || ''} onChange={(e) => onChange(cue.id, { speaker: e.target.value })}/>
      <datalist id="project-speakers">{speakers.map((speaker) => <option key={speaker} value={speaker}/>)}</datalist>
    </label>

    {(cue.flag || cue.note || semanticHints.length > 0) && <div className="cue-review">
      <div className="cue-review-summary">
        <div>
          {(cue.flag || cue.note) && <p className="cue-note"><Flag size={13}/>{cue.flag || cue.note}</p>}
          {semanticHints.map((issue) => {
            const neighbor = issue.related && allCues.find((item) => item.id === issue.related)
            return <div key={`${issue.kind}-${issue.related ?? ''}`}>
              <p className="cue-note"><Flag size={13}/>{issue.detail}</p>
              {neighbor && <button type="button" className="mini"
                onClick={() => onOpenNeighbor(neighbor)}>查看 {formatTime(neighbor.start)} 相邻句</button>}
            </div>
          })}
        </div>
        {hasMedia && <button type="button" className="mini" onClick={() => onPreviewWindow(cue.start, cue.end)}><Play size={12}/> 回听原句</button>}
      </div>
      {suggestion && <div className="cue-suggestion">
        <dl><dt>建议日文</dt><dd lang="ja">{suggestion.ja}</dd><dt>建议简中</dt><dd>{suggestion.zh}</dd></dl>
        <button type="button" className="mini" disabled={busy}
          onClick={() => onChange(cue.id, { ...suggestion, resolved: true })}>采纳建议</button>
      </div>}
    </div>}

    <div className="cue-editor-footer">
      <label className="resolved">
        <input type="checkbox" disabled={busy} checked={cue.resolved}
          onChange={(e) => onChange(cue.id, { resolved: e.target.checked })}/> 标为已复核
      </label>
      <button type="button" className="mini" disabled={busy} onClick={onResolveAndNext} title="Ctrl+Enter">
        <Check size={12}/> 确认并跳下条待复核
      </button>
      <button type="button" className="mini gemini-edit-button" disabled={busy} onClick={() => onOpenGeminiReview(cue)}>Gemini 校对</button>
    </div>
  </div>
}
