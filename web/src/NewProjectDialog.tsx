import { useEffect, useRef, useState } from 'react'
import type { FormEvent, RefObject } from 'react'
import { Play, Upload, X } from 'lucide-react'
import type { CaptionPreset } from './CaptionSettings'
import type { SharedGlossary } from './GlossaryLibrary'
import type { MediaOption } from './TimingToolsPanel'
import { StudioSelect } from './components/StudioSelect'

export interface TranscribeSubmitPayload {
  media: string
  start: number
  duration: number
  entire_audio: boolean
  asr_model: string
  scene: 'livestream' | 'live'
  neon: boolean
  local_translation: boolean
  cloud_translation: boolean
  radio_episode: { series_id: string; number: number; title: string } | null
  glossary_ids: string[]
  reference_lyrics: string
  default_lyric: boolean
  vocal_sep: boolean
  caption_preset_id: string | null
}

export interface ImportSubmitPayload {
  media: string
  filename: string
  content: string
  title: string
  scene: 'livestream' | 'live'
  glossary_ids: string[]
  caption_preset_id: string | null
}

export interface NewProjectDialogProps {
  readonly dialogRef: RefObject<HTMLDialogElement | null>
  readonly videos: MediaOption[]
  readonly unreadableAudio?: string[]
  readonly seriesOptions: [string, string][]
  readonly sharedGlossaries: SharedGlossary[]
  readonly captionPresets: CaptionPreset[]
  readonly whisperTurbo: boolean
  readonly vocalSep: boolean
  readonly localTranslation: boolean
  readonly cloudTranslation: boolean
  readonly cloudModel?: string
  readonly uploadingMedia: boolean
  readonly busy: boolean
  readonly error: string
  readonly formatTitle: (name: string) => string
  readonly onUploadMedia: (file: File) => Promise<string | null>
  readonly onSubmitTranscribe: (payload: TranscribeSubmitPayload) => Promise<boolean>
  readonly onSubmitImport: (payload: ImportSubmitPayload) => Promise<boolean>
  readonly onClearError: () => void
}

export function NewProjectDialog({
  dialogRef,
  videos,
  unreadableAudio,
  seriesOptions,
  sharedGlossaries,
  captionPresets,
  whisperTurbo,
  vocalSep,
  localTranslation,
  cloudTranslation,
  cloudModel,
  uploadingMedia,
  busy,
  error,
  formatTitle,
  onUploadMedia,
  onSubmitTranscribe,
  onSubmitImport,
  onClearError,
}: NewProjectDialogProps) {
  const mediaInputRef = useRef<HTMLInputElement>(null)
  const importSubInputRef = useRef<HTMLInputElement>(null)
  const [dragOver, setDragOver] = useState(false)
  const [newMode, setNewMode] = useState<'transcribe' | 'import'>('transcribe')
  const [newMedia, setNewMedia] = useState('')
  const [entireAudio, setEntireAudio] = useState(false)
  const [newSeries, setNewSeries] = useState('')
  const [newScene, setNewScene] = useState<'livestream' | 'live'>('livestream')
  const [newGlossaryIds, setNewGlossaryIds] = useState<string[]>([])
  const [newRefLyrics, setNewRefLyrics] = useState('')
  const [newDefaultLyric, setNewDefaultLyric] = useState(false)
  const [newVocalSep, setNewVocalSep] = useState(false)
  const [newPresetId, setNewPresetId] = useState('')
  const [asrModel, setAsrModel] = useState('small')
  const [translationMode, setTranslationMode] = useState(() => localTranslation ? 'local' : cloudTranslation ? 'cloud' : 'none')
  const [importSubFilename, setImportSubFilename] = useState('')
  const [importSubContent, setImportSubContent] = useState('')
  const [importTitle, setImportTitle] = useState('')
  const [localError, setLocalError] = useState('')

  useEffect(() => {
    if (!newMedia && videos[0]?.id) {
      setNewMedia(videos[0].id)
    } else if (newMedia && !videos.some((v) => v.id === newMedia)) {
      setNewMedia(videos[0]?.id || '')
    }
  }, [videos, newMedia])

  const selectedMedia = videos.find((item) => item.id === newMedia)
  const newAudio = Boolean(selectedMedia?.audio_only)

  async function handleUpload(file: File) {
    const uploadedId = await onUploadMedia(file)
    if (uploadedId) setNewMedia(uploadedId)
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setLocalError('')
    const values = new FormData(event.currentTarget)
    if (newMode === 'import') {
      if (!importSubContent.trim()) {
        setLocalError('请先选择要导入的 .srt 或 .ass 字幕文件。')
        return
      }
      const ok = await onSubmitImport({
        media: newMedia,
        filename: importSubFilename || 'import.srt',
        content: importSubContent,
        title: importTitle.trim(),
        scene: newAudio ? 'livestream' : newScene,
        glossary_ids: newGlossaryIds,
        caption_preset_id: newPresetId || null,
      })
      if (ok) {
        setNewGlossaryIds([])
        setNewPresetId('')
        setImportSubFilename('')
        setImportSubContent('')
        setImportTitle('')
        setNewMode('transcribe')
        dialogRef.current?.close()
      }
      return
    }

    const ok = await onSubmitTranscribe({
      media: newMedia,
      start: entireAudio ? 0 : Number(values.get('start')),
      duration: entireAudio ? 60 : Number(values.get('duration')),
      entire_audio: entireAudio,
      asr_model: asrModel,
      scene: newAudio ? 'livestream' : newScene,
      neon: translationMode === 'neon',
      local_translation: translationMode === 'local',
      cloud_translation: translationMode === 'cloud',
      radio_episode: newSeries
        ? {
          series_id: newSeries,
          number: Number(values.get('episode-number')),
          title: String(values.get('episode-title') || ''),
        }
        : null,
      glossary_ids: newGlossaryIds,
      reference_lyrics: !newAudio && newScene === 'live' ? newRefLyrics : '',
      default_lyric: !newAudio && newScene === 'live' ? newDefaultLyric : false,
      vocal_sep: !newAudio && newScene === 'live' && vocalSep ? newVocalSep : false,
      caption_preset_id: newPresetId || null,
    })
    if (ok) {
      setNewSeries('')
      setNewGlossaryIds([])
      setNewRefLyrics('')
      setNewDefaultLyric(false)
      setNewVocalSep(false)
      setNewPresetId('')
      dialogRef.current?.close()
    }
  }

  const shownError = localError || error

  return <dialog ref={dialogRef} aria-labelledby="new-title">
    <form onSubmit={(event) => void handleSubmit(event)}>
      <div className="dialog-title">
        <h2 id="new-title">新建字幕工程</h2>
        <button type="button" aria-label="关闭" className="icon" onClick={() => dialogRef.current?.close()}><X size={20}/></button>
      </div>
      <div className="dialog-mode-tabs" role="tablist" aria-label="创建方式">
        <button type="button" role="tab" aria-selected={newMode === 'transcribe'} className={newMode === 'transcribe' ? 'on' : ''}
          onClick={() => { setNewMode('transcribe'); setLocalError(''); onClearError() }}>AI 转写新建</button>
        <button type="button" role="tab" aria-selected={newMode === 'import'} className={newMode === 'import' ? 'on' : ''}
          onClick={() => { setNewMode('import'); setLocalError(''); onClearError() }}>导入已有 SRT / ASS</button>
      </div>
      <div
        className={`media-dropzone ${dragOver ? 'drag-over' : ''}`}
        onDragOver={(e) => { e.preventDefault(); setDragOver(true) }}
        onDragLeave={() => setDragOver(false)}
        onDrop={(e) => {
          e.preventDefault()
          setDragOver(false)
          const file = e.dataTransfer.files?.[0]
          if (file) void handleUpload(file)
        }}
      >
        <input ref={mediaInputRef} type="file" hidden accept="video/*,audio/*,.mp4,.webm,.m4v,.mp3,.wav,.m4a,.flac,.ogg,.opus,.aac"
          onChange={(e) => {
            const file = e.target.files?.[0]
            e.target.value = ''
            if (file) void handleUpload(file)
          }}/>
        <Upload size={16}/>
        <span>{uploadingMedia ? '正在校验并导入本地素材...' : '拖拽音视频到此导入，或点击选择本地文件'}</span>
        <button type="button" className="mini" disabled={uploadingMedia} onClick={() => mediaInputRef.current?.click()}>选择文件</button>
      </div>
      <div className="studio-field-group">
        <span className="studio-field-label">本地素材</span>
        <StudioSelect
          ariaLabel="选择本地素材"
          value={newMedia}
          placeholder="从本地媒体库选择"
          options={videos.map((item) => ({
            value: item.id,
            label: item.audio_only ? `音频 · ${item.name}` : formatTitle(item.name),
          }))}
          onChange={(val) => { setNewMedia(val); setNewSeries(''); setEntireAudio(false) }}
        />
      </div>
      <p className="fineprint">将音频放入 data/input/audio，或将视频放入 data/input/videos，然后重新加载。</p>
      {Boolean(unreadableAudio?.length) && <details className="fineprint">
        <summary>{unreadableAudio?.length} 个文件未能解码</summary>
        <ul>{unreadableAudio?.map((file) => <li key={file}>{file}</li>)}</ul>
      </details>}
      {newMode === 'import' ? <>
        <div className="import-sub-picker">
          <input ref={importSubInputRef} type="file" hidden accept=".srt,.ass,.ssa,text/plain"
            onChange={async (e) => {
              const file = e.target.files?.[0]
              e.target.value = ''
              if (!file) return
              try {
                const text = await file.text()
                setImportSubFilename(file.name)
                setImportSubContent(text)
                setLocalError('')
                onClearError()
              } catch {
                setLocalError('读取字幕文件失败，请确认文件为 UTF-8 编码的 .srt 或 .ass。')
              }
            }}/>
          <button type="button" className="secondary" onClick={() => importSubInputRef.current?.click()}>
            <Upload size={14}/> {importSubFilename ? `已选：${importSubFilename}` : '选择本地 .srt / .ass 字幕文件'}
          </button>
          {importSubContent && <small className="fineprint">已读取 {importSubContent.length} 字符，导入后立即打开工作台精校</small>}
        </div>
        <label>工程标题（选填）
          <input type="text" maxLength={120} placeholder="留空则使用原片文件名" value={importTitle}
            onChange={(e) => setImportTitle(e.target.value)}/>
        </label>
        {!newAudio && <div className="studio-field-group">
          <span className="studio-field-label">视频场景模式</span>
          <StudioSelect
            ariaLabel="视频场景模式"
            value={newScene}
            options={[
              { value: 'livestream', label: '生放送 / 综艺（内置生放送词库）' },
              { value: 'live', label: 'Live 演出（内置 Live 词库与歌词样式）' },
            ]}
            onChange={(val) => setNewScene(val as 'livestream' | 'live')}
          />
        </div>}
      </> : <>
        {newAudio && <div className="studio-field-group">
          <span className="studio-field-label">处理范围</span>
          <StudioSelect
            ariaLabel="处理范围"
            value={entireAudio ? 'full' : 'clip'}
            options={[
              { value: 'clip', label: '手动选段' },
              { value: 'full', label: '处理完整音频（最长 2 小时）' },
            ]}
            onChange={(val) => setEntireAudio(val === 'full')}
          />
        </div>}
        <div className={`form-row${entireAudio ? ' hidden-row' : ''}`} hidden={entireAudio}>
          <label>起始时间（秒）<input name="start" type="number" min="0" step="0.1" defaultValue="0" required disabled={entireAudio}/></label>
          <label>处理时长（秒）<input name="duration" type="number" min="10" max={7200} step="0.1" defaultValue="60" required disabled={entireAudio}/></label>
        </div>
        {newAudio && seriesOptions.length > 0 && <>
          <div className="studio-field-group">
            <span className="studio-field-label">所属系列（选填）</span>
            <StudioSelect
              ariaLabel="所属系列（选填）"
              value={newSeries}
              options={[
                { value: '', label: '独立音频工程' },
                ...seriesOptions.map(([id, title]) => ({ value: id, label: title })),
              ]}
              onChange={(val) => setNewSeries(val)}
            />
          </div>
          {newSeries && <div className="form-row new-episode-fields">
            <label>集号<input type="number" name="episode-number" min={0} max={9999} step={1} defaultValue={1} required/></label>
            <label>分集标题（选填）<input name="episode-title" type="text" maxLength={120}/></label>
          </div>}
        </>}
        {!newAudio && <div className="studio-field-group">
          <span className="studio-field-label">视频场景模式</span>
          <StudioSelect
            ariaLabel="视频场景模式"
            value={newScene}
            options={[
              { value: 'livestream', label: '生放送 / 综艺（口语对话 · 内置生放送词库）' },
              { value: 'live', label: 'Live 演出（歌曲 + 舞台 MC · 内置 Live 词库与幻觉过滤）' },
            ]}
            onChange={(val) => setNewScene(val as 'livestream' | 'live')}
          />
        </div>}
        {!newAudio && newScene === 'live' && <>
          <label className="neon-check">
            <input type="checkbox" checked={newDefaultLyric} onChange={(e) => setNewDefaultLyric(e.target.checked)}/>
            <span>默认按单曲歌词模式处理（整段标为「♪ 歌词」，适合 3–6 分钟单曲切片）</span>
          </label>
          <label className="neon-check">
            <input
              type="checkbox"
              checked={vocalSep && newVocalSep}
              disabled={!vocalSep}
              onChange={(e) => setNewVocalSep(e.target.checked)}
            />
            <span>
              {vocalSep
                ? '转写前先离线分离伴奏与人声（UVR-MDX-NET，仅用于 Live 听写，不改动原片音轨）'
                : '转写前先离线分离伴奏与人声（未安装模型，需运行 .\\download-models.ps1 --only vocal-sep）'}
            </span>
          </label>
          <label>参考官方日文歌词（选填，支持单曲或 === 曲名 === 多曲目）
            <textarea rows={3} lang="ja" value={newRefLyrics}
              placeholder="粘贴官方日文歌词后，转写阶段将注入提示词并在翻译前自动纠偏高匹配唱词"
              onChange={(e) => setNewRefLyrics(e.target.value)}/>
          </label>
        </>}
      </>}
      {sharedGlossaries.length > 0 && <fieldset className="multi-glossary-picker">
        <legend>通用术语库（可多选叠加，已自动内置场景基础词库）</legend>
        <div className="multi-glossary-chips">
          {sharedGlossaries.map((item) => {
            const checked = newGlossaryIds.includes(item.id)
            return <label key={item.id} className={`glossary-chip ${checked ? 'on' : ''}`}>
              <input type="checkbox" checked={checked} onChange={(e) => setNewGlossaryIds((prev) =>
                e.target.checked ? [...prev, item.id] : prev.filter((id) => id !== item.id))}
              />
              <span>{item.name}（{item.count}）</span>
            </label>
          })}
        </div>
      </fieldset>}
      {captionPresets.length > 0 && <div className="studio-field-group">
        <span className="studio-field-label">套用字幕样式与应援色预设（选填）</span>
        <StudioSelect
          ariaLabel="套用字幕样式与应援色预设"
          value={newPresetId}
          options={[
            { value: '', label: '使用默认样式' },
            ...captionPresets.map((p) => ({ value: p.id, label: `${p.name}（${p.speaker_count} 色）` })),
          ]}
          onChange={(val) => setNewPresetId(val)}
        />
      </div>}
      {newMode === 'transcribe' && <>
        <div className="studio-field-group">
          <span className="studio-field-label">转写精度</span>
          <StudioSelect
            ariaLabel="转写精度"
            value={asrModel}
            options={[
              { value: 'small', label: '标准速度（Whisper small · 推荐日常使用）' },
              {
                value: 'large-v3-turbo',
                label: whisperTurbo
                  ? '高精度（Whisper large-v3-turbo · 专名与叠话更准）'
                  : '高精度（Whisper large-v3-turbo · 需先下载模型）',
                disabled: !whisperTurbo,
              },
            ]}
            onChange={(val) => setAsrModel(val)}
          />
        </div>
        <div className="studio-field-group">
          <span className="studio-field-label">翻译方式</span>
          <StudioSelect
            ariaLabel="翻译方式"
            value={translationMode}
            options={[
              {
                value: 'local',
                label: localTranslation ? '本地翻译并导出双语字幕（离线 HY-MT）' : '本地翻译（尚未安装模型）',
                disabled: !localTranslation,
              },
              {
                value: 'cloud',
                label: cloudTranslation ? `在线 API 上下文翻译（${cloudModel || '已配置'}）` : '在线 API 上下文翻译（请先在顶栏配置模型 API）',
                disabled: !cloudTranslation,
              },
              { value: 'none', label: '仅生成日语底稿' },
              { value: 'neon', label: 'Neon 翻译（发送日文、时间码和命中词表）' },
            ]}
            onChange={(val) => setTranslationMode(val)}
          />
        </div>
      </>}
      {shownError && <p className="form-error" role="alert">{shownError}</p>}
      <div className="dialog-actions">
        <button type="button" className="secondary" onClick={() => dialogRef.current?.close()}>取消</button>
        <button className="primary" disabled={busy || !newMedia || (newMode === 'import' && !importSubContent.trim())}>
          <Play size={15}/> {newMode === 'import' ? '导入并打开工程' : '开始生成'}
        </button>
      </div>
    </form>
  </dialog>
}
