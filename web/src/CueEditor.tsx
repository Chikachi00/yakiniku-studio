import { useState } from 'react'
import { Check, Clock, Flag, GitMerge, MoreHorizontal, Music, Play, RefreshCw, Scissors, Sparkles, Trash2, X } from 'lucide-react'
import { PopoverMenu } from './components/PopoverMenu'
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
  readonly onMergeNext: (cue: EditableCue, nextCue: EditableCue) => void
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
  const [timingOpen, setTimingOpen] = useState(false)

  return <div className="editor compact-cue-editor" aria-label="编辑字幕">
    <div className="edit-head">
      <strong>编辑字幕</strong>
      <button
        type="button"
        className={`mini cue-time-pill ${timingOpen ? 'active' : ''}`}
        aria-expanded={timingOpen}
        title="展开或收起精确起止时间微调"
        onClick={() => setTimingOpen((v) => !v)}
      >
        <Clock size={12}/> {formatTime(cue.start, true)} → {formatTime(cue.end, true)} ({((cue.end - cue.start) / 1000).toFixed(1)}s)
      </button>
      <div className="edit-head-actions">
        {hasMedia && <button type="button" className="mini" title="回听当前字幕（快捷键 R）"
          onClick={() => onPreviewWindow(cue.start, cue.end)}><Play size={12}/> 回听</button>}
        <PopoverMenu
          triggerClassName="icon"
          triggerAriaLabel="更多字幕操作"
          triggerTitle="拆分、合并、重译与删除"
          menuAriaLabel="字幕操作菜单"
          disabled={busy}
          trigger={<MoreHorizontal size={16}/>}
        >
          {(close) => <>
            {!audioOnly && <button type="button" role="menuitem" disabled={busy}
              onClick={() => { close(); onChange(cue.id, { segment_type: cue.segment_type === 'lyric' ? 'dialogue' : 'lyric' }) }}>
              <span className="menu-item-lead"><Music size={13}/> 切换为{cue.segment_type === 'lyric' ? 'MC/对白' : '歌词唱段'}</span>
            </button>}
            <button type="button" role="menuitem" disabled={busy || cue.end - cue.start < 200}
              onClick={() => { close(); onBeginSplit(cue) }}>
              <span className="menu-item-lead"><Scissors size={13}/> 拆分当前句</span>
            </button>
            <button type="button" role="menuitem" disabled={busy || !nextCue}
              onClick={() => { close(); if (nextCue) onMergeNext(cue, nextCue) }}>
              <span className="menu-item-lead"><GitMerge size={13}/> 合并下一句</span>
            </button>
            {localTranslation && <button type="button" role="menuitem" disabled={busy}
              onClick={() => { close(); onRetranslate([cue.id], 'local') }}>
              <span className="menu-item-lead"><RefreshCw size={13}/> 本地模型重译</span>
            </button>}
            {cloudTranslation && <button type="button" role="menuitem" disabled={busy}
              title={cloudModel || 'API'}
              onClick={() => { close(); onRetranslate([cue.id], 'cloud') }}>
              <span className="menu-item-lead"><Sparkles size={13}/> API 上下文润色</span>
            </button>}
            <button type="button" role="menuitem" disabled={busy}
              onClick={() => { close(); onOpenGeminiReview(cue) }}>
              <span className="menu-item-lead"><Sparkles size={13}/> Gemini 深度校对</span>
            </button>
            <button type="button" role="menuitem" className="danger-item" disabled={busy || allCues.length <= 1}
              onClick={() => { close(); onDelete(cue) }}>
              <span className="menu-item-lead"><Trash2 size={13}/> 删除此条字幕</span>
            </button>
          </>}
        </PopoverMenu>
        <button type="button" className="icon" aria-label="收起编辑" title="收起编辑" onClick={onClose}><X size={15}/></button>
      </div>
    </div>

    {timingOpen && <div className="cue-timing" aria-label="字幕起止时间微调">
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
    </div>}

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
        placeholder={audioOnly ? '输入角色名' : '输入成员名或说话人'}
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
          onChange={(e) => onChange(cue.id, { resolved: e.target.checked })}/> 已复核
      </label>
      <button type="button" className="mini primary-mini" disabled={busy} onClick={onResolveAndNext} title="Ctrl+Enter">
        <Check size={12}/> 确认并下一条
      </button>
    </div>
  </div>
}
