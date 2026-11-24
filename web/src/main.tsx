import { useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { AudioLines, Check, ChevronDown, ChevronRight, CircleAlert, Clapperboard, Download, FileVideo, Film, Flag, FolderOpen, Maximize2, Pause, Play, Plus, RotateCcw, Save, Scissors, Search, SkipBack, SkipForward, Type, Volume2, VolumeX, X } from 'lucide-react'
import '@fontsource-variable/dm-sans'
import './style.css'
import { createRoot } from 'react-dom/client'
import { CaptionOverlay } from './CaptionOverlay'
import { CaptionSettings, defaultLayout, readLayout, resetPositions, storeLayout } from './CaptionSettings'
import type { CaptionLayout } from './CaptionSettings'
import { SplitEditor } from './SplitEditor'
import type { SplitInfo, SplitPayload } from './SplitEditor'
import { GeminiReview } from './GeminiReview'
import type { ReviewPreview } from './GeminiReview'

type Video = { id: string; name: string }
type Summary = { id: string; media: string | null; name: string; start: number; end: number; model: string }
type Correction = { ja: string; zh: string }
type Cue = Correction & { id: string; start: number; end: number; note: string; flag: string; resolved: boolean; suggestion?: Correction | null }
type Gap = Pick<Cue, 'id' | 'start' | 'end' | 'ja'> & { kind?: 'gap' | 'short-gap' | 'in-cue' | 'overlap'; cue_id?: string | null }
type Project = Summary & { revision: string; cues: Cue[]; candidates: Gap[]; caption_layout?: CaptionLayout | null }
type Library = { projects: Summary[]; videos: Video[]; jobs: Job[]; local_translation?: boolean }
type Job = { id: string; project: string; media_name: string; state: 'running' | 'done' | 'error' | 'interrupted';
  label: string; step: number; completed: number; total: number; available: boolean; error?: string }
type View = 'all' | 'flagged' | 'gaps'
const RECONNECTING = '暂时连不上工作台，正在重新连接任务。'

const time = (ms: number, fractions = false) => {
  const seconds = Math.floor(Math.max(0, ms) / 1000)
  const pad = (n: number) => String(n).padStart(2, '0')
  const clock = seconds >= 3600
    ? `${pad(Math.floor(seconds / 3600))}:${pad(Math.floor(seconds / 60) % 60)}:${pad(seconds % 60)}`
    : `${pad(Math.floor(seconds / 60))}:${pad(seconds % 60)}`
  return fractions ? `${clock}.${String(Math.floor(ms % 1000)).padStart(3, '0')}` : clock
}

const titleOf = (value: string) => value.replace(/\.[\w]+$/, '').split(' - ')[0].replace('漫步Aqours', '漫步 Aqours')
const libraryTitle = (value: string) => titleOf(value).replace(/^悠闲漫步 Aqours\s*/, 'Aqours ')
const flagged = (cue: Cue) => !cue.zh.trim() || (!cue.resolved && Boolean(cue.flag))
const versionOf = (item: Summary) => item.id.endsWith('-neon-review') ? 'Neon 校对' : item.id.endsWith('-v2') ? '审校版'
  : item.id.includes('validation') ? '验证片段' : '初稿'

class ApiError extends Error {
  constructor(message: string, readonly status: number) { super(message) }
}

async function request(path: string, method = 'GET', body?: object) {
  const response = await fetch(path, { method, headers: body ? { 'Content-Type': 'application/json' } : undefined,
    body: body ? JSON.stringify(body) : undefined })
  if (!response.ok) {
    const payload = await response.json().catch(() => ({}))
    throw new ApiError(typeof payload.detail === 'string' ? payload.detail : '请求未完成，请检查输入后重试。', response.status)
  }
  return response
}

async function api<T>(path: string, method = 'GET', body?: object): Promise<T> {
  return (await request(path, method, body)).json() as Promise<T>
}

async function downloadFile(response: Response, name: string) {
  const url = URL.createObjectURL(await response.blob())
  const link = document.createElement('a')
  link.href = url
  link.download = name
  link.click()
  window.setTimeout(() => URL.revokeObjectURL(url), 1000)
}

function App() {
  const [library, setLibrary] = useState<Library>({ projects: [], videos: [], jobs: [] })
  const [project, setProject] = useState<Project>()
  const [selected, setSelected] = useState('')
  const [clock, setClock] = useState(0)
  const [view, setView] = useState<View>('all')
  const [query, setQuery] = useState('')
  const [dirty, setDirty] = useState<string[]>([])
  const [editing, setEditing] = useState(false)
  const [splitInfo, setSplitInfo] = useState<SplitInfo>()
  const [review, setReview] = useState<{ target: Gap; candidate: boolean }>()
  const [playing, setPlaying] = useState(false)
  const [muted, setMuted] = useState(false)
  const [volume, setVolume] = useState(100)
  const [touchVolumeOpen, setTouchVolumeOpen] = useState(false)
  const [overlay, setOverlay] = useState(true)
  const [captionOpen, setCaptionOpen] = useState(false)
  const [captionDraft, setCaptionDraft] = useState<{ project: string; layout: CaptionLayout }>()
  const [mediaShape, setMediaShape] = useState<{ id: string; aspect: number }>()
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState(false)
  const [status, setStatus] = useState('')
  const [error, setError] = useState('')
  const [job, setJob] = useState<Job>()
  const [newMedia, setNewMedia] = useState('')
  const video = useRef<HTMLVideoElement>(null)
  const volumeControl = useRef<HTMLDivElement>(null)
  const stage = useRef<HTMLDivElement>(null)
  const dialog = useRef<HTMLDialogElement>(null)
  const list = useRef<HTMLDivElement>(null)
  const pendingSeek = useRef(0)
  const previewEnd = useRef<number | null>(null)

  function load(data: Project, selectedId?: string) {
    setProject(data)
    setCaptionDraft((current) => current?.project === data.id ? current : {
      project: data.id, layout: readLayout(data.id, data.caption_layout),
    })
    setCaptionOpen(false)
    setSelected(selectedId || data.cues[0]?.id || '')
    setDirty([])
    setView('all')
    setQuery('')
    setEditing(Boolean(selectedId))
    setSplitInfo(undefined)
    previewEnd.current = null
    const start = data.cues[0]?.start ?? data.start
    pendingSeek.current = start / 1000
    setClock(start)
    setPlaying(false)
    setTouchVolumeOpen(false)
    list.current?.scrollTo(0, 0)
  }

  useEffect(() => {
    let ignore = false
    async function init() {
      try {
        const data = await api<Library>('/api/library')
        if (ignore) return
        setLibrary(data)
        setJob(data.jobs[0])
        setNewMedia(data.videos[0]?.id || '')
        if (data.projects[0]) {
          const first = await api<Project>(`/api/projects/${data.projects[0].id}`)
          if (!ignore) load(first)
        }
      } catch (e) {
        if (!ignore) setError(String((e as Error).message))
      } finally {
        if (!ignore) setLoading(false)
      }
    }
    void init()
    return () => { ignore = true }
  }, [])

  useEffect(() => {
    if (!job || job.state !== 'running') return
    let active = true
    const timer = window.setTimeout(async () => {
      try {
        const next = await api<Job>(`/api/jobs/${job.id}`)
        if (!active) return
        if (next.state !== 'running') {
          setLibrary(await api<Library>('/api/library'))
          if (next.available && !dirty.length) {
            const result = await api<Project>(`/api/projects/${next.project}`)
            if (active) load(result)
          }
        }
        if (active) {
          setError((message) => message === RECONNECTING ? '' : message)
          setJob(next)
        }
      } catch (e) {
        if (active) {
          if (e instanceof ApiError && e.status === 404) {
            setError(e.message)
            setJob(undefined)
          } else {
            setError(RECONNECTING)
            setJob({ ...job })
          }
        }
      }
    }, 1100)
    return () => { active = false; window.clearTimeout(timer) }
  }, [job, dirty.length])

  useEffect(() => {
    if (!dirty.length) return
    const prevent = (e: BeforeUnloadEvent) => e.preventDefault()
    window.addEventListener('beforeunload', prevent)
    return () => window.removeEventListener('beforeunload', prevent)
  }, [dirty.length])

  useEffect(() => {
    if (!touchVolumeOpen) return
    const closeOutside = (event: PointerEvent) => {
      if (!volumeControl.current?.contains(event.target as Node)) setTouchVolumeOpen(false)
    }
    document.addEventListener('pointerdown', closeOutside)
    return () => document.removeEventListener('pointerdown', closeOutside)
  }, [touchVolumeOpen])

  async function open(id: string) {
    if (id === project?.id || loading || busy) return
    if (dirty.length && !window.confirm('当前工程有未保存的修改。仍要切换工程吗？')) return
    setLoading(true)
    setError('')
    setStatus('')
    try { load(await api<Project>(`/api/projects/${id}`)) }
    catch (e) { setError((e as Error).message) }
    finally { setLoading(false) }
  }

  function seek(ms: number) {
    const element = video.current
    previewEnd.current = null
    pendingSeek.current = ms / 1000
    if (element && element.readyState > 0) element.currentTime = ms / 1000
    setClock(ms)
  }

  function focusCue(cue: Gap, edit = false) {
    setSelected(cue.id)
    setEditing(edit)
    setSplitInfo(undefined)
    seek(cue.start)
  }

  async function togglePlay() {
    if (!video.current) return
    previewEnd.current = null
    try {
      if (video.current.paused) await video.current.play()
      else video.current.pause()
    } catch { setError('无法播放这段视频，请检查源文件格式。') }
  }

  function adjustVolume(next: number) {
    if (next > 0) {
      setVolume(next)
      if (video.current) video.current.volume = next / 100
    }
    setMuted(next === 0)
  }

  function change(id: string, patch: Partial<Cue>) {
    setProject((curr) => curr && { ...curr, cues: curr.cues.map((cue) => cue.id === id ? { ...cue, ...patch } : cue) })
    setDirty((draft) => draft.includes(id) ? draft : [...draft, id])
    setStatus('')
  }

  async function save() {
    if (!project || !dirty.length) return true
    setError('')
    try {
      const next = await api<{ revision: string }>(`/api/projects/${project.id}`, 'PUT', {
        revision: project.revision, cues: project.cues.filter((c) => dirty.includes(c.id)),
      })
      setProject((curr) => curr && { ...curr, revision: next.revision })
      setDirty([])
      setStatus('已保存')
      return true
    } catch (e) {
      setError((e as Error).message)
      return false
    }
  }

  async function download(name: string) {
    if (!project) return
    setBusy(true)
    setError('')
    try {
      if (!await save()) return
      const res = await request(`/api/projects/${project.id}/export/${name}`, 'POST',
        name === 'ja-zh.ass' ? { ...caption, aspect: captionAspect } : undefined)
      await downloadFile(res, name)
      setStatus('字幕已导出')
    } catch (e) { setError((e as Error).message) }
    finally { setBusy(false) }
  }

  function changeCaption(layout: CaptionLayout) {
    if (!project || busy) return
    setCaptionDraft({ project: project.id, layout })
    storeLayout(project.id, layout)
    setStatus('')
  }

  async function saveCaption() {
    if (!project) return
    setBusy(true)
    setError('')
    try {
      const layout = await api<CaptionLayout>(`/api/projects/${project.id}/caption-layout`, 'PUT',
        { ...caption, aspect: captionAspect })
      setCaptionDraft({ project: project.id, layout })
      setProject((current) => current?.id === project.id ? { ...current, caption_layout: layout } : current)
      storeLayout(project.id, null)
      setStatus('字幕样式已保存')
    } catch (e) { setError((e as Error).message) }
    finally { setBusy(false) }
  }

  function openReview(target: Gap, candidate = false) {
    if (dirty.length) {
      setError('请先保存当前字幕修改，再打开 Gemini 校对。')
      return
    }
    setError('')
    video.current?.pause()
    setReview({ target, candidate })
  }

  async function beginSplit(cue: Cue) {
    if (!project || busy) return
    setBusy(true)
    setError('')
    try {
      if (!await save()) return
      setSplitInfo(await api<SplitInfo>(`/api/projects/${project.id}/split-hints/${cue.id}`))
    } catch (e) { setError((e as Error).message) }
    finally { setBusy(false) }
  }

  async function previewWindow(start: number, end: number) {
    if (!video.current) { setError('当前工程没有可播放的原片。'); return }
    seek(start)
    previewEnd.current = end
    try { await video.current.play() }
    catch { previewEnd.current = null; setError('原片无法播放。') }
  }

  function previewCandidate(gap: Gap) {
    if (!project) return
    setSelected(gap.id)
    void previewWindow(Math.max(project.start, gap.start - 350), Math.min(project.end, gap.end + 500))
  }

  function openCandidateCue(gap: Gap) {
    const cue = project?.cues.find((row) => row.id === gap.cue_id)
    if (!cue) return
    setView('all')
    setQuery('')
    focusCue(cue, true)
    seek(gap.start)
    requestAnimationFrame(() => document.getElementById(`cue-${cue.id}`)?.scrollIntoView({ block: 'nearest' }))
  }

  async function commitSplit(cue: Cue, payload: SplitPayload) {
    if (!project || busy) return
    setBusy(true)
    setError('')
    try {
      const result = await api<{ id: string; project: Project }>(`/api/projects/${project.id}/split`, 'POST', {
        ...payload, revision: project.revision, id: cue.id,
      })
      setProject(result.project)
      setView('all')
      setQuery('')
      setStatus('已拆分并保存')
      const next = result.project.cues.find((entry) => entry.id === result.id)
      if (next) {
        focusCue(next, true)
        requestAnimationFrame(() => document.getElementById(`cue-${next.id}`)?.scrollIntoView({ block: 'nearest' }))
      }
    } catch (e) { setError((e as Error).message) }
    finally { setBusy(false) }
  }

  async function accept(gap: Gap) {
    if (!project || busy) return
    setBusy(true)
    setError('')
    try {
      if (dirty.length) throw new Error('请先保存当前字幕修改，再加入候选。')
      const next = await api<Project>(`/api/projects/${project.id}/candidates`, 'POST',
        { revision: project.revision, id: gap.id })
      load(next, gap.id)
      seek(gap.start)
      setStatus('已加入候选，请填写中文')
    } catch (e) { setError((e as Error).message) }
    finally { setBusy(false) }
  }

  async function start(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const values = new FormData(event.currentTarget)
    if (dirty.length && !window.confirm('当前工程有未保存的修改。仍要生成新工程吗？')) return
    setBusy(true)
    setError('')
    try {
      const next = await api<Job>('/api/jobs', 'POST', {
        media: newMedia, start: Number(values.get('start')), duration: Number(values.get('duration')),
        neon: values.get('translation') === 'neon',
        local_translation: values.get('translation') === 'local',
      })
      setJob(next)
      dialog.current?.close()
    } catch (e) { setError((e as Error).message) }
    finally { setBusy(false) }
  }

  async function retry() {
    if (!job || busy) return
    setBusy(true)
    setError('')
    try {
      if (project?.id === job.project && !await save()) return
      setJob(await api<Job>(`/api/jobs/${job.id}/retry`, 'POST'))
    } catch (e) { setError((e as Error).message) }
    finally { setBusy(false) }
  }

  const current = project?.cues.find((cue) => cue.id === selected)
  const suggestion = current && !current.resolved ? current.suggestion : null
  const projectLocked = Boolean(project && job?.project === project.id && job.state === 'running')
  const running = job?.state === 'running' || library.jobs.some((item) => item.id !== job?.id && item.state === 'running')
  const dialogue = project?.cues.filter((cue) => clock >= cue.start && clock < cue.end) ?? []
  const caption = captionDraft?.project === project?.id && captionDraft ? captionDraft.layout : defaultLayout()
  const captionAspect = mediaShape?.id === project?.id && mediaShape ? mediaShape.aspect : caption.aspect
  const count = project?.cues.filter(flagged).length || 0
  const text = query.trim().toLowerCase()
  const visible = project?.cues.filter((cue) => (view !== 'flagged' || flagged(cue)) &&
    (!text || `${cue.ja} ${cue.zh} ${time(cue.start)}`.toLowerCase().includes(text))) || []
  const moveCue = (offset: number) => {
    if (!project) return
    const index = project.cues.findIndex((cue) => cue.id === selected)
    const next = project.cues[Math.max(0, Math.min(index + offset, project.cues.length - 1))]
    if (next) {
      focusCue(next)
      requestAnimationFrame(() => document.getElementById(`cue-${next.id}`)?.scrollIntoView({ block: 'nearest' }))
    }
  }

  return <div className="app">
    <header className="top">
      <div className="brand"><span className="brandmark"><Clapperboard size={20} strokeWidth={2.1}/></span><strong>烤肉工坊</strong></div>
      <div className="crumb"><ChevronRight size={14}/> 字幕工作台</div>
      <div className="mode"><i/> 本地工作区</div>
    </header>
    <div className="shell">
      <aside className="sidebar">
        <div className="library-heading"><h2>字幕工程</h2><span>{library.projects.length}</span></div>
        <button className="new" onClick={() => { setError(''); dialog.current?.showModal() }} disabled={running}><Plus size={17}/> 新建工程</button>
        {library.jobs.length > 0 && (!job || library.jobs.length > 1) && <select className="job-picker" aria-label="未完成任务"
          disabled={running}
          value={library.jobs.some((item) => item.id === job?.id) ? job?.id : ''} onChange={(event) => {
            setJob(library.jobs.find((item) => item.id === event.target.value))
          }}>
          <option value="">未完成任务（{library.jobs.length}）</option>
          {library.jobs.map((item) => <option key={item.id} value={item.id}>{titleOf(item.media_name)} · {item.label}</option>)}
        </select>}
        <nav aria-label="字幕工程">
          {library.projects.map((item) => <button key={item.id} className={`project-button ${project?.id === item.id ? 'chosen' : ''}`}
            onClick={() => void open(item.id)} aria-current={project?.id === item.id ? 'page' : undefined}>
            <span className="folder-icon"><Film size={17}/></span>
            <span className="project-copy"><strong title={titleOf(item.name)}>{libraryTitle(item.name)}</strong>
              <small><span>{time(item.start)} 至 {time(item.end)}</span><span>{versionOf(item)}</span></small></span>
          </button>)}
        </nav>
        <div className="sidebar-bottom"><FolderOpen size={16}/><span>媒体库</span><strong>{library.videos.length} 个文件</strong></div>
      </aside>
      <main>
        {job && <div className={`job ${job.state}`} role="status">
          <span><strong>{job.label}</strong>{job.error && <small>{job.error}</small>}</span>
          {job.state === 'running' ? <progress value={job.completed} max={job.total} aria-label="已完成阶段"/> : <>
            {(job.state === 'error' || job.state === 'interrupted') && <button className="mini" disabled={busy || running} onClick={() => void retry()}>继续处理</button>}
            {job.available && project?.id !== job.project && <button className="mini" onClick={() => void open(job.project)}>打开初稿</button>}
            <button className="icon" aria-label="关闭任务提示" onClick={() => setJob(undefined)}><X size={17}/></button>
          </>}
        </div>}
        {error && <div className="error" role="alert"><CircleAlert size={17}/><span>{error}</span><button className="icon" aria-label="关闭错误提示" onClick={() => setError('')}><X size={16}/></button></div>}
        {!project ? <section className="emptyWorkspace"><FileVideo size={37}/><h1>{loading ? '正在打开工作台' : '开始制作字幕'}</h1>
          {!loading && <button className="primary" onClick={() => dialog.current?.showModal()}><Plus size={16}/> 新建工程</button>}</section> :
          <>
            <div className="head">
              <div className="heading"><h1>{titleOf(project.name)}</h1>
                <div className="meta"><span>{time(project.start)} 至 {time(project.end)}</span><span className="dot"/><span>日语 / 简体中文</span><span className="dot"/><span>{project.cues.length} 条字幕</span></div>
              </div>
              <div className="actions">
                <button className="secondary" disabled={!dirty.length || busy || projectLocked} onClick={async () => { setBusy(true); await save(); setBusy(false) }}><Save size={16}/><span>保存</span></button>
                <details className="export"><summary className="primary"><Download size={16}/> 导出字幕 <ChevronDown size={14}/></summary>
                  <div className="export-menu">{[['ja-zh.srt', '日中双语 SRT'], ['ja-zh.ass', '当前样式 ASS'], ['ja.srt', '日文 SRT'], ['zh-Hans.srt', '简中 SRT']].map(([file, label]) =>
                    <button key={file} disabled={busy || projectLocked} onClick={(e) => { e.currentTarget.closest('details')?.removeAttribute('open'); void download(file) }}>{label}</button>)}</div>
                </details>
              </div>
            </div>
            <div className="workgrid" aria-busy={loading}>
              <section className="monitor" aria-label="原片预览">
                <div className="panel-head"><h2><Clapperboard size={17}/> 原片预览</h2>
                  <div className="preview-actions">
                    <button className={overlay ? 'tag active' : 'tag'} aria-pressed={overlay} onClick={() => setOverlay(!overlay)}>显示字幕</button>
                    <button className={captionOpen ? 'tag active' : 'tag'} aria-expanded={captionOpen} aria-controls="caption-settings"
                      onClick={() => { setCaptionOpen(!captionOpen); if (!captionOpen) setOverlay(true) }}><Type size={14}/>字幕样式</button>
                    <button className="icon reset-caption" aria-label="复位字幕位置" title="复位字幕位置" disabled={!overlay || busy}
                      onClick={() => changeCaption(resetPositions(caption))}><RotateCcw size={14}/></button>
                  </div>
                </div>
                <div className="stage" ref={stage}>
                  {project.media ? <video key={project.id} ref={video} src={`/api/media/${project.media}`}
                    poster={`/api/poster/${project.id}`} preload="metadata" muted={muted} playsInline
                    onLoadedMetadata={(e) => {
                      const element = e.currentTarget
                      element.currentTime = pendingSeek.current
                      element.volume = volume / 100
                      if (element.videoWidth && element.videoHeight) {
                        setMediaShape({ id: project.id, aspect: element.videoWidth / element.videoHeight })
                      }
                    }}
                    onTimeUpdate={(e) => {
                      const ms = Math.round(e.currentTarget.currentTime * 1000)
                      setClock(ms)
                      if (previewEnd.current !== null && ms >= previewEnd.current) {
                        previewEnd.current = null
                        e.currentTarget.pause()
                      }
                    }}
                    onPlay={() => setPlaying(true)} onPause={() => setPlaying(false)} onClick={() => void togglePlay()}
                    onError={() => setError('视频无法载入。可以继续查看和编辑字幕。')}/> : <div className="no-video"><FileVideo size={31}/> 原片未在本地媒体库找到</div>}
                  {overlay && project.media && <CaptionOverlay key={project.id} layout={caption} dialogue={dialogue}
                    offset={clock - project.start} aspect={captionAspect} onMove={(id, position) => changeCaption({
                      ...caption, layers: caption.layers.map((layer) => layer.id === id ? { ...layer, ...position } : layer),
                    })}/>}
                </div>
                <div className="transport">
                  <div className="transport-group">
                    <button className="icon" aria-label="上一条字幕" onClick={() => moveCue(-1)}><SkipBack size={17}/></button>
                    <button className="play" aria-label={playing ? '暂停' : '播放'} disabled={!project.media} onClick={() => void togglePlay()}>{playing ? <Pause size={17} fill="currentColor"/> : <Play size={17} fill="currentColor"/>}</button>
                    <button className="icon" aria-label="下一条字幕" onClick={() => moveCue(1)}><SkipForward size={17}/></button>
                  </div>
                  <span className="timecode"><strong>{time(clock, true)}</strong><span> / {time(project.end)}</span></span>
                  <div className="transport-group">
                    <div ref={volumeControl} className={`volume-control ${touchVolumeOpen ? 'touch-open' : ''}`}>
                      <button className="icon" aria-label={muted ? '取消静音' : '静音'} aria-pressed={muted}
                        disabled={!project.media} onClick={(event) => {
                          if ((event.nativeEvent as PointerEvent).pointerType === 'touch' && !touchVolumeOpen) {
                            setTouchVolumeOpen(true)
                            return
                          }
                          setMuted(!muted)
                        }}>
                        {muted ? <VolumeX size={18}/> : <Volume2 size={18}/>}
                      </button>
                      {project.media && <div className="volume-popover">
                        <div className="volume-slider">
                          <input type="range" min={0} max={100} step={1} value={muted ? 0 : volume} aria-label="音量"
                            aria-valuetext={`${muted ? 0 : volume}%`} onChange={(event) => adjustVolume(Number(event.target.value))}/>
                          <span aria-hidden="true">{muted ? 0 : volume}%</span>
                        </div>
                      </div>}
                    </div>
                    <button className="icon" aria-label="全屏播放" disabled={!project.media} onClick={() => void stage.current?.requestFullscreen().catch(() => setError('当前浏览器无法进入全屏。'))}><Maximize2 size={16}/></button>
                  </div>
                </div>
                {captionOpen && <CaptionSettings id="caption-settings" key={project.id} layout={caption}
                  duration={project.end - project.start} pending={busy || projectLocked} onChange={changeCaption}
                  onSave={() => void saveCaption()} onPreview={(offset) => {
                    video.current?.pause()
                    seek(project.start + Math.min(project.end - project.start, Math.max(0, offset)))
                    setOverlay(true)
                  }}/>}
              </section>
              <section className="inspector" aria-label="字幕审校">
                <div className="panel-head"><h2><AudioLines size={17}/> 字幕审校</h2><span className="check-count"><Flag size={13}/> {count} 条待复核</span></div>
                <div className="inspector-body">
                  <div className="tabs" role="group" aria-label="字幕过滤">
                    {([['all', '全部字幕'], ['flagged', '待复核'], ['gaps', '漏句候选']] as const).map(([key, label]) =>
                      <button key={key} className={view === key ? 'on' : ''} aria-pressed={view === key} onClick={() => { setView(key); setEditing(false); setSplitInfo(undefined); list.current?.scrollTo(0, 0) }}>{label}{key === 'gaps' && project.candidates.length > 0 && <span>{project.candidates.length}</span>}</button>)}
                  </div>
                  {view !== 'gaps' && <label className="search"><Search size={15}/><input aria-label="搜索字幕" placeholder="搜索日文、中文或时间" value={query} onChange={(e) => setQuery(e.target.value)}/>{query && <button type="button" className="icon" aria-label="清除搜索" onClick={() => setQuery('')}><X size={15}/></button>}</label>}
                  <div className="cue-list" ref={list}>
                    {view === 'gaps' ? (project.candidates.length ? project.candidates.map((gap) => <article className={`gap-row ${selected === gap.id ? 'current' : ''}`} key={gap.id}>
                      <button className="time-jump" aria-label={`回听 ${time(gap.start, true)}`} onClick={() => previewCandidate(gap)}>{time(gap.start, true)}<Play size={12}/></button>
                      {gap.kind === 'overlap' ? <p>疑似叠话</p> : <p lang="ja">{gap.ja}{gap.kind && gap.kind !== 'gap' && <small lang="zh-CN" className="gap-kind">{gap.kind === 'in-cue' ? '长句内部' : '短空档'}</small>}</p>}
                      <div className="gap-actions">{gap.cue_id ? <button className="mini" onClick={() => openCandidateCue(gap)}>查看原句</button>
                        : gap.kind !== 'overlap' && <button className="mini" disabled={busy || projectLocked} onClick={() => void accept(gap)}>加入字幕</button>}
                        <button className="mini" disabled={busy || projectLocked} onClick={() => openReview(gap, true)}>Gemini 校对</button>
                      </div>
                    </article>) : <div className="list-empty">暂无漏句候选</div>) :
                    visible.length ? visible.map((cue) => <button id={`cue-${cue.id}`} className={`cue ${cue.id === selected ? 'current' : ''}`} key={cue.id}
                      title="跳到原片并编辑字幕" onClick={() => focusCue(cue, true)}>
                      <span className="cue-time">{time(cue.start)}{flagged(cue) && <Flag size={12} aria-label="待复核"/>}</span>
                      <span className="cue-text"><span lang="ja">{cue.ja}</span><strong>{cue.zh || '待填中文'}</strong></span>
                      {cue.id === selected && <Play size={12} className="cue-play" fill="currentColor"/>}
                    </button>) : <div className="list-empty">未找到符合条件的字幕</div>}
                  </div>
                  {editing && current && view !== 'gaps' && (splitInfo ? <SplitEditor key={current.id}
                    cue={current} info={splitInfo} clock={clock} busy={busy || projectLocked} format={time}
                    onPreview={(at) => void previewWindow(Math.max(current.start, at - 900), Math.min(current.end, at + 1000))}
                    onApply={(payload) => void commitSplit(current, payload)}
                    onClose={() => setSplitInfo(undefined)}/> : <div className="editor" aria-label="编辑字幕">
                    <div className="edit-head"><strong>编辑字幕</strong><span>{time(current.start, true)}</span>
                      <button className="mini" disabled={busy || projectLocked || current.end - current.start < 200}
                        onClick={() => void beginSplit(current)}><Scissors size={13}/> 拆分字幕</button>
                      <button className="icon" aria-label="收起编辑" onClick={() => setEditing(false)}><X size={15}/></button></div>
                    <label>日文<textarea aria-label="日文" rows={2} lang="ja" disabled={busy || projectLocked} value={current.ja} onChange={(e) => change(current.id, { ja: e.target.value })}/></label>
                    <label>简中<textarea aria-label="简中" rows={2} disabled={busy || projectLocked} value={current.zh} onChange={(e) => change(current.id, { zh: e.target.value })}/></label>
                    {(current.flag || current.note) && <div className="cue-review">
                      <div className="cue-review-summary">
                        <p className="cue-note"><Flag size={13}/>{current.flag || current.note}</p>
                        {project.media && <button className="mini" onClick={() => void previewWindow(current.start, current.end)}><Play size={12}/> 回听原句</button>}
                      </div>
                      {suggestion && <div className="cue-suggestion">
                        <dl><dt>建议日文</dt><dd lang="ja">{suggestion.ja}</dd><dt>建议简中</dt><dd>{suggestion.zh}</dd></dl>
                        <button className="mini" disabled={busy || projectLocked}
                          onClick={() => change(current.id, { ...suggestion, resolved: true })}>采纳建议</button>
                      </div>}
                    </div>}
                    <label className="resolved"><input type="checkbox" disabled={busy || projectLocked} checked={current.resolved} onChange={(e) => change(current.id, { resolved: e.target.checked })}/> 标为已复核</label>
                    <button className="mini gemini-edit-button" disabled={busy || projectLocked} onClick={() => openReview(current)}>Gemini 校对</button>
                  </div>)}
                </div>
              </section>
              <Timeline project={project} selected={selected} clock={clock} seek={seek} focus={focusCue}/>
            </div>
            <footer className="workspace-foot"><span>{status ? <Check size={14}/> : <span className="footdot"/>}{status || (dirty.length ? `${dirty.length} 条未保存修改` : '本地文件')}</span><span>{project.model}</span></footer>
          </>}
      </main>
    </div>
    <dialog ref={dialog} aria-labelledby="new-title">
      <form onSubmit={(event) => void start(event)}>
        <div className="dialog-title"><h2 id="new-title">新建字幕工程</h2><button type="button" aria-label="关闭" className="icon" onClick={() => dialog.current?.close()}><X size={20}/></button></div>
        <label>本地原片<select required value={newMedia} onChange={(e) => setNewMedia(e.target.value)}>
          <option value="" disabled>从本地媒体库选择</option>{library.videos.map((item) => <option key={item.id} value={item.id}>{titleOf(item.name)}</option>)}</select></label>
        {!library.videos.length && <p className="fineprint">将原片放入项目的 data/input/videos 后重新加载工作台。</p>}
        <div className="form-row"><label>起始时间（秒）<input name="start" type="number" min="0" step="0.1" defaultValue="0" required/></label>
          <label>处理时长（秒）<input name="duration" type="number" min="10" max="1800" step="0.1" defaultValue="60" required/></label></div>
        <label>翻译方式<select key={String(library.local_translation)} name="translation"
          defaultValue={library.local_translation ? 'local' : 'none'}>
          <option value="local" disabled={!library.local_translation}>
            {library.local_translation ? '本地翻译并导出双语字幕' : '本地翻译（尚未安装模型）'}
          </option>
          <option value="none">仅生成日语底稿</option>
          <option value="neon">Neon 翻译（发送日文、时间码和命中词表）</option>
        </select></label>
        {error && <p className="form-error" role="alert">{error}</p>}
        <div className="dialog-actions"><button type="button" className="secondary" onClick={() => dialog.current?.close()}>取消</button><button className="primary" disabled={busy || !newMedia}><Play size={15}/> 开始生成</button></div>
      </form>
    </dialog>
    {review && project && <GeminiReview time={time(review.target.start, true)} mediaAvailable={Boolean(project.media)}
      frameAvailable={Boolean(project.media && /\.(mp4|webm|m4v)$/i.test(project.name))}
      onClose={() => setReview(undefined)}
      onDownload={async (frame) => {
        const response = await request(`/api/projects/${project.id}/gemini-review/packet`, 'POST', {
          revision: project.revision, id: review.target.id, candidate: review.candidate, frame,
        })
        await downloadFile(response, `gemini-review-${review.target.start}.zip`)
      }}
      onPreview={(text) => api<ReviewPreview>(`/api/projects/${project.id}/gemini-review/import`, 'POST', {
        revision: project.revision, id: review.target.id, candidate: review.candidate, text,
      })}
      onApply={async (text) => {
        const saved = await api<{ project: Project; id: string }>(`/api/projects/${project.id}/gemini-review/import`, 'POST', {
          revision: project.revision, id: review.target.id, candidate: review.candidate, text, apply: true,
        })
        load(saved.project, saved.id)
        seek(review.target.start)
        setStatus('已保存 Gemini 校对建议')
      }}/>}
  </div>
}

function Timeline({ project, clock, seek, selected, focus }: { project: Project; clock: number; selected: string; seek: (ms: number) => void; focus: (cue: Gap, edit?: boolean) => void }) {
  const duration = Math.max(1, project.end - project.start)
  const percentage = (ms: number) => Math.min(100, Math.max(0, (ms - project.start) / duration * 100))
  const marker = percentage(clock)
  const tracks = [{ label: '日文', kind: 'ja' }, { label: '简中', kind: 'zh' }] as const
  return <section className="timeline" aria-label="字幕时间轴">
    <div className="panel-head"><h2><Film size={17}/> 时间轴</h2><span className="timeline-range">{time(project.start)} 至 {time(project.end)}</span></div>
    <div className="timeline-inner">
      <div className="axis-name">原片时间</div>
      <div className="axis">
        {Array.from({ length: 6 }, (_, i) => <span key={i} style={{ left: `${i * 20}%` }}>{time(project.start + duration * i / 5)}</span>)}
        <input type="range" min={project.start} max={project.end} step={50} value={Math.min(project.end, Math.max(project.start, clock))} aria-label="跳转原片时间" aria-valuetext={time(clock, true)} onChange={(e) => seek(Number(e.target.value))}/>
      </div>
      {tracks.map((track) => <div className="track" key={track.kind}>
        <span>{track.label}</span>
        <div className={`lane ${track.kind}`}>
          {project.cues.filter((cue) => cue[track.kind]).map((cue) => <button key={cue.id} className={`clip ${selected === cue.id ? 'selected' : ''} ${flagged(cue) ? 'flagged' : ''}`}
            style={{ left: `${percentage(cue.start)}%`, width: `${percentage(cue.end) - percentage(cue.start)}%` }} title={`${time(cue.start)} ${cue[track.kind]}`}
            aria-label={`${track.label}字幕 ${time(cue.start)}`} tabIndex={-1} onClick={() => focus(cue, true)}/>)}
          <div className="playhead" style={{ left: `${marker}%` }} />
        </div>
      </div>)}
    </div>
  </section>
}

createRoot(document.getElementById('root')!).render(<App/>)
