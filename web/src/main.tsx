import { Suspense, lazy, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Activity, AudioLines, BookMarked, Check, ChevronDown, ChevronRight, CircleAlert, Clapperboard, Cpu, Download, FileVideo, Film, Flag, FolderOpen, KeyRound, Keyboard, Maximize2, Moon, Music2, PanelLeftClose, PanelLeftOpen, Pause, Pencil, Play, Plug, Plus, Redo2, RefreshCw, RotateCcw, Save, Search, Share2, ShieldCheck, SkipBack, SkipForward, SlidersHorizontal, Sun, Trash2, Type, Undo2, Volume2, VolumeX, X } from 'lucide-react'
import '@fontsource-variable/dm-sans'
import './styles/tokens.css'
import './style.css'
import './styles/v2-studio.css'
import './styles/desktop-studio.css'
import './styles/recordly-craft.css'
import { LazyMotion, MotionConfig, domAnimation } from 'motion/react'
import { createRoot } from 'react-dom/client'
import { PopoverMenu } from './components/PopoverMenu'
import { StudioSelect } from './components/StudioSelect'
import { CommandPalette } from './components/CommandPalette'
import type { CommandItem } from './components/CommandPalette'
import { EngineConnectPanel, isLikelyNetworkError } from './components/EngineConnectPanel'
import type { EngineDisconnectReason } from './components/EngineConnectPanel'
import { installEngineFetchInterceptor, isHostedOrigin, mediaUrl } from './engineConfig'

installEngineFetchInterceptor()
import { CaptionOverlay } from './CaptionOverlay'
import { CaptionSettings, defaultLayout, readLayout, resetPositions, storeLayout } from './CaptionSettings'
import type { CaptionLayout, CaptionPreset } from './CaptionSettings'
import { SplitEditor } from './SplitEditor'
import type { SplitInfo, SplitPayload } from './SplitEditor'
import type { ReviewPreview } from './GeminiReview'
import { EpisodeEditor } from './EpisodeEditor'
import type { EpisodeDraft, RadioCatalog } from './EpisodeEditor'
import type { SubtitleReplaceItem } from './SubtitleSearchReplace'
import { SeriesGlossary } from './SeriesGlossary'
import type { SharedGlossary } from './GlossaryLibrary'
import type { SongTitleCard } from './LyricsAlignPanel'
import type { CueRowItem } from './CueRow'
import { VirtualCueList } from './VirtualCueList'
import { CueEditor } from './CueEditor'
import { TimingToolsPanel } from './TimingToolsPanel'
import { ProjectGlossaryPanel } from './ProjectGlossaryPanel'
import { NewProjectDialog } from './NewProjectDialog'
import type { ImportSubmitPayload, TranscribeSubmitPayload } from './NewProjectDialog'
import { Timeline } from './Timeline'
import { StudioSheet } from './StudioSheet'
import { SegmentedControl } from './SegmentedControl'
import { registerStudioModalHandler, StudioModal, ToastBar } from './StudioModal'
import type { StudioModalRequest } from './StudioModal'
import { useStudioPreferences } from './hooks/useStudioPreferences'
import { useCueHistory } from './hooks/useCueHistory'
import { measureCue } from './subtitleMetrics'

type ProjectTool = 'episode' | 'glossary' | 'speakerCluster' | 'projectGlossary' | 'timingTools' | 'termDiscovery'
  | 'lyricsAlign' | 'searchReplace' | 'share' | 'burn'

const projectToolLabels: Record<ProjectTool, string> = {
  episode: '关联剧集', glossary: '系列词表', speakerCluster: '说话人聚类',
  projectGlossary: '工程词表', timingTools: '调轴 / 换源', termDiscovery: '术语发现',
  lyricsAlign: '歌词对齐', searchReplace: '查找替换', share: '分享视频', burn: '硬压成品',
}

const utilityLabels = { glossary: '术语库', jobs: '任务日志', llm: '模型 API', doctor: '环境自检', engine: '本机 GPU 引擎' }

const MangaWorkbench = lazy(() => import('./MangaWorkbench').then((m) => ({ default: m.MangaWorkbench })))
const GlossaryLibrary = lazy(() => import('./GlossaryLibrary').then((m) => ({ default: m.GlossaryLibrary })))
const JobsPanel = lazy(() => import('./JobsPanel').then((m) => ({ default: m.JobsPanel })))
const EnvDoctorPanel = lazy(() => import('./EnvDoctorPanel').then((m) => ({ default: m.EnvDoctorPanel })))
const LlmSettingsDrawer = lazy(() => import('./LlmSettingsDrawer').then((m) => ({ default: m.LlmSettingsDrawer })))
const ShareVideo = lazy(() => import('./ShareVideo').then((m) => ({ default: m.ShareVideo })))
const BurnVideo = lazy(() => import('./BurnVideo').then((m) => ({ default: m.BurnVideo })))
const SpeakerClusterPanel = lazy(() => import('./SpeakerClusterPanel').then((m) => ({ default: m.SpeakerClusterPanel })))
const SubtitleSearchReplace = lazy(() => import('./SubtitleSearchReplace').then((m) => ({ default: m.SubtitleSearchReplace })))
const LyricsAlignPanel = lazy(() => import('./LyricsAlignPanel').then((m) => ({ default: m.LyricsAlignPanel })))
const TermDiscoveryPanel = lazy(() => import('./TermDiscoveryPanel').then((m) => ({ default: m.TermDiscoveryPanel })))
const GeminiReview = lazy(() => import('./GeminiReview').then((m) => ({ default: m.GeminiReview })))

const panelSkeleton = <div className="panel-skeleton" aria-busy="true" aria-label="正在加载面板"><span/><span/><span/></div>

type Media = { id: string; name: string; audio_only: boolean }
type Summary = { id: string; media: string | null; name: string; title?: string; scene?: 'livestream' | 'live'; has_reference_lyrics?: boolean; start: number; end: number; model: string; audio_only: boolean; audio_track: number }
const PLAYBACK_RATES = [0.75, 1, 1.25, 1.5] as const
type Correction = { ja: string; zh: string }
type Cue = Correction & { id: string; start: number; end: number; note: string; speaker: string; segment_type?: 'dialogue' | 'lyric'; flag: string; resolved: boolean; suggestion?: Correction | null }
type Gap = Pick<Cue, 'id' | 'start' | 'end' | 'ja'> & { kind?: 'gap' | 'short-gap' | 'in-cue' | 'overlap' | 'turn' | 'disagreement'; cue_id?: string | null; reference?: string }
type DialogueScan = { state: 'idle' | 'running' | 'done' | 'error'; error?: string }
type TermHints = Record<string, { source: string; suggested: string; terms: { ja: string; zh: string }[] }>
type SemanticHints = Record<string, { kind: string; detail: string; related?: string }[]>
type DeletedCue = { id: string; start: number; end: number; ja: string; zh: string }
type Project = Summary & { revision: string; glossary_ids?: string[]; cues: Cue[]; deleted_cues?: DeletedCue[]; candidates: Gap[]; dialogue?: Gap[]; dialogue_scan?: DialogueScan; caption_layout?: CaptionLayout | null; term_hints?: TermHints; semantic?: SemanticHints }
type Library = { projects: Summary[]; videos: Media[]; jobs: Job[]; local_translation?: boolean; cloud_translation?: boolean; cloud_model?: string; whisper_turbo?: boolean; vocal_sep?: boolean; unreadable_audio?: string[]; radio?: RadioCatalog }
type Job = { id: string; project: string; media_name: string; state: 'running' | 'done' | 'error' | 'interrupted';
  label: string; step: number; completed: number; total: number; available: boolean; error?: string }
type View = 'all' | 'flagged' | 'pacing' | 'lyric' | 'dialogue' | 'gaps'
const RECONNECTING = '暂时连不上工作台，正在重新连接任务。'
const EMPTY_RADIO: RadioCatalog = { revision: '', series: {}, episodes: {} }
const findingLabel = (kind?: Gap['kind']) => ({
  gap: '漏句候选', 'short-gap': '短空档', 'in-cue': '句中候选', overlap: '疑似叠话',
  turn: '疑似接话', disagreement: '转写分歧',
})[kind || 'gap']

const time = (ms: number, fractions = false) => {
  const seconds = Math.floor(Math.max(0, ms) / 1000)
  const pad = (n: number) => String(n).padStart(2, '0')
  const clock = seconds >= 3600
    ? `${pad(Math.floor(seconds / 3600))}:${pad(Math.floor(seconds / 60) % 60)}:${pad(seconds % 60)}`
    : `${pad(Math.floor(seconds / 60))}:${pad(seconds % 60)}`
  return fractions ? `${clock}.${String(Math.floor(Math.max(0, ms) % 1000)).padStart(3, '0')}` : clock
}

const parseTimeInput = (raw: string): number | null => {
  const value = raw.trim().replace(',', '.')
  if (!value) return null
  const parts = value.split(':')
  if (parts.length === 1) {
    const sec = Number(parts[0])
    return Number.isFinite(sec) && sec >= 0 ? Math.round(sec * 1000) : null
  }
  if (parts.length === 2 || parts.length === 3) {
    const nums = parts.map(Number)
    if (nums.some((n) => !Number.isFinite(n) || n < 0)) return null
    const sec = parts.length === 2 ? nums[0] * 60 + nums[1] : nums[0] * 3600 + nums[1] * 60 + nums[2]
    return Math.round(sec * 1000)
  }
  return null
}

const titleOf = (value: string) => value.replace(/\.[\w]+$/, '').split(' - ')[0].replace('漫步Aqours', '漫步 Aqours')
const libraryTitle = (value: string) => titleOf(value).replace(/^悠闲漫步 Aqours\s*/, 'Aqours ')
const flagged = (cue: Cue, semantic?: SemanticHints) => !cue.zh.trim() || (!cue.resolved && Boolean(cue.flag || semantic?.[cue.id]?.length))
const versionOf = (item: Summary) => item.id.endsWith('-neon-review') ? 'Neon 校对' : item.id.endsWith('-v2') ? '审校版'
  : item.id.includes('validation') ? '验证片段' : '初稿'

class ApiError extends Error {
  constructor(message: string, readonly status: number) { super(message) }
}

async function request(path: string, method = 'GET', body?: object) {
  let response: Response
  try {
    response = await fetch(path, { method, headers: body ? { 'Content-Type': 'application/json' } : undefined,
      body: body ? JSON.stringify(body) : undefined })
  } catch (e) {
    if (isHostedOrigin() && isLikelyNetworkError(e)) {
      throw new ApiError('无法连接到本机 GPU 引擎（127.0.0.1:8765），请确认已运行 .\\start-companion.ps1 并在「本机 GPU 引擎」中完成配对。', 0)
    }
    throw e
  }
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
  const [workspace, setWorkspace] = useState<'subtitle' | 'manga'>(() =>
    window.location.hash === '#manga' ? 'manga' : 'subtitle')
  const [mangaDraftPending, setMangaDraftPending] = useState(false)
  const [library, setLibrary] = useState<Library>({ projects: [], videos: [], jobs: [] })
  const [seriesFilter, setSeriesFilter] = useState('')
  const [projectTool, setProjectTool] = useState<ProjectTool | null>(null)
  const [projectToolCollapsed, setProjectToolCollapsed] = useState(false)
  const [project, setProject] = useState<Project>()
  const [selected, setSelected] = useState('')
  const [clock, setClock] = useState(0)
  const [view, setView] = useState<View>('all')
  const [query, setQuery] = useState('')
  const [dirty, setDirty] = useState<string[]>([])
  const {
    undoStack,
    redoStack,
    pushUndoSnapshot,
    recordCueEdit,
    clearHistory,
    popUndo,
    popRedo,
  } = useCueHistory<Cue>()
  const [playbackRate, setPlaybackRate] = useState<number>(1)
  const [uploadingMedia, setUploadingMedia] = useState(false)
  const [dragOver, setDragOver] = useState(false)
  const [editing, setEditing] = useState(false)
  const [splitInfo, setSplitInfo] = useState<SplitInfo>()
  const [review, setReview] = useState<{ target: Gap; candidate: boolean }>()
  const [playing, setPlaying] = useState(false)
  const [muted, setMuted] = useState(false)
  const [volume, setVolume] = useState(100)
  const [touchVolumeOpen, setTouchVolumeOpen] = useState(false)
  const [overlay, setOverlay] = useState(true)
  const [captionPresets, setCaptionPresets] = useState<CaptionPreset[]>([])
  const [showWaveform, setShowWaveform] = useState(true)
  const [drawCueMode, setDrawCueMode] = useState(false)
  const [captionOpen, setCaptionOpen] = useState(false)
  const [captionDraft, setCaptionDraft] = useState<{ project: string; layout: CaptionLayout }>()
  const [mediaShape, setMediaShape] = useState<{ id: string; aspect: number }>()
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState(false)
  const [status, setStatus] = useState('')
  const [error, setError] = useState('')
  const [job, setJob] = useState<Job>()
  const [sharedGlossaries, setSharedGlossaries] = useState<SharedGlossary[]>([])
  const [utilityDrawer, setUtilityDrawer] = useState<'none' | 'glossary' | 'jobs' | 'doctor' | 'llm' | 'engine'>('none')
  const [engineDisconnected, setEngineDisconnected] = useState<EngineDisconnectReason>('none')
  const [shortcutsOpen, setShortcutsOpen] = useState(false)
  const [inlineReplaceOpen, setInlineReplaceOpen] = useState(false)
  const [inlineReplaceText, setInlineReplaceText] = useState('')
  const [inlineReplaceField, setInlineReplaceField] = useState<'zh' | 'ja'>('zh')
  const [autoSaving, setAutoSaving] = useState(false)
  const [followPlayhead, setFollowPlayhead] = useState(true)
  const [commandOpen, setCommandOpen] = useState(false)
  const [mangaTargetProject, setMangaTargetProject] = useState<string>('')
  const video = useRef<HTMLVideoElement>(null)
  const volumeControl = useRef<HTMLDivElement>(null)
  const stage = useRef<HTMLDivElement>(null)
  const dialog = useRef<HTMLDialogElement>(null)
  const list = useRef<HTMLDivElement>(null)
  const searchInputRef = useRef<HTMLInputElement>(null)
  const workgridRef = useRef<HTMLDivElement>(null)
  const pendingSeek = useRef(0)
  const previewEnd = useRef<number | null>(null)
  const {
    theme,
    setTheme,
    sidebarCollapsed,
    setSidebarCollapsed,
    splitPct,
    setSplitPct,
    splitDragging,
    setSplitDragging,
  } = useStudioPreferences()
  const [modalRequest, setModalRequest] = useState<StudioModalRequest | null>(null)
  const modalResolverRef = useRef<((value: string | boolean | null) => void) | null>(null)

  function openConfirm(request: Omit<StudioModalRequest, 'mode'>): Promise<boolean> {
    return new Promise((resolve) => {
      modalResolverRef.current = (result) => resolve(Boolean(result))
      setModalRequest({ ...request, mode: 'confirm' })
    })
  }

  function openPrompt(request: Omit<StudioModalRequest, 'mode'>): Promise<string | null> {
    return new Promise((resolve) => {
      modalResolverRef.current = (result) => resolve(typeof result === 'string' ? result : null)
      setModalRequest({ ...request, mode: 'prompt' })
    })
  }

  useEffect(() => {
    registerStudioModalHandler((req) => new Promise((resolve) => {
      modalResolverRef.current = resolve
      setModalRequest(req)
    }))
    return () => registerStudioModalHandler(null)
  }, [])

  function handleModalResolve(result: string | boolean | null) {
    const resolver = modalResolverRef.current
    modalResolverRef.current = null
    setModalRequest(null)
    resolver?.(result)
  }

  function load(data: Project, selectedId?: string) {
    setProject(data)
    setProjectTool(null)
    setDrawCueMode(false)
    setCaptionDraft((current) => current?.project === data.id ? current : {
      project: data.id, layout: readLayout(data.id, data.caption_layout, data.audio_only),
    })
    setCaptionOpen(false)
    setSelected(selectedId || data.cues[0]?.id || '')
    setDirty([])
    clearHistory()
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

  const bootstrapWorkspace = useCallback(async (autoOpenGuide = false) => {
    setLoading(true)
    setError('')
    try {
      const data = await api<Library>('/api/library')
      setEngineDisconnected('none')
      setLibrary(data)
      setJob(data.jobs[0])
      if (data.projects[0]) {
        const first = await api<Project>(`/api/projects/${data.projects[0].id}`)
        load(first)
      }
    } catch (e) {
      if (isHostedOrigin()) {
        if (e instanceof ApiError && e.status === 401) {
          setEngineDisconnected('unauthorized')
          if (autoOpenGuide) setUtilityDrawer('engine')
          return
        }
        if ((e instanceof ApiError && e.status === 0) || isLikelyNetworkError(e)) {
          setEngineDisconnected('offline')
          if (autoOpenGuide) setUtilityDrawer('engine')
          return
        }
      }
      setError(String((e as Error).message))
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void bootstrapWorkspace(true)
  }, [bootstrapWorkspace])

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

  const analysisProject = project?.id
  const analysisRunning = project?.dialogue_scan?.state === 'running'
  useEffect(() => {
    if (!analysisProject || !analysisRunning) return
    let active = true
    let timer = 0
    const poll = async () => {
      try {
        const next = await api<{ scan: DialogueScan; findings: Gap[] }>(`/api/projects/${analysisProject}/dialogue-review`)
        if (!active) return
        if (next.scan.state !== 'running') {
          setProject((value) => value?.id === analysisProject ? { ...value, dialogue: next.findings, dialogue_scan: next.scan } : value)
          return
        }
      } catch {
        if (!active) return
      }
      timer = window.setTimeout(poll, 1100)
    }
    timer = window.setTimeout(poll, 700)
    return () => { active = false; window.clearTimeout(timer) }
  }, [analysisProject, analysisRunning])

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
    if (dirty.length && !(await openConfirm({
      title: '切换字幕工程',
      message: '当前工程有未保存的修改。仍要切换工程吗？',
      confirmLabel: '放弃修改并切换',
      danger: true,
    }))) return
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

  function undoEdit() {
    if (!project || !undoStack.length || busy || projectLocked) return
    const prevEntry = popUndo(project.cues, dirty)
    if (!prevEntry) return
    setProject((curr) => curr && curr.id === project.id ? { ...curr, cues: prevEntry.cues } : curr)
    setDirty(prevEntry.dirty)
    setStatus('已撤销上一步编辑')
  }

  function redoEdit() {
    if (!project || !redoStack.length || busy || projectLocked) return
    const nextEntry = popRedo(project.cues, dirty)
    if (!nextEntry) return
    setProject((curr) => curr && curr.id === project.id ? { ...curr, cues: nextEntry.cues } : curr)
    setDirty(nextEntry.dirty)
    setStatus('已重做编辑')
  }

  function change(id: string, patch: Partial<Cue>) {
    if (project) {
      recordCueEdit(id, project.cues, dirty)
    }
    setProject((curr) => curr && { ...curr, cues: curr.cues.map((cue) => cue.id === id ? { ...cue, ...patch } : cue) })
    setDirty((draft) => draft.includes(id) ? draft : [...draft, id])
    setStatus('')
  }

  async function renameCurrentProject() {
    if (!project || busy || projectLocked) return
    const currentName = project.title || episode?.title || titleOf(project.name)
    const nextTitle = await openPrompt({
      title: '重命名字幕工程',
      message: '输入新的工程显示名称（留空可恢复默认原片文件名）：',
      defaultValue: currentName,
      placeholder: titleOf(project.name),
      confirmLabel: '保存名称',
    })
    if (nextTitle === null) return
    setBusy(true)
    setError('')
    try {
      const updated = await api<Summary>(`/api/projects/${project.id}`, 'PATCH', { title: nextTitle })
      setProject((curr) => curr?.id === project.id ? { ...curr, title: updated.title } : curr)
      setLibrary((curr) => ({
        ...curr,
        projects: curr.projects.map((item) => item.id === project.id ? { ...item, title: updated.title } : item),
      }))
      setStatus(updated.title ? '工程名称已更新' : '已恢复默认工程名称')
    } catch (e) { setError((e as Error).message) }
    finally { setBusy(false) }
  }

  async function deleteCurrentProject() {
    if (!project || busy || projectLocked) return
    const label = project.title || episode?.title || titleOf(project.name)
    const confirmed = await openConfirm({
      title: '永久删除字幕工程',
      message: `确定永久删除字幕工程「${label}」吗？\n\n这会删除工程目录内的字幕与压制缓存（不会删除 data/input/ 中的原始音视频）。`,
      confirmLabel: '确认删除',
      danger: true,
    })
    if (!confirmed) return
    setBusy(true)
    setError('')
    try {
      const removedId = project.id
      await api<{ deleted: string }>(`/api/projects/${removedId}`, 'DELETE')
      const nextLib = await api<Library>('/api/library')
      setLibrary(nextLib)
      if (nextLib.projects[0]) {
        const nextProj = await api<Project>(`/api/projects/${nextLib.projects[0].id}`)
        load(nextProj)
      } else {
        setProject(undefined)
        setDirty([])
        clearHistory()
      }
      setStatus('字幕工程已删除')
    } catch (e) { setError((e as Error).message) }
    finally { setBusy(false) }
  }

  async function uploadMediaFile(file: File): Promise<string | null> {
    if (uploadingMedia) return null
    setUploadingMedia(true)
    setError('')
    try {
      const response = await fetch(`/api/media/upload?filename=${encodeURIComponent(file.name)}`, {
        method: 'POST',
        body: file,
      })
      if (!response.ok) {
        const payload = await response.json().catch(() => ({}))
        throw new Error(typeof payload.detail === 'string' ? payload.detail : '素材上传失败。')
      }
      const uploaded = await response.json() as Media & { size: number }
      const nextLib = await api<Library>('/api/library')
      setLibrary(nextLib)
      setStatus(`素材已导入：${uploaded.name}`)
      return uploaded.id
    } catch (e) { setError((e as Error).message); return null }
    finally { setUploadingMedia(false) }
  }

  async function saveRevision(): Promise<string | null> {
    if (!project) return null
    if (!dirty.length) return project.revision
    setError('')
    try {
      const next = await api<Pick<Project, 'revision' | 'dialogue' | 'term_hints' | 'semantic'>>(`/api/projects/${project.id}`, 'PUT', {
        revision: project.revision, cues: project.cues.filter((c) => dirty.includes(c.id)),
      })
      setProject((curr) => curr?.id === project.id
        ? { ...curr, ...next, cues: [...curr.cues].sort((a, b) => a.start - b.start) }
        : curr)
      setDirty([])
      setStatus('已保存')
      return next.revision
    } catch (e) {
      setError((e as Error).message)
      return null
    }
  }

  async function save() {
    return Boolean(await saveRevision())
  }

  async function applyInlineReplace() {
    if (!project || !query.trim() || busy || projectLocked) return
    const needle = query
    const updates = project.cues.flatMap((cue) => {
      const source = inlineReplaceField === 'zh' ? (cue.zh || '') : (cue.ja || '')
      if (!source.includes(needle)) return []
      const next = source.split(needle).join(inlineReplaceText)
      return [{ id: cue.id, [inlineReplaceField]: next }]
    })
    if (!updates.length) return
    await applyBatchReplace(updates, { retranslateAfter: false, provider: 'local' })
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
    if (!project) return false
    setBusy(true)
    setError('')
    try {
      const layout = await api<CaptionLayout>(`/api/projects/${project.id}/caption-layout`, 'PUT',
        { ...caption, aspect: captionAspect })
      setCaptionDraft({ project: project.id, layout })
      setProject((current) => current?.id === project.id ? { ...current, caption_layout: layout } : current)
      storeLayout(project.id, null)
      setStatus('字幕样式已保存')
      return true
    } catch (e) { setError((e as Error).message); return false }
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

  function reviewAt(gap: Gap) {
    setView('gaps')
    setEditing(false)
    setSplitInfo(undefined)
    previewCandidate(gap)
    requestAnimationFrame(() => document.getElementById(`finding-${gap.id}`)?.scrollIntoView({ block: 'nearest' }))
  }

  async function analyzeDialogue() {
    if (!project || busy) return
    setBusy(true)
    setError('')
    try {
      if (!await save()) return
      const current = project.id
      const scan = await api<DialogueScan>(`/api/projects/${current}/dialogue-review`, 'POST')
      setProject((value) => value?.id === current ? { ...value, dialogue_scan: scan } : value)
    } catch (e) { setError((e as Error).message) }
    finally { setBusy(false) }
  }

  function openCandidateCue(gap: Gap) {
    const cue = project?.cues.find((row) => row.id === gap.cue_id)
    if (cue) openCueForReview(cue, gap.start)
  }

  function openCueForReview(cue: Cue, start = cue.start) {
    video.current?.pause()
    setView('all')
    setQuery('')
    focusCue(cue, true)
    if (start !== cue.start) seek(start)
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

  function adjustCueTime(cue: Cue, field: 'start' | 'end', nextMs: number) {
    const rounded = Math.max(0, Math.round(nextMs))
    if (field === 'start') {
      const clamped = Math.min(rounded, Math.max(0, cue.end - 100))
      if (clamped !== cue.start) change(cue.id, { start: clamped })
    } else {
      const clamped = Math.max(rounded, cue.start + 100)
      if (clamped !== cue.end) change(cue.id, { end: clamped })
    }
  }

  function dragCueEdge(cueId: string, field: 'start' | 'end', nextMs: number) {
    const rounded = Math.max(0, Math.round(nextMs))
    setProject((curr) => curr ? {
      ...curr,
      cues: curr.cues.map((cue) => {
        if (cue.id !== cueId) return cue
        if (field === 'start') return { ...cue, start: Math.min(rounded, Math.max(0, cue.end - 100)) }
        return { ...cue, end: Math.max(rounded, cue.start + 100) }
      }),
    } : curr)
    setDirty((list) => list.includes(cueId) ? list : [...list, cueId])
    setStatus('')
  }

  async function insertCueRange(startMs: number, endMs: number) {
    if (!project || busy || projectLocked) return
    setBusy(true)
    setError('')
    try {
      const revision = await saveRevision()
      if (!revision) return
      const result = await api<{ id: string; project: Project }>(`/api/projects/${project.id}/insert-cue`, 'POST', {
        revision, start_ms: startMs, end_ms: endMs,
      })
      setProject(result.project)
      setDrawCueMode(false)
      setView('all')
      setQuery('')
      setStatus('已在波形上新建字幕，请填写日文与简中')
      const created = result.project.cues.find((entry) => entry.id === result.id)
      if (created) {
        focusCue(created, true)
        requestAnimationFrame(() => document.getElementById(`cue-${created.id}`)?.scrollIntoView({ block: 'nearest' }))
        void previewWindow(created.start, created.end)
      }
    } catch (e) { setError((e as Error).message) }
    finally { setBusy(false) }
  }

  async function mergeCueWithNext(cue: Cue, nextCue: Cue) {
    if (!project || busy) return
    setBusy(true)
    setError('')
    try {
      const revision = await saveRevision()
      if (!revision) return
      const result = await api<{ id: string; project: Project }>(`/api/projects/${project.id}/merge`, 'POST', {
        revision, id: cue.id, next_id: nextCue.id,
      })
      setProject(result.project)
      setStatus('已与下句合并并保存')
      const kept = result.project.cues.find((entry) => entry.id === result.id)
      if (kept) {
        focusCue(kept, true)
        requestAnimationFrame(() => document.getElementById(`cue-${kept.id}`)?.scrollIntoView({ block: 'nearest' }))
      }
    } catch (e) { setError((e as Error).message) }
    finally { setBusy(false) }
  }

  async function deleteCue(cue: Cue) {
    if (!project || busy) return
    setBusy(true)
    setError('')
    try {
      const revision = await saveRevision()
      if (!revision) return
      const result = await api<{ id: string; project: Project }>(`/api/projects/${project.id}/delete-cue`, 'POST', {
        revision, id: cue.id,
      })
      setProject(result.project)
      setStatus('已删除字幕（可在底部恢复）')
      const next = result.project.cues.find((entry) => entry.id === result.id)
      if (next) {
        focusCue(next, true)
        requestAnimationFrame(() => document.getElementById(`cue-${next.id}`)?.scrollIntoView({ block: 'nearest' }))
      }
    } catch (e) { setError((e as Error).message) }
    finally { setBusy(false) }
  }

  async function restoreCue(cueId: string) {
    if (!project || busy) return
    setBusy(true)
    setError('')
    try {
      const revision = await saveRevision()
      if (!revision) return
      const result = await api<{ id: string; project: Project }>(`/api/projects/${project.id}/restore-cue`, 'POST', {
        revision, id: cueId,
      })
      setProject(result.project)
      setView('all')
      setStatus('已恢复字幕')
      const restored = result.project.cues.find((entry) => entry.id === result.id)
      if (restored) {
        focusCue(restored, true)
        requestAnimationFrame(() => document.getElementById(`cue-${restored.id}`)?.scrollIntoView({ block: 'nearest' }))
      }
    } catch (e) { setError((e as Error).message) }
    finally { setBusy(false) }
  }

  async function retranslateCueIds(ids: string[], initialRevision?: string, provider: 'local' | 'cloud' = 'local'): Promise<number> {
    if (!project || !ids.length) return 0
    const firstRev = initialRevision ?? await saveRevision()
    if (!firstRev) return 0
    let rev: string = firstRev
    let updatedCount = 0
    for (let i = 0; i < ids.length; i += 60) {
      const chunk = ids.slice(i, i + 60)
      const res: { updated: { id: string }[]; project: Project } = await api(
        `/api/projects/${project.id}/retranslate`, 'POST', { revision: rev, ids: chunk, provider },
      )
      rev = res.project.revision
      setProject(res.project)
      updatedCount += res.updated.length
    }
    return updatedCount
  }

  async function runPartialRetranslate(ids: string[], provider: 'local' | 'cloud' = 'local') {
    if (!project || busy || !ids.length) return
    setBusy(true)
    setError('')
    try {
      const count = await retranslateCueIds(ids, undefined, provider)
      if (count > 0) setStatus(provider === 'cloud' ? `已用在线 API 润色 ${count} 条字幕` : `已局部重译 ${count} 条字幕`)
    } catch (e) { setError((e as Error).message) }
    finally { setBusy(false) }
  }

  async function applyBatchReplace(updates: SubtitleReplaceItem[], options: { retranslateAfter: boolean; provider: 'local' | 'cloud' }) {
    if (!project || busy || !updates.length) return
    setBusy(true)
    setError('')
    try {
      const byId = new Map(updates.map((item) => [item.id, item]))
      const dirtySet = new Set(dirty)
      const changedCues = project.cues.map((cue) => {
        const patch = byId.get(cue.id)
        if (!patch) return cue
        return {
          ...cue,
          ...(patch.ja !== undefined ? { ja: patch.ja } : {}),
          ...(patch.zh !== undefined ? { zh: patch.zh } : {}),
        }
      })
      const payloadCues = changedCues.filter((cue) => byId.has(cue.id) || dirtySet.has(cue.id))
      const next = await api<Pick<Project, 'revision' | 'dialogue' | 'term_hints' | 'semantic'>>(`/api/projects/${project.id}`, 'PUT', {
        revision: project.revision, cues: payloadCues,
      })
      setProject((curr) => curr?.id === project.id
        ? { ...curr, ...next, cues: [...changedCues].sort((a, b) => a.start - b.start) }
        : curr)
      setDirty([])
      const canUseProvider = options.provider === 'cloud' ? Boolean(library.cloud_translation) : Boolean(library.local_translation)
      if (options.retranslateAfter && canUseProvider) {
        const count = await retranslateCueIds(updates.map((item) => item.id), next.revision, options.provider)
        setStatus(options.provider === 'cloud' ? `已批量替换并用在线 API 润色 ${count} 条字幕` : `已批量替换并重译 ${count} 条字幕`)
      } else {
        setStatus(`已批量替换 ${updates.length} 条字幕并保存`)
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

  async function submitTranscribe(payload: TranscribeSubmitPayload): Promise<boolean> {
    if (dirty.length && !(await openConfirm({
      title: '生成新工程',
      message: '当前工程有未保存的修改。仍要生成新工程吗？',
      confirmLabel: '继续生成',
    }))) return false
    setBusy(true)
    setError('')
    try {
      const next = await api<Job>('/api/jobs', 'POST', payload)
      setJob(next)
      return true
    } catch (e) { setError((e as Error).message); return false }
    finally { setBusy(false) }
  }

  async function submitImport(payload: ImportSubmitPayload): Promise<boolean> {
    if (dirty.length && !(await openConfirm({
      title: '导入新工程',
      message: '当前工程有未保存的修改。仍要导入新工程吗？',
      confirmLabel: '继续导入',
    }))) return false
    setBusy(true)
    setError('')
    try {
      const imported = await api<{ id: string; imported_cues: number; project: Project }>('/api/projects/import-subtitles', 'POST', payload)
      const nextLib = await api<Library>('/api/library')
      setLibrary(nextLib)
      load(imported.project)
      setStatus(`已导入外部字幕（共 ${imported.imported_cues} 条）并打开工程`)
      return true
    } catch (e) { setError((e as Error).message); return false }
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

  const radio = library.radio ?? EMPTY_RADIO
  const episode = project ? radio.episodes[project.id] : undefined
  const seriesOptions = useMemo(() => Object.entries(radio.series).sort((a, b) => a[1].localeCompare(b[1], 'zh-CN')), [radio.series])
  const libraryProjects = useMemo(() => {
    if (!seriesFilter) return library.projects
    if (seriesFilter === 'unassigned') return library.projects.filter((item) => item.audio_only && !radio.episodes[item.id])
    return library.projects.filter((item) => radio.episodes[item.id]?.series_id === seriesFilter)
      .sort((a, b) => radio.episodes[a.id].number - radio.episodes[b.id].number || a.start - b.start)
  }, [library.projects, radio.episodes, seriesFilter])

  async function saveEpisode(value: EpisodeDraft | null) {
    if (!project) return
    setBusy(true)
    try {
      const updated = await api<RadioCatalog>(`/api/projects/${project.id}/radio-episode`, 'PUT', {
        revision: radio.revision, episode: value,
      })
      setLibrary((current) => ({ ...current, radio: updated }))
      if (seriesFilter) setSeriesFilter(updated.episodes[project.id]?.series_id || 'unassigned')
      setProjectTool((current) => current === 'episode' || current === 'glossary' ? null : current)
      setStatus(value ? '分集已保存' : '已取消分集归属')
      void refreshTermHints(project.id)
    } catch (error) {
      if (error instanceof ApiError && error.status === 409) setLibrary(await api<Library>('/api/library'))
      throw error
    } finally { setBusy(false) }
  }

  const current = project?.cues.find((cue) => cue.id === selected)
  const currentIndex = current && project ? project.cues.findIndex((cue) => cue.id === current.id) : -1
  const nextCueInOrder = currentIndex >= 0 && project && currentIndex + 1 < project.cues.length ? project.cues[currentIndex + 1] : undefined
  const semanticHints = current && !current.resolved ? project?.semantic?.[current.id] ?? [] : []
  const termHint = current && project?.term_hints?.[current.id]
  const visibleTermHint = termHint?.source === current?.ja ? termHint : undefined

  const handleSelectCue = useCallback((cue: CueRowItem) => {
    setSelected(cue.id)
    setEditing(true)
    setSplitInfo(undefined)
    previewEnd.current = null
    setClock(cue.start)
    pendingSeek.current = cue.start / 1000
    if (video.current && video.current.readyState >= 1) video.current.currentTime = cue.start / 1000
  }, [])

  async function refreshTermHints(id: string) {
    try {
      const hints = await api<TermHints>(`/api/projects/${id}/term-hints`)
      setProject((value) => value?.id === id ? { ...value, term_hints: hints } : value)
    } catch (e) { setError((e as Error).message) }
  }
  const findings = useMemo(() => {
    const gaps = project?.candidates ?? []
    if (!project?.audio_only || !project.dialogue?.length) return gaps
    return [...gaps, ...project.dialogue.filter((item) => item.kind !== 'overlap' || !gaps.some(
      (gap) => gap.kind === 'overlap' && gap.start < item.end && item.start < gap.end,
    ))].sort((a, b) => a.start - b.start)
  }, [project?.audio_only, project?.candidates, project?.dialogue])
  const suggestion = current && !current.resolved ? current.suggestion : null
  const projectLocked = Boolean(project && job?.project === project.id && job.state === 'running')
  const running = job?.state === 'running' || library.jobs.some((item) => item.id !== job?.id && item.state === 'running')
  const dialogue = project?.cues.filter((cue) => clock >= cue.start && clock < cue.end) ?? []
  const caption = captionDraft?.project === project?.id && captionDraft ? captionDraft.layout : defaultLayout(project?.audio_only)
  const captionAspect = mediaShape?.id === project?.id && mediaShape ? mediaShape.aspect : caption.aspect
  const readabilityMap = useMemo(() => {
    const map = new Map<string, ReturnType<typeof measureCue>>()
    for (const cue of project?.cues ?? []) map.set(cue.id, measureCue(cue))
    return map
  }, [project?.cues])
  const pacingCount = useMemo(
    () => (project?.cues ?? []).filter((cue) => readabilityMap.get(cue.id)?.hasWarning).length,
    [project?.cues, readabilityMap],
  )
  const currentReadability = current ? readabilityMap.get(current.id) : undefined
  const lyricCount = useMemo(
    () => (project?.cues ?? []).filter((cue) => cue.segment_type === 'lyric').length,
    [project?.cues],
  )
  const count = project?.cues.filter((cue) => flagged(cue, project.semantic)).length || 0
  const text = query.trim().toLowerCase()
  const visible = project?.cues.filter((cue) => {
    if (view === 'flagged' && !flagged(cue, project.semantic)) return false
    if (view === 'pacing' && !readabilityMap.get(cue.id)?.hasWarning) return false
    if (view === 'lyric' && cue.segment_type !== 'lyric') return false
    if (view === 'dialogue' && cue.segment_type === 'lyric') return false
    return !text || `${cue.speaker || ''} ${cue.ja} ${cue.zh} ${time(cue.start)}`.toLowerCase().includes(text)
  }) || []
  const speakers = useMemo(() => {
    const names = new Set<string>()
    for (const cue of project?.cues ?? []) {
      const s = cue.speaker?.trim()
      if (s) names.add(s)
    }
    for (const key of Object.keys(caption.speaker_colors ?? {})) {
      const s = key.trim()
      if (s) names.add(s)
    }
    return [...names]
  }, [project?.cues, caption.speaker_colors])
  const moveCue = (offset: number) => {
    if (!project) return
    const listSource = visible.length ? visible : project.cues
    if (!listSource.length) return
    const index = listSource.findIndex((cue) => cue.id === selected)
    const nextIdx = index === -1 ? (offset > 0 ? 0 : listSource.length - 1)
      : Math.max(0, Math.min(index + offset, listSource.length - 1))
    const next = listSource[nextIdx]
    if (next) {
      focusCue(next, editing)
      requestAnimationFrame(() => document.getElementById(`cue-${next.id}`)?.scrollIntoView({ block: 'nearest' }))
    }
  }

  function resolveAndJumpNextFlagged() {
    if (!project || !current || busy || projectLocked) return
    change(current.id, { resolved: true })
    const flaggedList = project.cues.filter((cue) => cue.id !== current.id && flagged(cue, project.semantic))
    if (!flaggedList.length) {
      setStatus('已标为已复核（待复核已清空，请记得保存）')
      return
    }
    const curIndex = project.cues.findIndex((cue) => cue.id === current.id)
    const next = flaggedList.find((cue) => project.cues.findIndex((c) => c.id === cue.id) > curIndex) ?? flaggedList[0]
    focusCue(next, true)
    requestAnimationFrame(() => document.getElementById(`cue-${next.id}`)?.scrollIntoView({ block: 'nearest' }))
  }

  useEffect(() => {
    void api<{ glossaries: SharedGlossary[] }>('/api/glossaries')
      .then((data) => setSharedGlossaries(data.glossaries))
      .catch(() => {})
    void api<{ presets: CaptionPreset[] }>('/api/caption-presets')
      .then((data) => setCaptionPresets(data.presets))
      .catch(() => {})
  }, [])

  useEffect(() => {
    if (video.current) video.current.playbackRate = playbackRate
  }, [playbackRate, project?.id])

  const lastTriggerRef = useRef<HTMLElement | null>(null)
  const rememberTrigger = (el?: HTMLElement | null) => {
    const node = el ?? (document.activeElement instanceof HTMLElement ? document.activeElement : null)
    if (node) lastTriggerRef.current = node
  }
  const restoreTriggerFocus = () => {
    const node = lastTriggerRef.current
    if (node && node.isConnected) {
      requestAnimationFrame(() => node.focus())
    }
  }

  function selectProjectTool(tool: ProjectTool) {
    setUtilityDrawer('none')
    setProjectToolCollapsed(false)
    setProjectTool((current) => current === tool ? null : tool)
  }

  function closeProjectTool() {
    setProjectTool(null)
    restoreTriggerFocus()
  }

  function closeUtilityDrawer() {
    setUtilityDrawer('none')
    restoreTriggerFocus()
  }

  const shortcutActions = useRef({
    active: false,
    dismissTopLayer: () => false as boolean,
    save: () => {},
    resolveNext: () => {},
    undo: () => {},
    redo: () => {},
    move: (_offset: number) => {},
    replay: () => {},
    togglePlay: () => {},
  })
  shortcutActions.current = {
    active: workspace === 'subtitle' && Boolean(project) && !review && !splitInfo,
    dismissTopLayer: () => {
      const openDetails = document.querySelector<HTMLDetailsElement>('.top details[open]')
      if (openDetails) {
        openDetails.removeAttribute('open')
        const summary = openDetails.querySelector<HTMLElement>('summary')
        if (summary) requestAnimationFrame(() => summary.focus())
        return true
      }
      if (utilityDrawer !== 'none') { closeUtilityDrawer(); return true }
      if (projectTool) { closeProjectTool(); return true }
      return false
    },
    save: () => {
      if (!dirty.length || busy || projectLocked) return
      setBusy(true)
      void save().finally(() => setBusy(false))
    },
    resolveNext: () => resolveAndJumpNextFlagged(),
    undo: () => undoEdit(),
    redo: () => redoEdit(),
    move: (offset: number) => moveCue(offset),
    replay: () => {
      if (current && project?.media) void previewWindow(current.start, current.end)
    },
    togglePlay: () => {
      if (project?.media) void togglePlay()
    },
  }

  const playingCueId = useMemo(() => {
    if (!project || !project.cues.length) return ''
    const exact = project.cues.find((c) => clock >= c.start && clock <= c.end)
    if (exact) return exact.id
    let nearest = project.cues[0]
    for (const c of project.cues) {
      if (c.start <= clock) nearest = c
      else break
    }
    return nearest.id
  }, [project, clock])

  useEffect(() => {
    if (!project || !dirty.length || busy || projectLocked || running || autoSaving) return
    const timer = window.setTimeout(() => {
      setAutoSaving(true)
      void saveRevision().finally(() => setAutoSaving(false))
    }, 1200)
    return () => window.clearTimeout(timer)
  }, [project?.id, dirty, busy, projectLocked, running])

  useEffect(() => {
    function onKeyDown(event: KeyboardEvent) {
      const actions = shortcutActions.current
      if (document.querySelector('dialog[open]')) return
      const target = event.target as HTMLElement | null
      const key = event.key.toLowerCase()
      if ((event.ctrlKey || event.metaKey) && key === 'k') {
        event.preventDefault()
        setCommandOpen((v) => !v)
        return
      }
      if (event.key === 'Escape' && !event.ctrlKey && !event.metaKey && !event.altKey) {
        if (target?.tagName === 'SELECT') return
        if (actions.dismissTopLayer()) {
          event.preventDefault()
          return
        }
      }
      if (!actions.active) return
      const inField = Boolean(target && (target.tagName === 'INPUT' || target.tagName === 'TEXTAREA' || target.tagName === 'SELECT' || target.isContentEditable))
      if ((event.ctrlKey || event.metaKey) && key === 'b') {
        event.preventDefault()
        setSidebarCollapsed((v) => !v)
        return
      }
      if ((event.ctrlKey || event.metaKey) && key === 's') {
        event.preventDefault()
        actions.save()
        return
      }
      if ((event.ctrlKey || event.metaKey) && event.key === 'Enter') {
        event.preventDefault()
        actions.resolveNext()
        return
      }
      if (!inField && (event.ctrlKey || event.metaKey) && key === 'z') {
        event.preventDefault()
        if (event.shiftKey) actions.redo()
        else actions.undo()
        return
      }
      if (!inField && (event.ctrlKey || event.metaKey) && key === 'y') {
        event.preventDefault()
        actions.redo()
        return
      }
      if (event.altKey && !event.ctrlKey && !event.metaKey) {
        if (key === 'n') { event.preventDefault(); actions.move(1); return }
        if (key === 'p') { event.preventDefault(); actions.move(-1); return }
        if (key === 'r') { event.preventDefault(); actions.replay(); return }
      }
      if (inField || event.ctrlKey || event.metaKey || event.altKey) return
      if (key === 'j') { event.preventDefault(); actions.move(1); return }
      if (key === 'k') { event.preventDefault(); actions.move(-1); return }
      if (key === 'r') { event.preventDefault(); actions.replay(); return }
      if (event.code === 'Space') {
        const insideModalOrMenu = Boolean(target?.closest('.studio-sheet, .studio-popover-menu, .command-palette, dialog'))
        if (!insideModalOrMenu) {
          event.preventDefault()
          actions.togglePlay()
        }
      }
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [])

  async function switchWorkspace(next: 'subtitle' | 'manga') {
    if (next === workspace) return
    if (workspace === 'subtitle' && dirty.length) {
      const ok = await openConfirm({
        title: '切换至漫画工作台',
        message: '当前字幕工程有未保存的修改。仍要切换到漫画工作台吗？',
        confirmLabel: '继续切换',
      })
      if (!ok) return
    }
    if (workspace === 'manga' && mangaDraftPending) {
      const ok = await openConfirm({
        title: '放弃未保存气泡修改',
        message: '当前漫画气泡有未保存的修改。放弃修改并切换到字幕工作台吗？',
        confirmLabel: '放弃并切换',
        danger: true,
      })
      if (!ok) return
    }
    setMangaDraftPending(false)
    setProjectTool(null)
    setWorkspace(next)
    window.history.replaceState(null, '', next === 'manga' ? '#manga' : '#subtitle')
  }

  async function retryJobById(jobId: string) {
    if (busy) return
    setBusy(true)
    setError('')
    try {
      const next = await api<Job>(`/api/jobs/${jobId}/retry`, 'POST')
      setJob(next)
      setUtilityDrawer('none')
    } catch (e) { setError((e as Error).message) }
    finally { setBusy(false) }
  }

  const pendingJobsCount = library.jobs.length
  const episodeOpen = projectTool === 'episode'
  const glossaryOpen = projectTool === 'glossary'
  const speakerClusterOpen = projectTool === 'speakerCluster'
  const projectGlossaryOpen = projectTool === 'projectGlossary'
  const timingToolsOpen = projectTool === 'timingTools'
  const termDiscoveryOpen = projectTool === 'termDiscovery'
  const lyricsAlignOpen = projectTool === 'lyricsAlign'
  const searchReplaceOpen = projectTool === 'searchReplace'
  const shareOpen = projectTool === 'share'
  const burnOpen = projectTool === 'burn'

  const projectToolbar = project && workspace === 'subtitle' ?
    <div className="studio-project-bar">
      <div className="heading">
        <div className="heading-row">
          <PopoverMenu
            align="left"
            triggerClassName="project-switcher-trigger"
            menuClassName="project-switcher-menu"
            triggerAriaLabel="切换或管理字幕工程"
            triggerTitle="切换字幕工程（Ctrl+B 展开/收起侧栏）"
            menuAriaLabel="字幕工程切换列表"
            trigger={<>
              <span className="project-switcher-title">{project.title || episode?.title || titleOf(project.name)}</span>
              <ChevronDown size={13}/>
            </>}
          >
            {(close) => <>
              <button type="button" role="menuitem" className="switcher-new-btn" disabled={running}
                onClick={() => { close(); setError(''); dialog.current?.showModal() }}>
                <span className="menu-item-lead"><Plus size={14}/> 新建 / 导入工程</span>
              </button>
              <div className="switcher-divider" role="separator"/>
              <div className="switcher-list">
                {library.projects.map((item) => {
                  const part = radio.episodes[item.id]
                  const label = item.title || part?.title || libraryTitle(item.name)
                  const active = project.id === item.id
                  return <button key={item.id} type="button" role="menuitem" className={active ? 'active' : undefined}
                    onClick={() => { close(); void open(item.id) }}>
                    <span className="menu-item-lead switcher-item-copy">
                      {item.audio_only ? <AudioLines size={13}/> : <Film size={13}/>}
                      <span className="switcher-item-title" title={label}>{label}</span>
                    </span>
                    {active && <Check size={13}/>}
                  </button>
                })}
              </div>
              <div className="switcher-divider" role="separator"/>
              <button type="button" role="menuitem" disabled={busy || projectLocked}
                onClick={() => { close(); void renameCurrentProject() }}>
                <span className="menu-item-lead"><Pencil size={13}/> 重命名当前工程</span>
              </button>
              <button type="button" role="menuitem"
                onClick={() => { close(); setSidebarCollapsed((v) => !v) }}>
                <span className="menu-item-lead">{sidebarCollapsed ? <PanelLeftOpen size={13}/> : <PanelLeftClose size={13}/>} {sidebarCollapsed ? '固定工程侧栏' : '隐藏工程侧栏'}</span>
                <span className="menu-badge">Ctrl+B</span>
              </button>
              <button type="button" role="menuitem" className="danger-item" disabled={busy || projectLocked}
                onClick={() => { close(); void deleteCurrentProject() }}>
                <span className="menu-item-lead"><Trash2 size={13}/> 删除当前工程</span>
              </button>
            </>}
          </PopoverMenu>
          {!project.audio_only && <button
            type="button"
            className={`mini scene-badge ${project.scene === 'live' ? 'live' : ''}`}
            title="点击切换视频场景模式（生放送/综艺 ↔ Live 演出）"
            disabled={busy || projectLocked}
            onClick={async () => {
              const nextScene = project.scene === 'live' ? 'livestream' : 'live'
              setBusy(true)
              setError('')
              try {
                const updated = await api<Summary>(`/api/projects/${project.id}`, 'PATCH', { scene: nextScene })
                setProject((curr) => curr?.id === project.id ? { ...curr, scene: updated.scene } : curr)
                setLibrary((curr) => ({
                  ...curr,
                  projects: curr.projects.map((item) => item.id === project.id ? { ...item, scene: updated.scene } : item),
                }))
                void refreshTermHints(project.id)
                setStatus(nextScene === 'live' ? '已切换为 Live 演出模式（自动启用 Live 词库与双轨翻译风格）' : '已切换为生放送 / 综艺模式')
              } catch (e) { setError((e as Error).message) }
              finally { setBusy(false) }
            }}
          >{project.scene === 'live' ? '♪ Live 演出' : '生放送 / 综艺'}</button>}
        </div>
      </div>
      <div className="actions">
        {(() => {
          const openToolsCount = [
            project.audio_only && episodeOpen,
            Boolean(episode) && glossaryOpen,
            project.audio_only && Boolean(project.media) && speakerClusterOpen,
            projectGlossaryOpen,
            timingToolsOpen,
            termDiscoveryOpen,
            !project.audio_only && lyricsAlignOpen,
          ].filter(Boolean).length
          return <PopoverMenu
            triggerClassName={openToolsCount > 0 ? 'secondary active' : 'secondary'}
            triggerAriaLabel="工程工具"
            triggerTitle="工程辅助工具"
            menuAriaLabel="工程辅助工具"
            disabled={busy || projectLocked}
            trigger={<><SlidersHorizontal size={14}/> 工程工具{openToolsCount > 0 ? <span className="tools-badge">{openToolsCount}</span> : null} <ChevronDown size={13}/></>}
          >
            {(close) => <>
              {project.audio_only && <button type="button" role="menuitem" className={episodeOpen ? 'active' : undefined} disabled={busy || projectLocked}
                onClick={() => { close(); selectProjectTool('episode') }}>
                <span>分集设置</span>{episodeOpen && <Check size={13}/>}
              </button>}
              {episode && <button type="button" role="menuitem" className={glossaryOpen ? 'active' : undefined} disabled={busy || projectLocked}
                onClick={() => { close(); selectProjectTool('glossary') }}>
                <span>系列词表</span>{glossaryOpen && <Check size={13}/>}
              </button>}
              {project.audio_only && project.media && <button type="button" role="menuitem" className={speakerClusterOpen ? 'active' : undefined} disabled={busy || projectLocked}
                onClick={() => { close(); selectProjectTool('speakerCluster') }}>
                <span>角色分组</span>{speakerClusterOpen && <Check size={13}/>}
              </button>}
              <button type="button" role="menuitem" className={projectGlossaryOpen ? 'active' : undefined} disabled={busy || projectLocked}
                onClick={() => { close(); selectProjectTool('projectGlossary') }}>
                <span>工程词库{(project.glossary_ids?.length ?? 0) > 0 ? `（${project.glossary_ids?.length}）` : ''}</span>{projectGlossaryOpen && <Check size={13}/>}
              </button>
              <button type="button" role="menuitem" className={timingToolsOpen ? 'active' : undefined} disabled={busy || projectLocked}
                onClick={() => { close(); selectProjectTool('timingTools') }}>
                <span>调轴 / 换源</span>{timingToolsOpen && <Check size={13}/>}
              </button>
              <button type="button" role="menuitem" className={termDiscoveryOpen ? 'active' : undefined} disabled={busy || projectLocked}
                onClick={() => { close(); selectProjectTool('termDiscovery') }}>
                <span>提取专名</span>{termDiscoveryOpen && <Check size={13}/>}
              </button>
              {!project.audio_only && <button type="button" role="menuitem" className={lyricsAlignOpen ? 'active' : undefined} disabled={busy || projectLocked}
                onClick={() => { close(); selectProjectTool('lyricsAlign') }}>
                <span className="menu-item-lead"><Music2 size={13}/> 歌词对齐</span>{lyricsAlignOpen && <Check size={13}/>}
              </button>}
            </>}
          </PopoverMenu>
        })()}
        <button className={inlineReplaceOpen ? 'secondary active' : 'secondary'} type="button"
          aria-expanded={inlineReplaceOpen} aria-label="查找替换" title="内联查找替换"
          disabled={busy || projectLocked} onClick={() => {
            setCaptionOpen(false)
            if (view === 'gaps') setView('all')
            setInlineReplaceOpen((cur) => {
              const next = !cur
              if (next) requestAnimationFrame(() => searchInputRef.current?.focus())
              return next
            })
          }}><Search size={15}/></button>
        {project.audio_only && project.media && <button className={shareOpen ? 'secondary compact-action active' : 'secondary compact-action'} type="button"
          aria-expanded={shareOpen} aria-label="分享视频" title="分享视频"
          disabled={busy || projectLocked} onClick={async (e) => {
            rememberTrigger(e.currentTarget)
            if (shareOpen) { closeProjectTool(); return }
            setBusy(true)
            try { if (await save()) selectProjectTool('share') }
            finally { setBusy(false) }
          }}><Share2 size={15}/><span>分享视频</span></button>}
        {!project.audio_only && project.media && <button className={burnOpen ? 'secondary compact-action active' : 'secondary compact-action'} type="button"
          aria-expanded={burnOpen} aria-label="硬压成品" title="硬压成品"
          disabled={busy || projectLocked} onClick={async (e) => {
            rememberTrigger(e.currentTarget)
            if (burnOpen) { closeProjectTool(); return }
            setBusy(true)
            try { if (await save()) selectProjectTool('burn') }
            finally { setBusy(false) }
          }}><Film size={15}/><span>硬压成品</span></button>}
        <button className={`secondary save-action ${!dirty.length && !autoSaving ? 'saved-pill' : ''}`}
          aria-label="保存" title={dirty.length ? '立即保存（已开启自动保存，Ctrl+S）' : '所有修改已自动保存'}
          disabled={!dirty.length || busy || projectLocked || autoSaving}
          onClick={async () => { setBusy(true); await save(); setBusy(false) }}>
          <Save size={15}/><span>{autoSaving ? '保存中…' : dirty.length ? '保存' : '已保存'}</span>
        </button>
        <PopoverMenu
          triggerClassName="primary"
          triggerAriaLabel="导出字幕"
          menuAriaLabel="选择导出格式"
          disabled={busy || projectLocked}
          trigger={<><Download size={16}/> 导出字幕 <ChevronDown size={14}/></>}
        >
          {(close) => <>
            {[['ja-zh.srt', '日中双语 SRT'], ['ja-zh.ass', '当前样式 ASS'], ['ja.srt', '日文 SRT'], ['zh-Hans.srt', '简中 SRT']].map(([file, label]) => (
              <button key={file} type="button" role="menuitem" disabled={busy || projectLocked}
                onClick={() => { close(); void download(file) }}>{label}</button>
            ))}
          </>}
        </PopoverMenu>
      </div>
    </div> : null

  return <div className={workspace === 'subtitle' ? 'app subtitle-studio' : 'app'}>
    <header className="top">
      <div className="brand"><span className="brandmark"><Clapperboard size={20} strokeWidth={2.1}/></span><strong>烤肉工坊</strong></div>
      <SegmentedControl as="nav" className="workspace-switch" label="工作台切换" active={workspace}>
        <button type="button" data-option="subtitle" className={workspace === 'subtitle' ? 'on' : ''} aria-current={workspace === 'subtitle' ? 'page' : undefined} onClick={() => switchWorkspace('subtitle')}>字幕工作台</button>
        <button type="button" data-option="manga" className={workspace === 'manga' ? 'on' : ''} aria-current={workspace === 'manga' ? 'page' : undefined} onClick={() => switchWorkspace('manga')}>漫画工作台</button>
      </SegmentedControl>
      {projectToolbar}
      {workspace === 'manga' && <div className="crumb"><ChevronRight size={14}/> 漫画校对工作台</div>}
      <div className="top-tools">
        <button type="button" className="top-tool command-trigger" title="打开全局命令面板（Ctrl+K）"
          aria-label="打开全局命令面板" onClick={() => setCommandOpen(true)}>
          <Search size={13}/><span>命令</span><kbd>Ctrl+K</kbd>
        </button>
        <PopoverMenu
          triggerClassName="top-tool"
          triggerAriaLabel="工作区工具"
          triggerTitle="工作区工具"
          menuAriaLabel="工作区工具"
          trigger={<><SlidersHorizontal size={15}/><ChevronDown size={11}/></>}
        >
          {(close) => <>
            {(Object.entries(utilityLabels) as [keyof typeof utilityLabels, string][]).map(([key, label]) => {
              const Icon = { glossary: BookMarked, jobs: Activity, llm: KeyRound, doctor: ShieldCheck, engine: SlidersHorizontal }[key]
              const badge = key === 'glossary' ? sharedGlossaries.length || null
                : key === 'jobs' ? pendingJobsCount || null
                : key === 'llm' && library.cloud_translation ? '已连' : null
              return <button key={key} type="button" role="menuitem" className={utilityDrawer === key ? 'active' : undefined}
                onClick={() => {
                  close()
                  setProjectTool(null)
                  setUtilityDrawer((current) => current === key ? 'none' : key)
                }}><span className="menu-item-lead"><Icon size={14}/> {label}</span> {badge && <span className="menu-badge">{badge}</span>}</button>
            })}
          </>}
        </PopoverMenu>
        <button type="button" className={theme === 'dark' ? 'top-tool on' : 'top-tool'}
          aria-pressed={theme === 'dark'}
          title={theme === 'dark' ? '切换云母日间模式' : '切换黑曜石夜间模式'}
          onClick={() => setTheme((cur) => cur === 'dark' ? 'light' : 'dark')}>
          {theme === 'dark' ? <Sun size={14}/> : <Moon size={14}/>} {theme === 'dark' ? '日间' : '夜间'}
        </button>
      </div>
      <div className="mode"><i/> 本地工作区</div>
    </header>
    {commandOpen && <CommandPalette
      onClose={() => setCommandOpen(false)}
      items={[
        {
          id: 'cmd-switch-subtitle', group: '工作台与视图', label: '切换到字幕工作台', keywords: 'subtitle video audio',
          icon: <Clapperboard size={14}/>, disabled: workspace === 'subtitle',
          onSelect: () => switchWorkspace('subtitle'),
        },
        {
          id: 'cmd-switch-manga', group: '工作台与视图', label: '切换到漫画工作台', keywords: 'manga comic pdf',
          icon: <BookMarked size={14}/>, disabled: workspace === 'manga',
          onSelect: () => switchWorkspace('manga'),
        },
        {
          id: 'cmd-toggle-theme', group: '工作台与视图', label: theme === 'dark' ? '切换为云母日间模式' : '切换为黑曜石夜间模式',
          keywords: 'theme dark light 主题 日间 夜间', icon: theme === 'dark' ? <Sun size={14}/> : <Moon size={14}/>,
          onSelect: () => setTheme((cur) => cur === 'dark' ? 'light' : 'dark'),
        },
        {
          id: 'cmd-toggle-sidebar', group: '工作台与视图', label: sidebarCollapsed ? '固定左侧工程侧栏' : '隐藏左侧工程侧栏',
          keywords: 'sidebar 侧栏', shortcut: 'Ctrl+B',
          icon: sidebarCollapsed ? <PanelLeftOpen size={14}/> : <PanelLeftClose size={14}/>,
          disabled: workspace !== 'subtitle',
          onSelect: () => setSidebarCollapsed((v) => !v),
        },
        {
          id: 'cmd-new-project', group: '字幕工具', label: '新建 / 导入字幕工程', keywords: 'new import srt ass',
          icon: <Plus size={14}/>, disabled: running || workspace !== 'subtitle',
          onSelect: () => { setError(''); dialog.current?.showModal() },
        },
        {
          id: 'cmd-inline-replace', group: '字幕工具', label: '内联查找与批量替换', keywords: 'find search replace 查找 替换',
          icon: <Search size={14}/>, disabled: !project || workspace !== 'subtitle' || busy || projectLocked,
          onSelect: () => {
            setCaptionOpen(false)
            if (view === 'gaps') setView('all')
            setInlineReplaceOpen(true)
            requestAnimationFrame(() => searchInputRef.current?.focus())
          },
        },
        {
          id: 'cmd-caption-style', group: '字幕工具', label: captionOpen ? '返回字幕审校列表' : '打开字幕样式与应援色面板',
          keywords: 'style font color 样式 字体 应援色', icon: <Type size={14}/>,
          disabled: !project || workspace !== 'subtitle',
          onSelect: () => { setCaptionOpen((v) => !v); setOverlay(true) },
        },
        {
          id: 'cmd-burn-video', group: '字幕工具', label: '打开硬压成品与软字幕封装', keywords: 'burn export mp4 mkv 硬压 导出',
          icon: <Film size={14}/>, disabled: !project || project.audio_only || !project.media || workspace !== 'subtitle' || busy || projectLocked,
          onSelect: () => selectProjectTool('burn'),
        },
        {
          id: 'cmd-share-video', group: '字幕工具', label: '打开音频分享视频导出', keywords: 'share video audio 分享',
          icon: <Share2 size={14}/>, disabled: !project || !project.audio_only || !project.media || workspace !== 'subtitle' || busy || projectLocked,
          onSelect: () => selectProjectTool('share'),
        },
        {
          id: 'cmd-lyrics-align', group: '字幕工具', label: '打开官方歌词对齐与唱段管理', keywords: 'lyrics lrc live 歌词',
          icon: <Music2 size={14}/>, disabled: !project || project.audio_only || workspace !== 'subtitle' || busy || projectLocked,
          onSelect: () => selectProjectTool('lyricsAlign'),
        },
        {
          id: 'cmd-timing-tools', group: '字幕工具', label: '时间轴整体平移与换绑原片', keywords: 'shift timing rebind 调轴 换源',
          icon: <SlidersHorizontal size={14}/>, disabled: !project || workspace !== 'subtitle' || busy || projectLocked,
          onSelect: () => selectProjectTool('timingTools'),
        },
        {
          id: 'cmd-glossary', group: '工作区工具', label: '通用术语库管理', keywords: 'glossary terms 词库 术语',
          icon: <BookMarked size={14}/>, onSelect: () => setUtilityDrawer('glossary'),
        },
        {
          id: 'cmd-jobs', group: '工作区工具', label: '后台任务队列与日志', keywords: 'jobs queue 任务 日志',
          icon: <Activity size={14}/>, onSelect: () => setUtilityDrawer('jobs'),
        },
        {
          id: 'cmd-llm', group: '工作区工具', label: '在线模型 API 配置', keywords: 'api llm openai gemini 模型',
          icon: <KeyRound size={14}/>, onSelect: () => setUtilityDrawer('llm'),
        },
        {
          id: 'cmd-doctor', group: '工作区工具', label: '运行环境自检', keywords: 'doctor env ffmpeg 自检',
          icon: <ShieldCheck size={14}/>, onSelect: () => setUtilityDrawer('doctor'),
        },
        {
          id: 'cmd-engine', group: '工作区工具', label: '连接本机 GPU 引擎（在线伴侣模式）', keywords: 'engine gpu companion token 引擎 显卡 配对',
          icon: <SlidersHorizontal size={14}/>, onSelect: () => setUtilityDrawer('engine'),
        },
        ...library.projects.map<CommandItem>((item) => {
          const part = radio.episodes[item.id]
          const label = item.title || part?.title || libraryTitle(item.name)
          return {
            id: `proj-${item.id}`,
            group: '切换字幕工程',
            label,
            keywords: item.name,
            icon: item.audio_only ? <AudioLines size={14}/> : <Film size={14}/>,
            onSelect: () => { switchWorkspace('subtitle'); void open(item.id) },
          }
        }),
      ]}
    />}
    {utilityDrawer !== 'none' && <StudioSheet key={utilityDrawer} title={utilityLabels[utilityDrawer]}
      wide={utilityDrawer === 'glossary' || utilityDrawer === 'jobs'}
      compact={utilityDrawer === 'llm' || utilityDrawer === 'doctor' || utilityDrawer === 'engine'}
      onClose={closeUtilityDrawer}>
    <Suspense fallback={panelSkeleton}>
      {utilityDrawer === 'engine' && <EngineConnectPanel
        reason={engineDisconnected}
        onConnected={() => {
          setEngineDisconnected('none')
          setError('')
          setStatus('已连接本机 GPU 引擎，正在刷新工程库…')
          void api<Library>('/api/library').then((nextLib) => {
            setLibrary(nextLib)
            setUtilityDrawer('none')
            if (nextLib.projects[0]) void open(nextLib.projects[0].id)
          }).catch((e) => setError((e as Error).message))
        }}/>}
      {utilityDrawer === 'llm' && <LlmSettingsDrawer
        onClose={closeUtilityDrawer}
        onChanged={(cfg) => setLibrary((curr) => ({ ...curr, cloud_translation: cfg.configured, cloud_model: cfg.configured ? cfg.model : '' }))}/>}
      {utilityDrawer === 'doctor' && <EnvDoctorPanel onClose={closeUtilityDrawer}/>}
      {utilityDrawer === 'glossary' && <GlossaryLibrary
        onClose={closeUtilityDrawer}
        onChanged={(next) => {
          setSharedGlossaries(next)
          if (project) void refreshTermHints(project.id)
        }}/>}
      {utilityDrawer === 'jobs' && <JobsPanel
        onClose={closeUtilityDrawer}
        onRetrySubtitle={(id) => void retryJobById(id)}
        onOpenProject={(kind, projectId) => {
          setUtilityDrawer('none')
          if (kind === 'manga') {
            setMangaTargetProject(projectId)
            switchWorkspace('manga')
          } else {
            switchWorkspace('subtitle')
            void open(projectId)
          }
        }}/>}
    </Suspense>
    </StudioSheet>}
    {workspace === 'manga' ? <Suspense fallback={panelSkeleton}><MangaWorkbench
      onDraftPendingChange={setMangaDraftPending}
      sharedGlossaries={sharedGlossaries}
      openProjectRequest={mangaTargetProject}
      cloudTranslationReady={Boolean(library.cloud_translation)}
      cloudModel={library.cloud_model}
    /></Suspense> : <><div className={sidebarCollapsed ? 'shell sidebar-collapsed' : 'shell'}>
      {!sidebarCollapsed && <aside className="sidebar" aria-label="字幕工程侧栏">
        <div className="library-heading">
          {!sidebarCollapsed && <><h2>字幕工程</h2><span>{library.projects.length}</span></>}
          <button
            type="button"
            className="icon sidebar-toggle-btn"
            aria-label={sidebarCollapsed ? '展开工程侧栏' : '折叠工程侧栏'}
            title={sidebarCollapsed ? '展开工程侧栏' : '折叠工程侧栏'}
            aria-expanded={!sidebarCollapsed}
            onClick={() => setSidebarCollapsed((v) => !v)}
          >
            {sidebarCollapsed ? <PanelLeftOpen size={16}/> : <PanelLeftClose size={16}/>}
          </button>
        </div>
        <button className="new" title="新建或导入字幕工程" aria-label="新建工程" onClick={() => { setError(''); dialog.current?.showModal() }} disabled={running}><Plus size={17}/>{!sidebarCollapsed && ' 新建工程'}</button>
        {!sidebarCollapsed && library.jobs.length > 0 && (!job || library.jobs.length > 1) && <PopoverMenu
          align="left"
          triggerClassName="sidebar-picker-trigger"
          menuClassName="sidebar-picker-menu"
          triggerAriaLabel="未完成任务"
          menuAriaLabel="选择未完成任务"
          disabled={running}
          trigger={<>
            <span className="sidebar-picker-label">
              {job ? `${titleOf(job.media_name)} · ${job.label}` : `未完成任务（${library.jobs.length}）`}
            </span>
            <ChevronDown size={13}/>
          </>}
        >
          {(close) => <>
            <button type="button" role="menuitem" className={!job ? 'active' : undefined}
              onClick={() => { close(); setJob(undefined) }}>
              <span>未完成任务（{library.jobs.length}）</span>{!job && <Check size={13}/>}
            </button>
            {library.jobs.map((item) => (
              <button key={item.id} type="button" role="menuitem" className={job?.id === item.id ? 'active' : undefined}
                onClick={() => { close(); setJob(item) }}>
                <span>{titleOf(item.media_name)} · {item.label}</span>{job?.id === item.id && <Check size={13}/>}
              </button>
            ))}
          </>}
        </PopoverMenu>}
        {!sidebarCollapsed && (seriesOptions.length > 0 || library.projects.some((item) => item.audio_only)) && <PopoverMenu
          align="left"
          triggerClassName="sidebar-picker-trigger"
          menuClassName="sidebar-picker-menu"
          triggerAriaLabel="筛选广播剧系列"
          menuAriaLabel="筛选工程范围"
          trigger={<>
            <span className="sidebar-picker-label">
              {seriesFilter === '' ? '全部工程' : seriesFilter === 'unassigned' ? '未分集音频' : (seriesOptions.find(([id]) => id === seriesFilter)?.[1] ?? '全部工程')}
            </span>
            <ChevronDown size={13}/>
          </>}
        >
          {(close) => <>
            <button type="button" role="menuitem" className={seriesFilter === '' ? 'active' : undefined}
              onClick={() => { close(); setSeriesFilter('') }}>
              <span>全部工程</span>{seriesFilter === '' && <Check size={13}/>}
            </button>
            <button type="button" role="menuitem" className={seriesFilter === 'unassigned' ? 'active' : undefined}
              onClick={() => { close(); setSeriesFilter('unassigned') }}>
              <span>未分集音频</span>{seriesFilter === 'unassigned' && <Check size={13}/>}
            </button>
            {seriesOptions.map(([id, title]) => (
              <button key={id} type="button" role="menuitem" className={seriesFilter === id ? 'active' : undefined}
                onClick={() => { close(); setSeriesFilter(id) }}>
                <span>{title}</span>{seriesFilter === id && <Check size={13}/>}
              </button>
            ))}
          </>}
        </PopoverMenu>}
        <nav aria-label="字幕工程">
          {libraryProjects.map((item) => {
            const part = radio.episodes[item.id]
            const title = item.title || part?.title || libraryTitle(item.name)
            return <button key={item.id} className={`project-button ${project?.id === item.id ? 'chosen' : ''}`}
              onClick={() => void open(item.id)} aria-current={project?.id === item.id ? 'page' : undefined}>
              <span className="folder-icon">{item.audio_only ? <AudioLines size={17}/> : <Film size={17}/>}</span>
              <span className="project-copy"><strong title={title}>{title}</strong>
                <small>{part ? <span>第 {part.number} 集</span> : <span>{time(item.start)} 至 {time(item.end)}</span>}
                  <span>{versionOf(item)}</span></small></span>
            </button>
          })}
          {seriesFilter && !libraryProjects.length && <p className="library-empty">暂无符合条件的工程</p>}
        </nav>
        <div
          className={`sidebar-bottom ${dragOver ? 'drag-over' : ''}`}
          title="拖拽音视频文件到此处可直接导入媒体库"
          onDragOver={(e) => { e.preventDefault(); setDragOver(true) }}
          onDragLeave={() => setDragOver(false)}
          onDrop={(e) => {
            e.preventDefault()
            setDragOver(false)
            const file = e.dataTransfer.files?.[0]
            if (file) void uploadMediaFile(file)
          }}
        >
          <FolderOpen size={16}/>
          <span>{uploadingMedia ? '正在导入...' : '媒体库'}</span>
          <strong>{library.videos.length} 个文件</strong>
        </div>
      </aside>}
      <main className="studio-main">
        {(job || error) && <div className="studio-notices">
        {job && <div className={`job ${job.state}`} role="status">
          <span><strong>{job.label}</strong>{job.error && <small>{job.error}</small>}</span>
          {job.state === 'running' ? <progress value={job.completed} max={job.total} aria-label="已完成阶段"/> : <>
            {(job.state === 'error' || job.state === 'interrupted') && <button className="mini" disabled={busy || running} onClick={() => void retry()}>继续处理</button>}
            {job.available && project?.id !== job.project && <button className="mini" onClick={() => void open(job.project)}>打开初稿</button>}
            <button className="icon" aria-label="关闭任务提示" onClick={() => setJob(undefined)}><X size={17}/></button>
          </>}
        </div>}
        {error && <div className="error" role="alert"><CircleAlert size={17}/><span>{error}</span><button className="icon" aria-label="关闭错误提示" onClick={() => setError('')}><X size={16}/></button></div>}
        </div>}
        {!project ? (isHostedOrigin() && engineDisconnected !== 'none' && !loading ? <section className="emptyWorkspace engine-onboarding">
          <div className="engine-onboarding-icon"><Cpu size={32}/></div>
          <h1>{engineDisconnected === 'unauthorized' ? '需要配对本机 GPU 引擎' : '连接你的本机 GPU 引擎'}</h1>
          <p className="engine-onboarding-desc">
            {engineDisconnected === 'unauthorized'
              ? '已检测到你电脑上的烤肉工坊伴侣引擎。填入终端打印的 24 位配对码即可加载工程库并调用本机显卡。'
              : '在线版界面本身不托管显卡。在自己电脑运行 .\\start-companion.ps1 后，即可用本机 GPU 跑转写、翻译、硬压与漫画嵌字，大视频不上传云端。'}
          </p>
          <div className="engine-onboarding-actions">
            <button type="button" className="primary" onClick={() => setUtilityDrawer('engine')}>
              <Plug size={15}/> {engineDisconnected === 'unauthorized' ? '输入配对码连接' : '打开连接引导'}
            </button>
            <button type="button" className="secondary" onClick={() => void bootstrapWorkspace(false)}>
              <RefreshCw size={14}/> 重新检测
            </button>
          </div>
        </section> : <section className="emptyWorkspace"><FileVideo size={37}/><h1>{loading ? '正在打开工作台' : '开始制作字幕'}</h1>
          {!loading && <button className="primary" onClick={() => dialog.current?.showModal()}><Plus size={16}/> 新建工程</button>}</section>) :
          <>
            {projectTool && <StudioSheet key={projectTool} title={projectToolLabels[projectTool]}
              wide={shareOpen || burnOpen || searchReplaceOpen || lyricsAlignOpen}
              compact={!(shareOpen || burnOpen || searchReplaceOpen || lyricsAlignOpen)}
              collapsed={projectToolCollapsed} onToggle={() => setProjectToolCollapsed((current) => !current)}
              onClose={closeProjectTool}>
            {episodeOpen && <EpisodeEditor key={project.id} series={radio.series} episode={episode}
              close={closeProjectTool} save={saveEpisode}/>}
            {glossaryOpen && episode && <SeriesGlossary key={episode.series_id} series={episode.series_id}
              title={radio.series[episode.series_id]} onSaved={() => void refreshTermHints(project.id)}/>}
            <Suspense fallback={panelSkeleton}>
            {speakerClusterOpen && project.audio_only && <SpeakerClusterPanel
              key={project.id}
              projectId={project.id}
              existingSpeakers={speakers}
              format={time}
              onListen={(first, last) => void previewWindow(first, last)}
              onJump={(cueId) => {
                const target = project.cues.find((c) => c.id === cueId)
                if (target) {
                  setSelected(target.id)
                  setEditing(true)
                  seek(target.start)
                }
              }}
              onApplyMapping={(assignments, mapping, options) => {
                const changedIds: string[] = []
                const nextCues = project.cues.map((cue) => {
                  const info = assignments[cue.id]
                  if (!info) return cue
                  if (options.skipLowConfidence && info.low_confidence) return cue
                  const mapped = mapping[info.cluster]
                  if (!mapped) return cue
                  if (!options.overwriteExisting && (cue.speaker || '').trim()) return cue
                  if ((cue.speaker || '').trim() === mapped) return cue
                  changedIds.push(cue.id)
                  return { ...cue, speaker: mapped }
                })
                if (changedIds.length) {
                  pushUndoSnapshot(project.cues, dirty)
                  setProject((curr) => curr && curr.id === project.id ? { ...curr, cues: nextCues } : curr)
                  setDirty((prev) => Array.from(new Set([...prev, ...changedIds])))
                }
                return changedIds.length
              }}
              onClose={closeProjectTool}
            />}
            {shareOpen && <ShareVideo key={project.id} projectId={project.id} start={project.start} end={project.end}
              clock={clock} revision={project.revision} layout={caption} format={time}
              onChangeLayout={changeCaption}
              openCaptionSettings={() => {
                setProjectToolCollapsed(true)
                setCaptionOpen(true)
                setOverlay(true)
                window.requestAnimationFrame(() => document.getElementById('caption-settings')?.querySelector<HTMLElement>('button')?.focus())
              }}
              listen={(first, last) => void previewWindow(first, last)}
              saveSubtitles={async () => {
                setBusy(true)
                try { return await save() }
                finally { setBusy(false) }
              }}
              saveLayout={saveCaption}/>}
            {burnOpen && !project.audio_only && <BurnVideo key={`burn-${project.id}`}
              projectId={project.id} start={project.start} end={project.end}
              clock={clock} layout={caption} format={time}
              onChangeLayout={changeCaption}
              openCaptionSettings={() => {
                setProjectToolCollapsed(true)
                setCaptionOpen(true)
                setOverlay(true)
                window.requestAnimationFrame(() => document.getElementById('caption-settings')?.querySelector<HTMLElement>('button')?.focus())
              }}
              previewRange={(first, last) => void previewWindow(first, last)}
              saveSubtitles={async () => {
                setBusy(true)
                try { return await save() }
                finally { setBusy(false) }
              }}
              saveLayout={saveCaption}/>}
            </Suspense>
            {timingToolsOpen && <TimingToolsPanel
              cueCount={project.cues.length}
              hasSelectedCue={Boolean(selected)}
              currentMediaId={project.media}
              videos={library.videos}
              busy={busy || projectLocked}
              formatTitle={titleOf}
              onClose={closeProjectTool}
              onShiftTiming={async (offsetMs, scope) => {
                setBusy(true)
                setError('')
                try {
                  const revision = await saveRevision()
                  if (!revision) return false
                  let targetIds: string[] | null = null
                  if (scope === 'from-current' && selected) {
                    const idx = project.cues.findIndex((c) => c.id === selected)
                    if (idx >= 0) targetIds = project.cues.slice(idx).map((c) => c.id)
                  }
                  const res = await api<{ shifted: number; project: Project }>(`/api/projects/${project.id}/shift-timing`, 'POST', {
                    revision, offset_ms: offsetMs, ids: targetIds,
                  })
                  setProject(res.project)
                  setStatus(`已将 ${res.shifted} 条字幕整体平移 ${offsetMs > 0 ? '+' : ''}${(offsetMs / 1000).toFixed(2)} 秒`)
                  return true
                } catch (e) {
                  setError((e as Error).message)
                  return false
                } finally {
                  setBusy(false)
                }
              }}
              onRebindMedia={async (mediaId) => {
                setBusy(true)
                setError('')
                try {
                  const res = await api<{ project: Project }>(`/api/projects/${project.id}/media`, 'PUT', { media: mediaId })
                  setProject(res.project)
                  const nextLib = await api<Library>('/api/library')
                  setLibrary(nextLib)
                  setStatus(`已重新绑定原片：${res.project.name}（播放器、波形与硬压均已切换）`)
                } catch (e) { setError((e as Error).message) }
                finally { setBusy(false) }
              }}
            />}
            {projectGlossaryOpen && <ProjectGlossaryPanel
              scene={project.scene}
              activeIds={project.glossary_ids ?? []}
              sharedGlossaries={sharedGlossaries}
              busy={busy || projectLocked}
              onManageGlossaries={() => setUtilityDrawer('glossary')}
              onClose={closeProjectTool}
              onUpdateGlossaries={async (nextIds) => {
                setBusy(true)
                setError('')
                try {
                  const res = await api<{ glossary_ids: string[]; term_hints: TermHints }>(
                    `/api/projects/${project.id}/glossaries`, 'PUT', { glossary_ids: nextIds },
                  )
                  setProject((curr) => curr?.id === project.id
                    ? { ...curr, glossary_ids: res.glossary_ids, term_hints: res.term_hints }
                    : curr)
                  setStatus(`已更新工程叠加词库（当前 ${res.glossary_ids.length} 个通用词库 + 内置场景词库）`)
                } catch (err) { setError((err as Error).message) }
                finally { setBusy(false) }
              }}
            />}
            <Suspense fallback={panelSkeleton}>
            {lyricsAlignOpen && !project.audio_only && <LyricsAlignPanel
              key={`lyrics-${project.id}`}
              projectId={project.id}
              revision={project.revision}
              cues={project.cues}
              selectedCueId={selected}
              speakers={speakers}
              busy={busy || projectLocked}
              canRetranslate={Boolean(library.local_translation || library.cloud_translation)}
              format={time}
              onListen={(first, last) => void previewWindow(first, last)}
              onJump={(cueId) => {
                const target = project.cues.find((c) => c.id === cueId)
                if (target) openCueForReview(target)
              }}
              onBatchSpeaker={async (speakerName, ids) => {
                if (!ids.length) return
                setBusy(true)
                setError('')
                try {
                  const revision = await saveRevision()
                  if (!revision) return
                  const idSet = new Set(ids)
                  const updatedCues = project.cues
                    .filter((cue) => idSet.has(cue.id))
                    .map((cue) => ({ ...cue, speaker: speakerName }))
                  const next = await api<Pick<Project, 'revision' | 'dialogue' | 'term_hints' | 'semantic'>>(
                    `/api/projects/${project.id}`, 'PUT', { revision, cues: updatedCues },
                  )
                  setProject((curr) => curr?.id === project.id
                    ? { ...curr, ...next, cues: curr.cues.map((c) => idSet.has(c.id) ? { ...c, speaker: speakerName } : c) }
                    : curr)
                  setDirty([])
                  setStatus(speakerName ? `已将区间 ${updatedCues.length} 条字幕的演唱者设为「${speakerName}」` : `已清除区间 ${updatedCues.length} 条字幕的演唱者标记`)
                } catch (e) { setError((e as Error).message) }
                finally { setBusy(false) }
              }}
              onApplyMatches={async ({ lyrics, minSimilarity, selectedIds, markLyric, applyZh, applySpeaker, retranslateAfter }) => {
                setBusy(true)
                setError('')
                try {
                  const revision = await saveRevision()
                  if (!revision) return
                  const res = await api<{ applied_ids: string[]; filled_zh_ids?: string[]; filled_speaker_ids?: string[]; project: Project }>(`/api/projects/${project.id}/lyrics/align`, 'POST', {
                    revision, lyrics, min_similarity: minSimilarity, apply: true, selected_ids: selectedIds,
                    mark_lyric: markLyric, apply_zh: applyZh, apply_speaker: applySpeaker,
                  })
                  setProject(res.project)
                  const filledZh = new Set(res.filled_zh_ids ?? [])
                  const filledSpkCount = (res.filled_speaker_ids ?? []).length
                  const needRetranslate = res.applied_ids.filter((id) => !filledZh.has(id))
                  const canRet = Boolean(library.local_translation || library.cloud_translation)
                  const spkSuffix = filledSpkCount > 0 ? `，标注 ${filledSpkCount} 条分唱成员` : ''
                  if (retranslateAfter && needRetranslate.length && canRet) {
                    const provider = library.cloud_translation && !library.local_translation ? 'cloud' : 'local'
                    const count = await retranslateCueIds(needRetranslate, res.project.revision, provider)
                    setStatus(`已纠偏 ${res.applied_ids.length} 条唱词（${filledZh.size} 条直填译文，${count} 条已重译${spkSuffix}）`)
                  } else if (filledZh.size > 0) {
                    setStatus(`已按官方双语歌词纠偏 ${res.applied_ids.length} 条唱词，直填 ${filledZh.size} 条中文译文${spkSuffix}`)
                  } else {
                    setStatus(`已按官方歌词纠偏 ${res.applied_ids.length} 条唱词${spkSuffix}`)
                  }
                } catch (e) { setError((e as Error).message) }
                finally { setBusy(false) }
              }}
              onBatchSegmentType={async (segmentType, ids) => {
                setBusy(true)
                setError('')
                try {
                  const revision = await saveRevision()
                  if (!revision) return
                  const targetIds = ids && ids.length ? ids : project.cues.map((c) => c.id)
                  const res = await api<{ updated: number; project: Project }>(`/api/projects/${project.id}/segment-types`, 'POST', {
                    revision, ids: targetIds, segment_type: segmentType,
                  })
                  setProject(res.project)
                  const scopeLabel = ids && ids.length < project.cues.length ? `区间 ${res.updated}` : `全部 ${res.updated}`
                  setStatus(segmentType === 'lyric' ? `已将${scopeLabel}条字幕标为「♪ 歌词」` : `已将${scopeLabel}条字幕标为「MC / 对白」`)
                } catch (e) { setError((e as Error).message) }
                finally { setBusy(false) }
              }}
              onCleanPunctuation={async () => {
                setBusy(true)
                setError('')
                try {
                  const revision = await saveRevision()
                  if (!revision) return
                  const res = await api<{ cleaned: number; project: Project }>(`/api/projects/${project.id}/clean-lyric-punctuation`, 'POST', { revision })
                  setProject(res.project)
                  setStatus(res.cleaned > 0 ? `已清洗 ${res.cleaned} 条歌词的句末标点` : '当前歌词句末已无多余句号')
                } catch (e) { setError((e as Error).message) }
                finally { setBusy(false) }
              }}
              onInsertSongCards={async (cards: SongTitleCard[]) => {
                setBusy(true)
                setError('')
                try {
                  const baseLayers = caption.layers.filter((layer) => !layer.id.startsWith('song-card-'))
                  const slots = Math.max(0, 8 - baseLayers.length)
                  if (slots === 0) {
                    setError('当前字幕样式已达 8 层上限，请先在「字幕样式」中移除多余文字层后再生成歌名角标。')
                    return
                  }
                  const chosen = cards.slice(0, slots)
                  const newLayers = chosen.map((card, idx) => ({
                    id: `song-card-${idx + 1}`,
                    kind: 'card' as const,
                    name: `歌名：${card.title.replace(/[\r\n]/g, ' ').slice(0, 26)}`,
                    font: 'Microsoft YaHei',
                    size: 28,
                    fill: '#fff8fc',
                    stroke: '#7a2e58',
                    outline: 2,
                    shadow: 1,
                    align: 'right' as const,
                    x: 0.96,
                    y: 0.08,
                    bold: true,
                    enabled: true,
                    text: `♪ ${card.title}`,
                    startMs: card.start_ms,
                    endMs: card.end_ms,
                  }))
                  const nextLayout: CaptionLayout = { ...caption, layers: [...baseLayers, ...newLayers] }
                  const saved = await api<CaptionLayout>(`/api/projects/${project.id}/caption-layout`, 'PUT', nextLayout)
                  setCaptionDraft({ project: project.id, layout: saved })
                  setProject((curr) => curr?.id === project.id ? { ...curr, caption_layout: saved } : curr)
                  setOverlay(true)
                  const skipped = cards.length - chosen.length
                  setStatus(skipped > 0
                    ? `已生成 ${chosen.length} 个 ♪ 歌名角标图层（受 8 层上限限制跳过 ${skipped} 首，可在「字幕样式」微调）`
                    : `已生成 ${chosen.length} 个 ♪ 歌名角标图层（预览、ASS 导出与硬压直接生效）`)
                } catch (e) { setError((e as Error).message) }
                finally { setBusy(false) }
              }}
              onClose={closeProjectTool}
            />}
            {termDiscoveryOpen && <TermDiscoveryPanel
              mode="subtitle"
              key={`discover-${project.id}`}
              fetchUrl={`/api/projects/${project.id}/discover-terms`}
              busy={busy || projectLocked}
              hasSeries={Boolean(episode)}
              canRetranslate={Boolean(library.local_translation || library.cloud_translation)}
              format={time}
              onListen={(first, last) => void previewWindow(first, last)}
              onJump={(ex) => {
                const target = project.cues.find((c) => c.id === ex.id)
                if (target) openCueForReview(target)
              }}
              onApply={async ({ terms, target, applyJaFixes, retranslateAfter }) => {
                setBusy(true)
                setError('')
                try {
                  const revision = await saveRevision()
                  if (!revision) return
                  const res = await api<{
                    saved: number
                    replaced: number
                    replaced_ids: string[]
                    project: Project
                  }>(`/api/projects/${project.id}/apply-discovered-terms`, 'POST', {
                    revision,
                    target,
                    apply_ja_fixes: applyJaFixes,
                    terms,
                  })
                  setProject(res.project)
                  if (target === 'shared') {
                    const gl = await api<{ items: SharedGlossary[] }>('/api/glossaries').catch(() => null)
                    if (gl) setSharedGlossaries(gl.items)
                  }
                  const canRet = Boolean(library.local_translation || library.cloud_translation)
                  if (retranslateAfter && res.replaced_ids.length && canRet) {
                    const provider = library.cloud_translation && !library.local_translation ? 'cloud' : 'local'
                    const count = await retranslateCueIds(res.replaced_ids, res.project.revision, provider)
                    setStatus(`已保存 ${res.saved} 条术语，修正 ${res.replaced} 条日文并重译 ${count} 条字幕`)
                  } else if (res.replaced > 0) {
                    setStatus(`已保存 ${res.saved} 条术语，并同步修正 ${res.replaced} 条日文`)
                  } else {
                    setStatus(`已保存 ${res.saved} 条术语并刷新术语提示`)
                  }
                } catch (e) { setError((e as Error).message) }
                finally { setBusy(false) }
              }}
              onClose={closeProjectTool}
            />}
            {searchReplaceOpen && <SubtitleSearchReplace
              key={`search-${project.id}`}
              cues={project.cues}
              busy={busy || projectLocked}
              localTranslationReady={Boolean(library.local_translation)}
              cloudTranslationReady={Boolean(library.cloud_translation)}
              cloudModel={library.cloud_model}
              format={time}
              onJump={(cueId) => {
                const target = project.cues.find((c) => c.id === cueId)
                if (target) openCueForReview(target)
              }}
              onApply={(updates, options) => applyBatchReplace(updates, options)}
              onRetranslate={(ids, provider) => runPartialRetranslate(ids, provider)}
              onClose={closeProjectTool}
            />}
            </Suspense>
            </StudioSheet>}
            <div
              ref={workgridRef}
              className={`workgrid ${splitDragging ? 'resizing' : ''}`}
              style={{ ['--split-left' as string]: `${splitPct}%` }}
              aria-busy={loading}
            >
              <section className="monitor" aria-label="原片预览">
                <div className="panel-head"><h2>{project.audio_only ? <AudioLines size={17}/> : <Clapperboard size={17}/>} {project.audio_only ? '音频预览' : '原片预览'}</h2>
                  <div className="preview-actions">
                    <button className={overlay ? 'tag active' : 'tag'} aria-pressed={overlay} onClick={() => setOverlay(!overlay)}>显示字幕</button>
                    <button className="icon reset-caption" aria-label="复位字幕位置" title="复位字幕位置" disabled={!overlay || busy}
                      onClick={() => changeCaption(resetPositions(caption, project.audio_only))}><RotateCcw size={14}/></button>
                  </div>
                </div>
                <div className="stage" ref={stage}>
                  {project.media ? <video key={`media-${project.id}`} ref={video}
                    src={mediaUrl(`/api/media/${project.media}${project.audio_only && project.audio_track ? `?track=${project.audio_track}` : ''}`)}
                    poster={project.audio_only ? undefined : mediaUrl(`/api/poster/${project.id}`)} preload="metadata" muted={muted} playsInline
                    onLoadedMetadata={(e) => {
                      const element = e.currentTarget
                      element.currentTime = pendingSeek.current
                      element.volume = volume / 100
                      element.playbackRate = playbackRate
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
                    onError={() => setError('素材无法播放。请检查本地文件后重新加载。')}/> : <div className="no-video"><FileVideo size={31}/> 原片未在本地媒体库找到</div>}
                  {overlay && project.media && <CaptionOverlay key={`captions-${project.id}`} layout={caption} dialogue={dialogue}
                    offset={clock - project.start} aspect={captionAspect}
                    onEditActive={() => {
                      const targetId = playingCueId || selected
                      if (!targetId) return
                      video.current?.pause()
                      setCaptionOpen(false)
                      if (view === 'gaps') setView('all')
                      setSelected(targetId)
                      setEditing(true)
                    }}
                    onMove={(id, position) => changeCaption({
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
                    <button type="button" className="mini speed-btn" disabled={!project.media} aria-label="切换播放倍速" title="切换播放倍速"
                      onClick={() => setPlaybackRate((cur) => PLAYBACK_RATES[(PLAYBACK_RATES.indexOf(cur as typeof PLAYBACK_RATES[number]) + 1) % PLAYBACK_RATES.length])}>
                      {playbackRate}×
                    </button>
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
              </section>
              <div
                className={`workgrid-splitter ${splitDragging ? 'dragging' : ''}`}
                role="separator"
                aria-orientation="vertical"
                aria-label="拖动调整原片预览与右侧检视器宽度（双击复位）"
                aria-valuenow={Math.round(splitPct)}
                aria-valuemin={40}
                aria-valuemax={72}
                tabIndex={0}
                title="拖动调整左右分栏比例（双击复位）"
                onDoubleClick={() => setSplitPct(58)}
                onKeyDown={(e) => {
                  if (e.key === 'ArrowLeft') { e.preventDefault(); setSplitPct((p) => Math.max(40, p - 2)) }
                  else if (e.key === 'ArrowRight') { e.preventDefault(); setSplitPct((p) => Math.min(72, p + 2)) }
                }}
                onPointerDown={(e) => {
                  setSplitDragging(true)
                  e.currentTarget.setPointerCapture(e.pointerId)
                }}
                onPointerMove={(e) => {
                  if (!splitDragging || !workgridRef.current) return
                  const rect = workgridRef.current.getBoundingClientRect()
                  if (rect.width <= 0) return
                  const next = Math.min(72, Math.max(40, ((e.clientX - rect.left) / rect.width) * 100))
                  setSplitPct(next)
                }}
                onPointerUp={() => setSplitDragging(false)}
                onPointerCancel={() => setSplitDragging(false)}
              />
              <section className="inspector" aria-label={captionOpen ? '字幕样式与应援色' : '字幕审校'}>
                <div className="panel-head inspector-head">
                  <SegmentedControl className="inspector-mode-tabs" role="tablist" label="检视器模式" active={captionOpen ? 'style' : 'review'}>
                    <button
                      type="button"
                      role="tab"
                      data-option="review"
                      tabIndex={captionOpen ? -1 : 0}
                      aria-selected={!captionOpen}
                      className={!captionOpen ? 'inspector-mode-tab on' : 'inspector-mode-tab'}
                      onClick={() => setCaptionOpen(false)}
                    >
                      <AudioLines size={15}/> 字幕审校
                    </button>
                    <button
                      type="button"
                      role="tab"
                      data-option="style"
                      tabIndex={captionOpen ? 0 : -1}
                      aria-selected={captionOpen}
                      className={captionOpen ? 'inspector-mode-tab on' : 'inspector-mode-tab'}
                      onClick={() => { setCaptionOpen(true); setOverlay(true) }}
                    >
                      <Type size={15}/> 字幕样式{Object.keys(caption.speaker_colors ?? {}).length > 0 ? ` · ${Object.keys(caption.speaker_colors ?? {}).length}色` : ''}
                    </button>
                  </SegmentedControl>
                  {!captionOpen && <div className="inspector-head-right">
                    <button type="button" className={`mini follow-toggle ${followPlayhead ? 'active' : ''}`}
                      aria-pressed={followPlayhead}
                      title="播放视频时自动滚动跟随当前字幕"
                      onClick={() => setFollowPlayhead((v) => !v)}>跟随</button>
                    <button type="button" className="icon" disabled={!undoStack.length || busy || projectLocked}
                      aria-label="撤销" title="撤销（Ctrl+Z）" onClick={() => undoEdit()}><Undo2 size={14}/></button>
                    <button type="button" className="icon" disabled={!redoStack.length || busy || projectLocked}
                      aria-label="重做" title="重做（Ctrl+Y）" onClick={() => redoEdit()}><Redo2 size={14}/></button>
                    <button type="button" className={`icon ${shortcutsOpen ? 'active' : ''}`} aria-expanded={shortcutsOpen}
                      aria-label="快捷键" title="快捷键参考" onClick={() => setShortcutsOpen((v) => !v)}><Keyboard size={14}/></button>
                    {count > 0 && <span className="check-count" title="待复核字幕数"><Flag size={12}/> {count}</span>}
                  </div>}
                </div>
                {captionOpen ? <div className="inspector-style-body">
                  <CaptionSettings id="caption-settings" key={project.id} layout={caption}
                    duration={project.end - project.start} pending={busy || projectLocked} audioOnly={project.audio_only}
                    speakers={speakers}
                    presets={captionPresets}
                    onSavePreset={async (name, currentLayout) => {
                      setBusy(true)
                      setError('')
                      try {
                        const created = await api<CaptionPreset>('/api/caption-presets', 'POST', { name, layout: currentLayout })
                        setCaptionPresets((prev) => [created, ...prev.filter((p) => p.id !== created.id)])
                        setStatus(`已保存企划样式预设「${created.name}」（含 ${created.speaker_count} 个成员应援色）`)
                      } catch (e) { setError((e as Error).message) }
                      finally { setBusy(false) }
                    }}
                    onDeletePreset={async (presetId) => {
                      setBusy(true)
                      setError('')
                      try {
                        await request(`/api/caption-presets/${presetId}`, 'DELETE')
                        setCaptionPresets((prev) => prev.filter((p) => p.id !== presetId))
                        setStatus('已删除样式预设')
                      } catch (e) { setError((e as Error).message) }
                      finally { setBusy(false) }
                    }}
                    onChange={changeCaption}
                    onSave={() => void saveCaption()} onPreview={(offset) => {
                      video.current?.pause()
                      seek(project.start + Math.min(project.end - project.start, Math.max(0, offset)))
                      setOverlay(true)
                    }}/>
                </div> : <>
                {shortcutsOpen && <div className="shortcut-bar" role="note">
                  <span><kbd>Ctrl+S</kbd> 保存</span>
                  <span><kbd>Ctrl+Z</kbd>/<kbd>Y</kbd> 撤销/重做</span>
                  <span><kbd>Ctrl+Enter</kbd> 确认并跳下条待复核</span>
                  <span><kbd>J</kbd>/<kbd>K</kbd> 或 <kbd>Alt+N</kbd>/<kbd>P</kbd> 切句</span>
                  <span><kbd>R</kbd> / <kbd>Alt+R</kbd> 回听原句</span>
                  <span><kbd>Space</kbd> 播放/暂停</span>
                </div>}
                <div className="inspector-body">
                  <SegmentedControl className="tabs" role="group" label="字幕过滤" active={view}>
                    {([
                      ['all', '全部字幕'],
                      ['flagged', '待复核'],
                      ['pacing', '长句/高语速'],
                      ...(!project.audio_only && (project.scene === 'live' || lyricCount > 0)
                        ? ([['lyric', '仅歌词'], ['dialogue', '仅 MC']] as const)
                        : []),
                      ['gaps', project.audio_only ? '对白疑点' : '漏句候选'],
                    ] as const).map(([key, label]) =>
                      <button key={key} data-option={key} className={view === key ? 'on' : ''} aria-pressed={view === key} onClick={() => { setView(key); setEditing(false); setSplitInfo(undefined); list.current?.scrollTo(0, 0) }}>
                        {label}
                        {key === 'pacing' && pacingCount > 0 && <span>{pacingCount}</span>}
                        {key === 'lyric' && lyricCount > 0 && <span>{lyricCount}</span>}
                        {key === 'gaps' && findings.length > 0 && <span>{findings.length}</span>}
                      </button>)}
                  </SegmentedControl>
                  {project.audio_only && view === 'gaps' && <div className="dialogue-tools">
                    <button type="button" className="mini" disabled={busy || projectLocked || running || analysisRunning || !project.media}
                      onClick={() => void analyzeDialogue()}>{analysisRunning ? '正在分析对白' : project.dialogue_scan?.state === 'done' ? '重新分析对白' : '分析对白'}</button>
                    {project.dialogue_scan?.state === 'error' && <span role="alert">{project.dialogue_scan.error}</span>}
                  </div>}
                  {view !== 'gaps' && <div className="inspector-search-box">
                    <label className="search">
                      <Search size={14}/>
                      <input ref={searchInputRef} aria-label="搜索字幕" placeholder={project.audio_only ? '搜索角色、字幕或时间' : '搜索日文、中文或时间'} value={query} onChange={(e) => setQuery(e.target.value)}/>
                      {query && <button type="button" className="icon" aria-label="清除搜索" onClick={() => setQuery('')}><X size={14}/></button>}
                      <button type="button" className={`mini inline-replace-toggle ${inlineReplaceOpen ? 'active' : ''}`}
                        aria-expanded={inlineReplaceOpen} title="展开内联批量替换"
                        onClick={() => setInlineReplaceOpen((v) => !v)}>替换</button>
                    </label>
                    {inlineReplaceOpen && <div className="inline-replace-bar" role="region" aria-label="内联批量替换">
                      <StudioSelect
                        ariaLabel="替换字段"
                        value={inlineReplaceField}
                        options={[
                          { value: 'zh', label: '简中' },
                          { value: 'ja', label: '日文' },
                        ]}
                        onChange={(val) => setInlineReplaceField(val as 'zh' | 'ja')}
                      />
                      <input type="text" aria-label="替换为" placeholder="替换为…" value={inlineReplaceText}
                        onChange={(e) => setInlineReplaceText(e.target.value)}
                        onKeyDown={(e) => { if (e.key === 'Enter') void applyInlineReplace() }}/>
                      <button type="button" className="mini primary-mini" disabled={!query.trim() || busy || projectLocked}
                        onClick={() => void applyInlineReplace()}>
                        全部替换{query.trim() ? ` (${project.cues.filter((c) => (inlineReplaceField === 'zh' ? c.zh : c.ja).includes(query)).length})` : ''}
                      </button>
                      <button type="button" className="mini" title="打开差异预览与批量重译弹窗"
                        disabled={busy || projectLocked}
                        onClick={() => selectProjectTool('searchReplace')}>高级</button>
                    </div>}
                  </div>}
                  <div className="cue-list" ref={list}>
                    {view === 'gaps' ? (findings.length ? findings.map((gap) => <article id={`finding-${gap.id}`} className={`gap-row ${selected === gap.id ? 'current' : ''}`} key={gap.id}>
                      <button className="time-jump" aria-label={`回听 ${time(gap.start, true)}`} onClick={() => previewCandidate(gap)}>{time(gap.start, true)}<Play size={12}/></button>
                      {gap.kind === 'overlap' ? <p>疑似叠话</p>
                        : <p><span lang="ja">{gap.ja}</span>{gap.reference && <> ／ <span lang="ja">{gap.reference}</span></>}
                          {gap.kind && gap.kind !== 'gap' && <small className="gap-kind">{findingLabel(gap.kind)}</small>}</p>}
                      <div className="gap-actions">{gap.cue_id ? <button className="mini" onClick={() => openCandidateCue(gap)}>查看原句</button>
                        : gap.kind !== 'overlap' && <button className="mini" disabled={busy || projectLocked} onClick={() => void accept(gap)}>加入字幕</button>}
                        {!project.dialogue?.some((item) => item.id === gap.id) &&
                          <button className="mini" disabled={busy || projectLocked} onClick={() => openReview(gap, true)}>Gemini 校对</button>}
                      </div>
                    </article>) : <div className="list-empty">{project.audio_only ? '暂无对白疑点' : '暂无漏句候选'}</div>) :
                    visible.length ? <VirtualCueList
                      cues={visible}
                      selectedId={selected}
                      playingId={playingCueId}
                      followPlayhead={followPlayhead}
                      editingId={editing ? selected : undefined}
                      containerRef={list}
                      isFlagged={(cue) => flagged(cue, project.semantic)}
                      getMetric={(cueId) => readabilityMap.get(cueId)}
                      getOshiColor={(cue) => cue.speaker ? caption.speaker_colors?.[cue.speaker.trim()]?.stroke : undefined}
                      formatTime={time}
                      onSelect={handleSelectCue}
                      renderInlineEditor={(cue) => (splitInfo && cue.id === current?.id ? <SplitEditor key={cue.id}
                        cue={cue} info={splitInfo} clock={clock} busy={busy || projectLocked} format={time}
                        onPreview={(at) => void previewWindow(Math.max(cue.start, at - 900), Math.min(cue.end, at + 1000))}
                        onApply={(payload) => void commitSplit(cue, payload)}
                        onClose={() => setSplitInfo(undefined)}/> : <CueEditor
                        cue={cue}
                        nextCue={nextCueInOrder}
                        allCues={project.cues}
                        audioOnly={project.audio_only}
                        hasMedia={Boolean(project.media)}
                        clock={clock}
                        busy={busy || projectLocked}
                        localTranslation={Boolean(library.local_translation)}
                        cloudTranslation={Boolean(library.cloud_translation)}
                        cloudModel={library.cloud_model}
                        speakers={speakers}
                        readability={readabilityMap.get(cue.id)}
                        termHint={cue.id === current?.id ? visibleTermHint : null}
                        semanticHints={cue.id === current?.id ? semanticHints : []}
                        suggestion={cue.id === current?.id ? suggestion : null}
                        formatTime={time}
                        parseTimeInput={parseTimeInput}
                        onChange={change}
                        onAdjustTime={(target, field, nextMs) => adjustCueTime(target as Cue, field, nextMs)}
                        onPreviewWindow={(startMs, endMs) => void previewWindow(startMs, endMs)}
                        onBeginSplit={(target) => void beginSplit(target as Cue)}
                        onRetranslate={(ids, provider) => void runPartialRetranslate(ids, provider)}
                        onMergeNext={(target, next) => void mergeCueWithNext(target as Cue, next as Cue)}
                        onDelete={(target) => void deleteCue(target as Cue)}
                        onOpenNeighbor={(target) => openCueForReview(target as Cue)}
                        onResolveAndNext={() => resolveAndJumpNextFlagged()}
                        onOpenGeminiReview={(target) => openReview(target as Cue)}
                        onClose={() => setEditing(false)}
                      />)}
                    /> : <div className="list-empty">未找到符合条件的字幕</div>}
                  </div>
                  {Boolean(project.deleted_cues?.length) && view !== 'gaps' && <details className="deleted-cues">
                    <summary><RotateCcw size={12}/> 已删除字幕（{project.deleted_cues?.length}）</summary>
                    <ul>{project.deleted_cues?.map((item) => <li key={item.id}>
                      <span>{time(item.start, true)}</span>
                      <span lang="ja" title={item.ja}>{item.ja}</span>
                      <button type="button" className="mini" disabled={busy || projectLocked}
                        onClick={() => void restoreCue(item.id)}>恢复</button>
                    </li>)}</ul>
                  </details>}
                </div>
                </>}
              </section>
              <Timeline
                projectId={project.id}
                media={project.media}
                mediaRef={video}
                audioOnly={project.audio_only}
                start={project.start}
                end={project.end}
                cues={project.cues}
                clock={clock}
                selected={selected}
                findings={findings}
                showWaveform={showWaveform}
                drawMode={drawCueMode}
                busy={busy || projectLocked}
                formatTime={time}
                findingLabel={findingLabel}
                isFlagged={(cue) => flagged(cue as Cue, project.semantic)}
                seek={seek}
                focus={focusCue}
                review={reviewAt}
                onToggleWaveform={() => setShowWaveform((v) => !v)}
                onToggleDrawMode={() => setDrawCueMode((v) => !v)}
                onRetimeStart={() => pushUndoSnapshot(project.cues, dirty)}
                onRetime={(cueId, field, nextMs) => dragCueEdge(cueId, field, nextMs)}
                onMoveCue={(cueId, nextStartMs, nextEndMs) => {
                  setProject((curr) => curr && curr.id === project.id ? {
                    ...curr,
                    cues: curr.cues.map((c) => c.id === cueId ? { ...c, start: nextStartMs, end: nextEndMs } : c),
                  } : curr)
                  setDirty((ids) => ids.includes(cueId) ? ids : [...ids, cueId])
                }}
                onInsertRange={(first, last) => void insertCueRange(first, last)}
              />
            </div>
            <footer className="workspace-foot"><span>{status ? <Check size={14}/> : <span className="footdot"/>}{status || (dirty.length ? `${dirty.length} 条未保存修改` : '本地文件')}</span><span className="studio-foot-meta">
              {episode && <span>{radio.series[episode.series_id]} · 第 {episode.number} 集</span>}
              <span>{project.cues.length} 条字幕</span><span>{project.model}</span>
            </span></footer>
          </>}
      </main>
    </div>
    <NewProjectDialog
      dialogRef={dialog}
      videos={library.videos}
      unreadableAudio={library.unreadable_audio}
      seriesOptions={seriesOptions}
      sharedGlossaries={sharedGlossaries}
      captionPresets={captionPresets}
      whisperTurbo={Boolean(library.whisper_turbo)}
      vocalSep={Boolean(library.vocal_sep)}
      localTranslation={Boolean(library.local_translation)}
      cloudTranslation={Boolean(library.cloud_translation)}
      cloudModel={library.cloud_model}
      uploadingMedia={uploadingMedia}
      busy={busy}
      error={error}
      formatTitle={titleOf}
      onUploadMedia={uploadMediaFile}
      onSubmitTranscribe={submitTranscribe}
      onSubmitImport={submitImport}
      onClearError={() => setError('')}
    />
    <Suspense fallback={panelSkeleton}>
      {review && project && <GeminiReview time={time(review.target.start, true)} mediaAvailable={Boolean(project.media)}
        frameAvailable={Boolean(project.media && !project.audio_only && /\.(mp4|webm|m4v)$/i.test(project.name))}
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
    </Suspense>
    </>}
    <StudioModal request={modalRequest} onResolve={handleModalResolve}/>
    <ToastBar message={status} onDismiss={() => setStatus('')}/>
  </div>
}

createRoot(document.getElementById('root')!).render(
  <LazyMotion features={domAnimation}>
    <MotionConfig reducedMotion="user">
      <App/>
    </MotionConfig>
  </LazyMotion>,
)
