import { useEffect, useMemo, useRef, useState } from 'react'
import type { ChangeEvent, FormEvent } from 'react'
import { BookMarked, BookOpen, Check, CheckCircle2, ChevronDown, ChevronLeft, ChevronRight, CircleAlert, Download, Eye, EyeOff, FileText, Flag, FolderOpen, Keyboard, LayoutGrid, Paintbrush, PanelLeftClose, PanelLeftOpen, Pencil, Plus, RefreshCw, Save, ScanText, Search, Sparkles, Trash2, Type, Upload, X } from 'lucide-react'
import { boxPosition, MangaRegionDrawing } from './MangaRegionDrawing'
import type { MangaBox } from './MangaRegionDrawing'
import { MangaSearchReplace } from './MangaSearchReplace'
import type { BatchReplaceItem } from './MangaSearchReplace'
import { MangaStylePanel } from './MangaStylePanel'
import type { MangaStyle, MangaTypeface } from './MangaStylePanel'
import type { SharedGlossary } from './GlossaryLibrary'
import { TermDiscoveryPanel } from './TermDiscoveryPanel'
import { MangaMaskEditor } from './MangaMaskEditor'
import type { MaskStroke } from './MangaMaskEditor'
import { PopoverMenu } from './components/PopoverMenu'
import { ScrubSlider } from './components/ScrubSlider'
import { StudioSelect } from './components/StudioSelect'
import { StudioSwitch } from './components/StudioSwitch'
import { StudioSheet } from './StudioSheet'
import { studioConfirm, studioPrompt } from './StudioModal'

type MangaPdf = { id: string; name: string; size: number; pages: number | null }
type MangaSummaryStats = {
  pages: number
  regions: number
  enabled: number
  embedded_count: number
  disabled: number
  reviewed_count: number
  unreviewed_count: number
  unreviewed_enabled_count: number
  review_count: number
  blocked_count: number
  overflow_count: number
  layout_risk_count: number
  missing_layout_count: number
  glossary_corrected_count: number
}
type MangaProjectSummary = {
  id: string
  name: string
  pages: number
  summary: MangaSummaryStats
  has_reference: boolean
  updated_at: number
}
type MangaJob = {
  id: string
  project: string
  name: string
  state: 'running' | 'done' | 'error' | 'interrupted'
  label: string
  step: number
  completed: number
  total: number
  available: boolean
  error?: string
}
type MangaLibrary = {
  projects: MangaProjectSummary[]
  pdfs: MangaPdf[]
  jobs: MangaJob[]
  ready: boolean
  typefaces?: MangaTypeface[]
  recommended_style?: MangaStyle
  region_style_presets?: { id: string; label: string }[]
}
type MangaRegion = {
  id: string
  layout_id?: string
  layout_kind?: string
  box: MangaBox
  text_box: MangaBox
  direction: 'vertical' | 'horizontal'
  ja: string
  zh: string
  enabled: boolean
  confidence: number
  note?: string
  needs_review?: string
  initial_needs_review?: string
  ja_raw_ocr?: string
  ja_ocr?: string
  ja_initial?: string
  ja_primary_ocr?: string
  ja_recheck?: string
  zh_initial?: string
  reviewed?: boolean
  reviewed_at?: string
  manual_mask?: 'dark' | 'light'
  split_from?: string
  style_preset?: string
  font_scale?: number
}
type MangaPage = {
  index: number
  file: string
  size: [number, number]
  has_reference: boolean
  has_clean: boolean
  has_translated: boolean
  missing_layout_ids: string[]
  regions: MangaRegion[]
}
type MangaReviewItem = {
  page_index: number
  page_file: string
  id: string
  layout_id: string
  kind: string
  enabled: boolean
  reviewed: boolean
  confidence: number
  ja: string
  zh: string
  reason: string
}
type MangaTermHint = {
  page_index: number
  region_id: string
  source: string
  suggested: string
  terms: { ja: string; zh: string }[]
}
type MangaProject = {
  id: string
  name: string
  meta: Record<string, unknown>
  style: MangaStyle
  revision: string
  pages: MangaPage[]
  blocked: { id: string; reason: string }[]
  review_queue: { schema: number; summary: MangaSummaryStats; items: MangaReviewItem[] }
  glossary_tsv?: string
  term_hints?: Record<string, MangaTermHint>
}

type FilterMode = 'all' | 'review' | 'unreviewed' | 'reviewed'
type LeftPane = 'original' | 'reference'
type RightPane = 'translated' | 'clean'
type Drawing = {
  action: 'add' | 'redraw' | 'split'
  region_id?: string
  ink: 'dark' | 'light'
  boxes: MangaBox[]
}
type LayoutChange = Drawing | { action: 'move'; region_id: string; position: number } | { action: 'delete'; region_id: string }
type PageUpdate = Pick<MangaProject, 'revision' | 'blocked' | 'review_queue'> & { page_index: number }

async function mangaRequest(path: string, method = 'GET', body?: object) {
  const response = await fetch(path, {
    method,
    headers: body ? { 'Content-Type': 'application/json' } : undefined,
    body: body ? JSON.stringify(body) : undefined,
  })
  if (!response.ok) {
    const payload = await response.json().catch(() => ({}))
    throw new Error(typeof payload.detail === 'string' ? payload.detail : '请求失败，请检查输入后重试。')
  }
  return response
}

async function mangaApi<T>(path: string, method = 'GET', body?: object): Promise<T> {
  return (await mangaRequest(path, method, body)).json() as Promise<T>
}

async function saveBlob(response: Response, fallbackName: string) {
  const url = URL.createObjectURL(await response.blob())
  const link = document.createElement('a')
  link.href = url
  link.download = fallbackName
  link.click()
  window.setTimeout(() => URL.revokeObjectURL(url), 1000)
}

const formatSize = (bytes: number) => bytes >= 1024 * 1024
  ? `${(bytes / (1024 * 1024)).toFixed(1)} MB`
  : `${Math.max(1, Math.round(bytes / 1024))} KB`

export function MangaWorkbench({
  onDraftPendingChange,
  sharedGlossaries = [],
  openProjectRequest = '',
  cloudTranslationReady = false,
  cloudModel = '',
}: {
  onDraftPendingChange: (pending: boolean) => void
  sharedGlossaries?: SharedGlossary[]
  openProjectRequest?: string
  cloudTranslationReady?: boolean
  cloudModel?: string
}) {
  const [library, setLibrary] = useState<MangaLibrary>({ projects: [], pdfs: [], jobs: [], ready: false })
  const [project, setProject] = useState<MangaProject>()
  const [pageIndex, setPageIndex] = useState(1)
  const [selectedId, setSelectedId] = useState('')
  const [filter, setFilter] = useState<FilterMode>('all')
  const [leftPane, setLeftPane] = useState<LeftPane>('original')
  const [rightPane, setRightPane] = useState<RightPane>('translated')
  const [showBoxes, setShowBoxes] = useState(true)
  const [showThumbs, setShowThumbs] = useState(false)
  const [mangaSidebarOpen, setMangaSidebarOpen] = useState(false)
  const [renderTick, setRenderTick] = useState(0)

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'b') {
        e.preventDefault()
        setMangaSidebarOpen((v) => !v)
      }
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [])
  const [drawing, setDrawing] = useState<Drawing | null>(null)
  const [showMask, setShowMask] = useState(false)
  const [styleDraft, setStyleDraft] = useState<MangaStyle>()

  const [draftJa, setDraftJa] = useState('')
  const [draftZh, setDraftZh] = useState('')
  const [draftNote, setDraftNote] = useState('')
  const [draftDir, setDraftDir] = useState<'vertical' | 'horizontal'>('vertical')
  const [draftStylePreset, setDraftStylePreset] = useState('')
  const [draftFontScale, setDraftFontScale] = useState(1)
  const [maskEditorOpen, setMaskEditorOpen] = useState(false)
  const [draftEnabled, setDraftEnabled] = useState(true)
  const [draftReviewed, setDraftReviewed] = useState(false)

  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState(false)
  const [status, setStatus] = useState('')
  const [error, setError] = useState('')
  const [job, setJob] = useState<MangaJob>()

  const [jaPdf, setJaPdf] = useState('')
  const [zhPdf, setZhPdf] = useState('')
  const [projectName, setProjectName] = useState('')
  const [startPage, setStartPage] = useState(1)
  const [endPage, setEndPage] = useState<number | ''>('')
  const [importDir, setImportDir] = useState<'auto' | 'vertical' | 'horizontal'>('auto')
  const [glossaryText, setGlossaryText] = useState('')
  const [importGlossaryId, setImportGlossaryId] = useState('')
  const [projectGlossaryOpen, setProjectGlossaryOpen] = useState(false)
  const [projectGlossaryDraft, setProjectGlossaryDraft] = useState('')
  const [projectGlossaryPick, setProjectGlossaryPick] = useState('')
  const [searchReplaceOpen, setSearchReplaceOpen] = useState(false)
  const [termDiscoveryOpen, setTermDiscoveryOpen] = useState(false)
  const [shortcutsOpen, setShortcutsOpen] = useState(false)
  const [uploading, setUploading] = useState<'ja' | 'zh' | null>(null)
  const [formError, setFormError] = useState('')

  const importDialog = useRef<HTMLDialogElement>(null)
  const originalCanvas = useRef<HTMLDivElement>(null)

  const currentPage = project?.pages[pageIndex - 1]
  const selectedRegion = useMemo(
    () => currentPage?.regions.find((r) => r.id === selectedId) ?? currentPage?.regions[0],
    [currentPage, selectedId],
  )
  const reviewIds = useMemo(
    () => new Set(project?.review_queue.items.map((item) => item.id).filter(Boolean) ?? []),
    [project?.review_queue.items],
  )
  const blockedMap = useMemo(
    () => new Map((project?.blocked ?? []).map((item) => [item.id, item.reason])),
    [project?.blocked],
  )
  const selectedIndex = currentPage?.regions.findIndex((r) => r.id === selectedRegion?.id) ?? -1
  const neededBoxes = drawing?.action === 'split' ? 2 : 1
  const draftPending = Boolean(selectedRegion && (
    draftJa !== (selectedRegion.ja || '') ||
    draftZh !== (selectedRegion.zh || '') ||
    draftNote !== (selectedRegion.note || '') ||
    draftDir !== (selectedRegion.direction || 'vertical') ||
    draftStylePreset !== (selectedRegion.style_preset || '') ||
    Math.abs(draftFontScale - (selectedRegion.font_scale ?? 1)) > 0.005 ||
    draftEnabled !== Boolean(selectedRegion.enabled) ||
    draftReviewed !== Boolean(selectedRegion.reviewed)
  ))
  const stylePending = Boolean(styleDraft && project && (
    styleDraft.font !== project.style.font || styleDraft.font_size !== project.style.font_size ||
    styleDraft.fill !== project.style.fill || styleDraft.outline !== project.style.outline ||
    styleDraft.outline_color !== project.style.outline_color
  ))
  const pendingChanges = stylePending || draftPending || Boolean(drawing?.boxes.length)

  useEffect(() => onDraftPendingChange(pendingChanges), [pendingChanges, onDraftPendingChange])

  useEffect(() => {
    if (!pendingChanges) return
    function warnBeforeClosing(event: BeforeUnloadEvent) {
      event.preventDefault()
      event.returnValue = ''
    }
    window.addEventListener('beforeunload', warnBeforeClosing)
    return () => window.removeEventListener('beforeunload', warnBeforeClosing)
  }, [pendingChanges])

  async function canLeaveRegion(keepStyle = false) {
    if (busy || loading) return false
    const unsaved = draftPending || Boolean(drawing?.boxes.length) || (!keepStyle && stylePending)
    if (!unsaved) return true
    return studioConfirm({
      title: '放弃未保存的修改',
      message: '当前漫画工程有未保存的修改，确定放弃并继续吗？',
      confirmLabel: '放弃并继续',
      danger: true,
    })
  }

  function syncDraft(region?: MangaRegion) {
    if (!region) {
      setDraftJa('')
      setDraftZh('')
      setDraftNote('')
      setDraftDir('vertical')
      setDraftStylePreset('')
      setDraftFontScale(1)
      setMaskEditorOpen(false)
      setDraftEnabled(false)
      setDraftReviewed(false)
      return
    }
    setDraftJa(region.ja || '')
    setDraftZh(region.zh || '')
    setDraftNote(region.note || '')
    setDraftDir(region.direction || 'vertical')
    setDraftStylePreset(region.style_preset || '')
    setDraftFontScale(region.font_scale ?? 1)
    setMaskEditorOpen(false)
    setDraftEnabled(Boolean(region.enabled))
    setDraftReviewed(Boolean(region.reviewed))
  }

  function applyProject(next: MangaProject, targetPage = 1, targetRegionId?: string) {
    setProject(next)
    setDrawing(null)
    setShowMask(false)
    setStyleDraft(undefined)
    setProjectGlossaryDraft(next.glossary_tsv || '')
    setProjectGlossaryPick('')
    setTermDiscoveryOpen(false)
    const clampedPage = Math.max(1, Math.min(targetPage, Math.max(1, next.pages.length)))
    setPageIndex(clampedPage)
    const page = next.pages[clampedPage - 1]
    if (page && !page.has_reference && leftPane === 'reference') setLeftPane('original')
    const chosen = page?.regions.find((r) => r.id === targetRegionId) ?? page?.regions[0]
    setSelectedId(chosen?.id || '')
    syncDraft(chosen)
    setRenderTick((t) => t + 1)
  }

  useEffect(() => {
    if (!openProjectRequest || openProjectRequest === project?.id) return
    void openProject(openProjectRequest)
  }, [openProjectRequest])

  async function refreshLibrary(openFirst = false) {
    const data = await mangaApi<MangaLibrary>('/api/manga/library')
    setLibrary(data)
    setJob((prev) => prev?.state === 'running' ? prev : data.jobs[0])
    if (data.pdfs.length && !jaPdf) {
      const preferredJa = data.pdfs.find((p) => /[-_]j\.pdf$/i.test(p.name)) ?? data.pdfs[0]
      setJaPdf(preferredJa.id)
      if (preferredJa.pages) setEndPage(preferredJa.pages)
      const preferredZh = data.pdfs.find((p) => p.id !== preferredJa.id && /[-_]c\.pdf$/i.test(p.name))
      if (preferredZh) setZhPdf(preferredZh.id)
    }
    if (openFirst && data.projects[0]) {
      const loaded = await mangaApi<MangaProject>(`/api/manga/projects/${data.projects[0].id}`)
      applyProject(loaded)
    }
    return data
  }

  useEffect(() => {
    let ignore = false
    async function init() {
      try {
        const data = await mangaApi<MangaLibrary>('/api/manga/library')
        if (ignore) return
        setLibrary(data)
        setJob(data.jobs[0])
        if (data.pdfs.length) {
          const preferredJa = data.pdfs.find((p) => /[-_]j\.pdf$/i.test(p.name)) ?? data.pdfs[0]
          setJaPdf(preferredJa.id)
          if (preferredJa.pages) setEndPage(preferredJa.pages)
          const preferredZh = data.pdfs.find((p) => p.id !== preferredJa.id && /[-_]c\.pdf$/i.test(p.name))
          if (preferredZh) setZhPdf(preferredZh.id)
        }
        if (data.projects[0]) {
          const first = await mangaApi<MangaProject>(`/api/manga/projects/${data.projects[0].id}`)
          if (!ignore) applyProject(first)
        }
      } catch (e) {
        if (!ignore) setError((e as Error).message)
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
        const next = await mangaApi<MangaJob>(`/api/manga/jobs/${job.id}`)
        if (!active) return
        if (next.state === 'running') {
          setJob(next)
          return
        }
        await refreshLibrary(false)
        if (active && next.available && !project?.id) {
          const loaded = await mangaApi<MangaProject>(`/api/manga/projects/${next.project}`)
          if (active) {
            applyProject(loaded)
            setStatus('漫画导入完成')
          }
        }
        if (active) setJob(next)
      } catch (e) {
        if (active) setError((e as Error).message)
      }
    }, 1200)
    return () => { active = false; window.clearTimeout(timer) }
  }, [job, project?.id])

  async function openProject(id: string) {
    if (id === project?.id || !(await canLeaveRegion())) return
    setLoading(true)
    setError('')
    setStatus('')
    try {
      const loaded = await mangaApi<MangaProject>(`/api/manga/projects/${id}`)
      applyProject(loaded)
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setLoading(false)
    }
  }

  async function jumpToPage(nextPage: number, regionId?: string) {
    if (!project) return
    const clamped = Math.max(1, Math.min(nextPage, project.pages.length))
    const page = project.pages[clamped - 1]
    const chosen = page?.regions.find((r) => r.id === regionId) ?? page?.regions[0]
    if ((clamped === pageIndex && chosen?.id === selectedRegion?.id) || !(await canLeaveRegion(true))) return
    setPageIndex(clamped)
    setDrawing(null)
    setShowMask(false)
    if (page && !page.has_reference && leftPane === 'reference') setLeftPane('original')
    setSelectedId(chosen?.id || '')
    syncDraft(chosen)
    setStatus('')
  }

  async function selectRegion(region: MangaRegion) {
    if (drawing || region.id === selectedRegion?.id || !(await canLeaveRegion(true))) return
    setSelectedId(region.id)
    setShowMask(false)
    syncDraft(region)
    setStatus('')
  }

  async function beginDrawing(action: Drawing['action']) {
    if (!currentPage || styleDraft || !(await canLeaveRegion()) || (action !== 'add' && !selectedRegion)) return
    syncDraft(selectedRegion)
    setStatus('')
    setError('')
    setShowMask(false)
    setLeftPane('original')
    setDrawing({ action, region_id: action === 'add' ? undefined : selectedRegion?.id,
      boxes: [], ink: action === 'redraw' ? (selectedRegion?.manual_mask || 'dark') : 'dark' })
    requestAnimationFrame(() => originalCanvas.current?.scrollIntoView({ block: 'nearest', behavior: 'instant' }))
  }

  async function openStyle() {
    if (!project?.style || styleDraft || !(await canLeaveRegion())) return
    syncDraft(selectedRegion)
    setStatus('')
    setStyleDraft({ ...project.style })
  }

  async function saveStyle() {
    if (!project || !styleDraft || busy) return
    setBusy(true)
    setError('')
    setStatus('')
    try {
      const next = await mangaApi<MangaProject>(`/api/manga/projects/${project.id}/style`, 'PUT', {
        revision: project.revision, ...styleDraft,
      })
      setLibrary((library) => ({ ...library, projects: library.projects.map((item) => item.id === project.id
        ? { ...item, summary: next.review_queue.summary } : item) }))
      applyProject(next, pageIndex, selectedRegion?.id)
      setRightPane('translated')
      setStatus('整册嵌字样式已更新')
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  function commitPageUpdate(projectId: string, update: PageUpdate, regions?: MangaRegion[]) {
    setProject((curr) => curr && curr.id === projectId ? {
      ...curr,
      revision: update.revision,
      blocked: update.blocked,
      review_queue: update.review_queue,
      pages: curr.pages.map((p) => p.index === update.page_index ? {
        ...p, has_clean: true, has_translated: true, regions: regions ?? p.regions,
      } : p),
    } : curr)
    setRenderTick((t) => t + 1)
    setLibrary((curr) => ({
      ...curr,
      projects: curr.projects.map((item) => item.id === projectId
        ? { ...item, summary: update.review_queue.summary }
        : item),
    }))
  }

  async function saveLayout(change: LayoutChange) {
    if (!project || !currentPage || busy || loading) return
    if ((change.action === 'move' || change.action === 'delete') && !(await canLeaveRegion())) return
    setBusy(true)
    setStatus('')
    setError('')
    try {
      const updated = await mangaApi<PageUpdate & { regions: MangaRegion[]; selected_id: string }>(
        `/api/manga/projects/${project.id}/pages/${currentPage.index}/layout`, 'PUT',
        { ...change, revision: project.revision },
      )
      commitPageUpdate(project.id, updated, updated.regions)
      setSelectedId(updated.selected_id)
      syncDraft(updated.regions.find((r) => r.id === updated.selected_id))
      setDrawing(null)
      setFilter('all')
      setShowBoxes(true)
      setShowMask(change.action !== 'move' && change.action !== 'delete')
      setStatus(
        change.action === 'delete' ? '已删除误画框并恢复原图'
          : change.action === 'move' ? '已保存阅读顺序'
            : '已保存文字框，可点击「识别此框」自动提取日文与译文',
      )
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  async function saveRegion(markReviewed?: boolean, advanceAfter = false) {
    if (!project || !currentPage || !selectedRegion || busy || drawing) return
    setBusy(true)
    setError('')
    setStatus('')
    const nextReviewed = markReviewed !== undefined ? markReviewed : draftReviewed
    try {
      const updated = await mangaApi<PageUpdate & { region: MangaRegion }>(
        `/api/manga/projects/${project.id}/pages/${currentPage.index}/regions/${selectedRegion.id}`, 'PUT', {
        revision: project.revision,
        ja: draftJa,
        zh: draftZh,
        note: draftNote,
        direction: draftDir,
        style_preset: draftStylePreset,
        font_scale: draftFontScale,
        enabled: draftEnabled,
        reviewed: nextReviewed,
      })
      const nextRegions = currentPage.regions.map((r) => r.id === updated.region.id ? updated.region : r)
      commitPageUpdate(project.id, updated, nextRegions)
      syncDraft(updated.region)
      const warning = updated.blocked.find((b) => b.id === updated.region.id)
      setStatus(warning
        ? `已保存改稿。${warning.reason}`
        : nextReviewed ? '已保存、重渲染本页并标记完成' : '已保存并重渲染本页')
      if (advanceAfter && !warning) {
        const nextReview = updated.review_queue.items.find((item) => item.id && !(item.page_index === currentPage.index && item.id === updated.region.id))
        if (nextReview) {
          setPageIndex(nextReview.page_index)
          const targetPage = project.pages[nextReview.page_index - 1]
          const targetRegions = nextReview.page_index === currentPage.index ? nextRegions : (targetPage?.regions ?? [])
          const chosen = targetRegions.find((r) => r.id === nextReview.id)
          if (chosen) {
            setSelectedId(chosen.id)
            syncDraft(chosen)
          }
        } else {
          const remaining = nextRegions.find((r) => !r.reviewed && r.id !== updated.region.id)
          if (remaining) {
            setSelectedId(remaining.id)
            syncDraft(remaining)
          }
        }
      }
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  async function recognizeRegion(options: { ocr: boolean; translate: boolean; provider: 'local' | 'cloud' }) {
    if (!project || !currentPage || !selectedRegion || busy || drawing) return
    setBusy(true)
    setError('')
    setStatus('')
    try {
      const updated = await mangaApi<PageUpdate & { region: MangaRegion; term_hints?: Record<string, MangaTermHint> }>(
        `/api/manga/projects/${project.id}/pages/${currentPage.index}/regions/${selectedRegion.id}/recognize`,
        'POST',
        {
          revision: project.revision,
          ocr: options.ocr,
          translate: options.translate,
          direction: draftDir,
          ja_override: options.ocr ? undefined : draftJa,
          provider: options.provider,
        },
      )
      const nextRegions = currentPage.regions.map((r) => r.id === updated.region.id ? updated.region : r)
      commitPageUpdate(project.id, updated, nextRegions)
      if (updated.term_hints) {
        setProject((curr) => curr && curr.id === project.id ? { ...curr, term_hints: updated.term_hints } : curr)
      }
      syncDraft(updated.region)
      if (options.ocr) {
        setStatus(updated.region.ja
          ? `已识别此框（OCR ${updated.region.confidence} 分）${options.translate ? '并生成译文' : ''}`
          : '未识别出清晰日文，请手动填写或调整文字框')
      } else {
        setStatus(options.provider === 'cloud' ? '已用在线 API 重译此框' : '已用本地模型重译此框')
      }
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  async function batchReplaceRegions(updates: BatchReplaceItem[]) {
    if (!project || busy || !updates.length || !(await canLeaveRegion())) return
    setBusy(true)
    setError('')
    setStatus('')
    try {
      const result = await mangaApi<{
        revision: string
        updated_count: number
        affected_pages: number[]
        pages: Record<string, MangaRegion[]>
        blocked: { id: string; reason: string }[]
        review_queue: MangaProject['review_queue']
        term_hints?: Record<string, MangaTermHint>
      }>(`/api/manga/projects/${project.id}/batch-replace`, 'POST', {
        revision: project.revision,
        updates,
      })
      const affectedSet = new Set(result.affected_pages)
      setProject((curr) => curr && curr.id === project.id ? {
        ...curr,
        revision: result.revision,
        blocked: result.blocked,
        review_queue: result.review_queue,
        term_hints: result.term_hints ?? curr.term_hints,
        pages: curr.pages.map((p) => affectedSet.has(p.index) ? {
          ...p,
          has_clean: true,
          has_translated: true,
          regions: result.pages[String(p.index)] ?? p.regions,
        } : p),
      } : curr)
      setRenderTick((t) => t + 1)
      setLibrary((curr) => ({
        ...curr,
        projects: curr.projects.map((item) => item.id === project.id
          ? { ...item, summary: result.review_queue.summary }
          : item),
      }))
      const updatedCurrentRegions = result.pages[String(pageIndex)]
      if (updatedCurrentRegions && selectedRegion) {
        const refreshed = updatedCurrentRegions.find((r) => r.id === selectedRegion.id)
        if (refreshed) syncDraft(refreshed)
      }
      if (result.updated_count > 0) {
        const pageLabels = result.affected_pages.map((p) => `第 ${p} 页`).join('、')
        setStatus(`已批量替换 ${result.updated_count} 处，仅重嵌 ${pageLabels}`)
      } else {
        setStatus('所选条目与原文相同，未产生改动')
      }
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  async function renameMangaProject() {
    if (!project || busy || loading) return
    const nextTitle = await studioPrompt({
      title: '重命名漫画工程',
      defaultValue: project.name,
      placeholder: '输入新的漫画工程名称',
      confirmLabel: '保存名称',
      maxLength: 120,
    })
    if (nextTitle === null || !nextTitle.trim()) return
    setBusy(true)
    setError('')
    try {
      const updated = await mangaApi<MangaProjectSummary>(`/api/manga/projects/${project.id}`, 'PATCH', { title: nextTitle.trim() })
      setProject((curr) => curr?.id === project.id ? { ...curr, name: updated.name } : curr)
      setLibrary((curr) => ({
        ...curr,
        projects: curr.projects.map((item) => item.id === project.id ? { ...item, name: updated.name } : item),
      }))
      setStatus('漫画工程名称已更新')
    } catch (e) { setError((e as Error).message) }
    finally { setBusy(false) }
  }

  async function deleteMangaProject() {
    if (!project || busy || loading) return
    const ok = await studioConfirm({
      title: '永久删除漫画工程',
      message: `确定永久删除漫画工程「${project.name}」吗？\n\n原始 PDF 仍保留在 data/input/manga/ 中。`,
      confirmLabel: '确认删除',
      danger: true,
    })
    if (!ok) return
    setBusy(true)
    setError('')
    try {
      await mangaApi<{ deleted: string }>(`/api/manga/projects/${project.id}`, 'DELETE')
      const nextLib = await mangaApi<MangaLibrary>('/api/manga/library')
      setLibrary(nextLib)
      if (nextLib.projects[0]) {
        await openProject(nextLib.projects[0].id)
      } else {
        setProject(undefined)
        setSelectedId('')
      }
      setStatus('漫画工程已删除')
    } catch (e) { setError((e as Error).message) }
    finally { setBusy(false) }
  }

  async function saveProjectGlossary() {
    if (!project || busy) return
    setBusy(true)
    setError('')
    setStatus('')
    try {
      const updated = await mangaApi<{ glossary_tsv: string; term_hints: Record<string, MangaTermHint> }>(
        `/api/manga/projects/${project.id}/glossary`, 'PUT', {
        glossary_text: projectGlossaryDraft,
        glossary_id: projectGlossaryPick || null,
      })
      setProject((curr) => curr && curr.id === project.id
        ? { ...curr, glossary_tsv: updated.glossary_tsv, term_hints: updated.term_hints } : curr)
      setProjectGlossaryDraft(updated.glossary_tsv)
      setProjectGlossaryPick('')
      setStatus('工程词表已更新，已刷新全册术语提示')
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  async function confirmCleanPage() {
    if (!project || !currentPage || busy || !(await canLeaveRegion(true))) return
    setBusy(true)
    setError('')
    setStatus('')
    try {
      const updated = await mangaApi<PageUpdate & { confirmed_count: number; regions: MangaRegion[] }>(
        `/api/manga/projects/${project.id}/pages/${currentPage.index}/confirm-clean`, 'POST', {
        revision: project.revision,
      })
      commitPageUpdate(project.id, updated, updated.regions)
      const current = updated.regions.find((r) => r.id === selectedRegion?.id) ?? updated.regions[0]
      syncDraft(current)
      setStatus(updated.confirmed_count > 0
        ? `已将本页 ${updated.confirmed_count} 处无告警已嵌字框标为已确认`
        : '本页没有可批量确认的无告警气泡')
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  async function saveMaskStrokes(strokes: MaskStroke[]) {
    if (!project || !currentPage || !selectedRegion || busy || drawing) return
    setBusy(true)
    setError('')
    setStatus('')
    try {
      const updated = await mangaApi<PageUpdate & { region: MangaRegion }>(
        `/api/manga/projects/${project.id}/pages/${currentPage.index}/regions/${selectedRegion.id}/mask`,
        'PUT',
        { revision: project.revision, strokes },
      )
      const nextRegions = currentPage.regions.map((r) => r.id === updated.region.id ? updated.region : r)
      commitPageUpdate(project.id, updated, nextRegions)
      syncDraft(updated.region)
      setMaskEditorOpen(false)
      setStatus(`已保存 ${updated.region.layout_id || updated.region.id} 清字掩码并重渲染本页`)
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  async function rerenderCurrentPage() {
    if (!project || !currentPage || busy) return
    setBusy(true)
    setError('')
    setStatus('')
    try {
      const updated = await mangaApi<PageUpdate>(`/api/manga/projects/${project.id}/pages/${currentPage.index}/render`, 'POST')
      commitPageUpdate(project.id, updated)
      setStatus(`已重新渲染第 ${currentPage.index} 页`)
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  async function exportBook(kind: 'pdf' | 'clean-pdf' | 'zip' | 'compare-zip' | 'long-strip') {
    if (!project || busy) return
    setBusy(true)
    setError('')
    setStatus('')
    try {
      const response = await mangaRequest(`/api/manga/projects/${project.id}/export/${kind}`)
      const contentType = (response.headers.get('content-type') || '').toLowerCase()
      const ext = kind === 'zip' || kind === 'compare-zip' ? 'zip'
        : kind === 'long-strip' ? (contentType.includes('zip') ? 'zip' : 'png')
          : 'pdf'
      const suffix = {
        'clean-pdf': '清字',
        pdf: '汉化',
        zip: '漫画工程',
        'compare-zip': '双拼校对',
        'long-strip': '条漫长图',
      }[kind]
      await saveBlob(response, `${project.name}-${suffix}.${ext}`)
      setStatus(`已导出${suffix}文件`)
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  async function uploadPdf(target: 'ja' | 'zh', event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0]
    event.target.value = ''
    if (!file) return
    setUploading(target)
    setFormError('')
    try {
      const response = await fetch(`/api/manga/upload?filename=${encodeURIComponent(file.name)}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/pdf' },
        body: file,
      })
      if (!response.ok) {
        const payload = await response.json().catch(() => ({}))
        throw new Error(typeof payload.detail === 'string' ? payload.detail : 'PDF 上传失败。')
      }
      const created = (await response.json()) as MangaPdf
      await refreshLibrary(false)
      if (target === 'ja') {
        setJaPdf(created.id)
        if (created.pages) setEndPage(created.pages)
      } else {
        setZhPdf(created.id)
      }
    } catch (e) {
      setFormError((e as Error).message)
    } finally {
      setUploading(null)
    }
  }

  async function startImport(event: FormEvent) {
    event.preventDefault()
    if (!jaPdf) {
      setFormError('请先选择或上传日文原版 PDF。')
      return
    }
    setBusy(true)
    setFormError('')
    setError('')
    try {
      const created = await mangaApi<MangaJob>('/api/manga/projects', 'POST', {
        ja_pdf: jaPdf,
        zh_pdf: zhPdf || null,
        name: projectName.trim(),
        start_page: startPage,
        end_page: endPage === '' ? null : Number(endPage),
        direction: importDir,
        glossary_text: glossaryText,
        glossary_id: importGlossaryId || null,
      })
      setJob(created)
      setImportGlossaryId('')
      importDialog.current?.close()
      setStatus('已开始导入漫画 PDF')
    } catch (e) {
      setFormError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  function jumpNext(mode: 'review' | 'unreviewed', offset = 1) {
    if (!project) return
    if (mode === 'review') {
      const items = project.review_queue.items.filter((item) => item.id)
      if (!items.length) return
      const currentIdx = items.findIndex((item) => item.page_index === pageIndex && item.id === selectedRegion?.id)
      const next = items[(currentIdx + offset + items.length) % items.length]
      jumpToPage(next.page_index, next.id)
      return
    }
    const allUnreviewed: { page: number; id: string }[] = []
    for (const page of project.pages) {
      for (const region of page.regions) {
        if (!region.reviewed) allUnreviewed.push({ page: page.index, id: region.id })
      }
    }
    if (!allUnreviewed.length) return
    const currentIdx = allUnreviewed.findIndex((item) => item.page === pageIndex && item.id === selectedRegion?.id)
    const next = allUnreviewed[(currentIdx + offset + allUnreviewed.length) % allUnreviewed.length]
    jumpToPage(next.page, next.id)
  }

  const cleanConfirmableCount = useMemo(() => (currentPage?.regions ?? []).filter((r) => (
    !r.reviewed && r.enabled && !r.needs_review && !blockedMap.has(r.id) && Boolean(r.zh?.trim())
  )).length, [currentPage, blockedMap])

  const selectedTermHint = useMemo(() => {
    if (!project?.term_hints || !selectedRegion) return undefined
    const hint = project.term_hints[`${pageIndex}:${selectedRegion.id}`]
    return hint && hint.source === draftJa ? hint : undefined
  }, [project?.term_hints, pageIndex, selectedRegion, draftJa])

  const mangaShortcuts = useRef({
    active: false,
    save: () => {},
    saveConfirmNext: () => {},
    jumpReview: (_offset: number) => {},
    turnPage: (_offset: number) => {},
  })
  mangaShortcuts.current = {
    active: Boolean(project && !drawing && !styleDraft),
    save: () => { if (selectedRegion && !busy) void saveRegion() },
    saveConfirmNext: () => { if (selectedRegion && !busy) void saveRegion(true, true) },
    jumpReview: (offset: number) => jumpNext('review', offset),
    turnPage: (offset: number) => jumpToPage(pageIndex + offset),
  }

  useEffect(() => {
    function onKeyDown(event: KeyboardEvent) {
      const actions = mangaShortcuts.current
      if (!actions.active) return
      if (document.querySelector('dialog[open]')) return
      const target = event.target as HTMLElement | null
      const inField = Boolean(target && (target.tagName === 'INPUT' || target.tagName === 'TEXTAREA' || target.tagName === 'SELECT' || target.isContentEditable))
      const key = event.key.toLowerCase()
      if ((event.ctrlKey || event.metaKey) && key === 's') {
        event.preventDefault()
        actions.save()
        return
      }
      if ((event.ctrlKey || event.metaKey) && event.key === 'Enter') {
        event.preventDefault()
        actions.saveConfirmNext()
        return
      }
      if (event.altKey && !event.ctrlKey && !event.metaKey) {
        if (key === 'n') { event.preventDefault(); actions.jumpReview(1); return }
        if (key === 'p') { event.preventDefault(); actions.jumpReview(-1); return }
      }
      if (inField || event.ctrlKey || event.metaKey || event.altKey) return
      if (event.key === '[') { event.preventDefault(); actions.turnPage(-1); return }
      if (event.key === ']') { event.preventDefault(); actions.turnPage(1) }
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [])

  const visibleRegions = useMemo(() => {
    const regions = currentPage?.regions ?? []
    if (filter === 'unreviewed') return regions.filter((r) => !r.reviewed)
    if (filter === 'reviewed') return regions.filter((r) => Boolean(r.reviewed))
    return regions
  }, [currentPage, filter])

  const selectedJaPdf = library.pdfs.find((p) => p.id === jaPdf)
  const summary = project?.review_queue.summary
  const running = job?.state === 'running'
  const imgVersion = `${project?.revision || ''}-${renderTick}`
  const previewRegion = styleDraft ? [selectedRegion, ...(currentPage?.regions ?? [])]
    .find((region) => region?.enabled && region.zh.trim() && !blockedMap.has(region.id)) : undefined

  const renderPageCanvas = (pane: LeftPane | RightPane, label: string) => {
    if (!project || !currentPage) return null
    const [pageW, pageH] = currentPage.size
    const base = `/api/manga/projects/${project.id}/pages/${currentPage.index}`
    const version = encodeURIComponent(imgVersion)
    const src = `${base}/image/${pane}?v=${version}`
    const drawHere = pane === 'original' && drawing && pageW > 0 && pageH > 0
    const maskRegion = pane === 'original' && showMask && !drawing ? selectedRegion : undefined
    return <div className="manga-canvas-card">
      <div className="manga-canvas-head">
        <strong>{label}</strong>
        <span>{currentPage.file} · {pageW}×{pageH}</span>
      </div>
      <div className="manga-stage" ref={pane === 'original' ? originalCanvas : undefined}>
        <img src={src} width={pageW} height={pageH} alt={`${currentPage.file} ${label}`} draggable={false}/>
        {showBoxes && pageW > 0 && pageH > 0 && <div className="manga-overlay-layer">
          {currentPage.regions.map((region, index) => {
            const isSelected = region.id === selectedRegion?.id
            const isReview = reviewIds.has(region.id)
            const isReviewed = Boolean(region.reviewed)
            const isBlocked = blockedMap.has(region.id)
            const stateClass = isBlocked ? 'blocked'
              : isReview ? 'review'
              : isReviewed ? 'done'
              : region.enabled ? 'auto' : 'disabled'
            return <button
              key={region.id}
              type="button"
              className={`manga-box ${stateClass} ${isSelected ? 'selected' : ''}`}
              style={boxPosition(region.box, currentPage.size)}
              title={`${region.layout_id || `#${index + 1}`} · 置信度 ${region.confidence} · ${region.zh || region.ja}`}
              aria-label={`选择气泡 ${region.layout_id || region.id}`}
              onClick={() => selectRegion(region)}
            >
              <span className="manga-box-tag">{region.layout_id || index + 1}</span>
            </button>
          })}
        </div>}
        {maskRegion && pageW > 0 && pageH > 0 && <span className="manga-mask-layer"
          aria-label="清字范围预览"
          style={{
            ...boxPosition(maskRegion.box, currentPage.size),
            maskImage: `url("${base}/regions/${maskRegion.id}/mask?v=${version}")`,
          }}
        />}
        {drawHere && <MangaRegionDrawing size={currentPage.size} boxes={drawing.boxes}
          disabled={busy || drawing.boxes.length >= neededBoxes}
          onDraw={(box) => setDrawing((active) => active && active.boxes.length < neededBoxes
            ? { ...active, boxes: [...active.boxes, box] } : active)}
        />}
      </div>
    </div>
  }

  return <div className={mangaSidebarOpen ? 'shell manga-studio' : 'shell manga-studio sidebar-collapsed'}>
    {mangaSidebarOpen && <aside className="sidebar">
      <div className="library-heading">
        <h2>漫画工程</h2>
        <span>{library.projects.length}</span>
        <button type="button" className="icon sidebar-toggle-btn" aria-label="收起漫画工程侧栏" title="收起漫画工程侧栏（Ctrl+B）"
          onClick={() => setMangaSidebarOpen(false)}><PanelLeftClose size={16}/></button>
      </div>
      <button className="new" disabled={running} onClick={() => { setFormError(''); importDialog.current?.showModal() }}>
        <Plus size={17}/> 导入漫画 PDF
      </button>
      <nav aria-label="漫画工程">
        {library.projects.map((item) => <button
          key={item.id}
          className={`project-button ${project?.id === item.id ? 'chosen' : ''}`}
          aria-current={project?.id === item.id ? 'page' : undefined}
          onClick={() => void openProject(item.id)}
        >
          <span className="folder-icon"><BookOpen size={17}/></span>
          <span className="project-copy">
            <strong title={item.name}>{item.name}</strong>
            <small>
              <span>{item.pages} 页</span>
              <span>已确认 {item.summary.reviewed_count}/{item.summary.regions}</span>
              {item.summary.review_count > 0 && <span>待复核 {item.summary.review_count}</span>}
            </small>
          </span>
        </button>)}
        {!library.projects.length && !loading && <p className="library-empty">暂无漫画工程，请先导入 PDF</p>}
      </nav>
      <div className="sidebar-bottom"><FolderOpen size={16}/><span>漫画 PDF</span><strong>{library.pdfs.length} 份</strong></div>
    </aside>}
    <main className="manga-main">
      {job && <div className={`job ${job.state}`} role="status">
        <span><strong>{job.name} · {job.label}</strong>{job.error && <small>{job.error}</small>}</span>
        {job.state === 'running' ? <progress value={job.completed} max={job.total} aria-label="漫画导入进度"/> : <>
          {job.available && project?.id !== job.project && <button className="mini" onClick={() => void openProject(job.project)}>打开工程</button>}
          <button className="icon" aria-label="关闭任务提示" onClick={() => setJob(undefined)}><X size={17}/></button>
        </>}
      </div>}
      {error && <div className="error" role="alert"><CircleAlert size={17}/><span>{error}</span><button className="icon" aria-label="关闭错误提示" onClick={() => setError('')}><X size={16}/></button></div>}
      {!project ? <section className="emptyWorkspace">
        <BookOpen size={37}/>
        <h1>{loading ? '正在打开漫画工作台' : '导入日文漫画 PDF 开始校对'}</h1>
        {!loading && <button className="primary" onClick={() => { setFormError(''); importDialog.current?.showModal() }}>
          <Plus size={16}/> 导入漫画 PDF
        </button>}
      </section> : <>
        <div className="head manga-head">
          <div className="heading">
            <div className="heading-row">
              <PopoverMenu
                align="left"
                triggerClassName="project-switcher-trigger"
                menuClassName="project-switcher-menu"
                triggerAriaLabel="切换或管理漫画工程"
                triggerTitle="切换漫画工程（Ctrl+B 固定/隐藏侧栏）"
                menuAriaLabel="漫画工程切换列表"
                trigger={<>
                  <span className="project-switcher-title">{project.name}</span>
                  <ChevronDown size={13}/>
                </>}
              >
                {(close) => <>
                  <button type="button" role="menuitem" className="switcher-new-btn" disabled={running}
                    onClick={() => { close(); setFormError(''); importDialog.current?.showModal() }}>
                    <span className="menu-item-lead"><Plus size={14}/> 导入漫画 PDF</span>
                  </button>
                  <div className="switcher-divider" role="separator"/>
                  <div className="switcher-list">
                    {library.projects.map((item) => {
                      const active = project.id === item.id
                      return <button key={item.id} type="button" role="menuitem" className={active ? 'active' : undefined}
                        onClick={() => { close(); void openProject(item.id) }}>
                        <span className="menu-item-lead switcher-item-copy">
                          <BookOpen size={13}/>
                          <span className="switcher-item-title" title={item.name}>{item.name}</span>
                        </span>
                        {active && <Check size={13}/>}
                      </button>
                    })}
                  </div>
                  <div className="switcher-divider" role="separator"/>
                  <button type="button" role="menuitem" disabled={busy || loading}
                    onClick={() => { close(); void renameMangaProject() }}>
                    <span className="menu-item-lead"><Pencil size={13}/> 重命名当前工程</span>
                  </button>
                  <button type="button" role="menuitem"
                    onClick={() => { close(); setMangaSidebarOpen((v) => !v) }}>
                    <span className="menu-item-lead">{mangaSidebarOpen ? <PanelLeftClose size={13}/> : <PanelLeftOpen size={13}/>} {mangaSidebarOpen ? '隐藏工程侧栏' : '固定工程侧栏'}</span>
                    <span className="menu-badge">Ctrl+B</span>
                  </button>
                  <button type="button" role="menuitem" className="danger-item" disabled={busy || loading}
                    onClick={() => { close(); void deleteMangaProject() }}>
                    <span className="menu-item-lead"><Trash2 size={13}/> 删除当前工程</span>
                  </button>
                </>}
              </PopoverMenu>
              <div className="meta manga-meta-inline">
                <span>{project.pages.length} 页</span>
                <span className="dot"/>
                <span>嵌字 {summary?.embedded_count ?? 0}/{summary?.regions ?? 0}</span>
                <span className="dot"/>
                <span>确认 {summary?.reviewed_count ?? 0}/{summary?.regions ?? 0}</span>
                {(summary?.review_count ?? 0) > 0 && <><span className="dot"/><span>待复核 {summary?.review_count}</span></>}
                {(summary?.overflow_count ?? 0) > 0 && <><span className="dot"/><strong className="manga-danger">溢出 {summary?.overflow_count}</strong></>}
                {(summary?.layout_risk_count ?? 0) > 0 && <><span className="dot"/><strong className="manga-danger">偏位 {summary?.layout_risk_count}</strong></>}
              </div>
            </div>
          </div>
          <div className="actions">
            {status && <span className="manga-status" role="status">{status}</span>}
            <PopoverMenu
              triggerClassName={(termDiscoveryOpen || searchReplaceOpen || projectGlossaryOpen || Boolean(styleDraft)) ? 'secondary active' : 'secondary'}
              triggerAriaLabel="漫画工具"
              menuAriaLabel="漫画辅助工具"
              disabled={busy || loading || Boolean(drawing)}
              trigger={<><Sparkles size={14}/> 漫画工具 <ChevronDown size={13}/></>}
            >
              {(close) => <>
                <button type="button" role="menuitem" onClick={() => { close(); setTermDiscoveryOpen(true) }}>
                  <span className="menu-item-lead"><Sparkles size={14}/> 提取专名</span>
                </button>
                <button type="button" role="menuitem" onClick={() => { close(); setSearchReplaceOpen(true) }}>
                  <span className="menu-item-lead"><Search size={14}/> 全册查找替换</span>
                </button>
                <button type="button" role="menuitem" onClick={() => { close(); setProjectGlossaryOpen(true) }}>
                  <span className="menu-item-lead"><BookMarked size={14}/> 工程词表</span>
                </button>
                <button type="button" role="menuitem" disabled={!project.style || !currentPage}
                  onClick={() => { close(); openStyle() }}>
                  <span className="menu-item-lead"><Type size={14}/> 整册嵌字样式</span>
                </button>
                <button type="button" role="menuitem" disabled={Boolean(styleDraft)}
                  onClick={() => { close(); void rerenderCurrentPage() }}>
                  <span className="menu-item-lead"><RefreshCw size={14}/> 重渲染本页</span>
                </button>
              </>}
            </PopoverMenu>
            <PopoverMenu
              triggerClassName="primary"
              triggerAriaLabel="导出整册"
              menuAriaLabel="选择整册导出格式"
              disabled={busy || stylePending}
              trigger={<><Download size={15}/> 导出整册 <ChevronDown size={13}/></>}
            >
              {(close) => <>
                <button type="button" role="menuitem" disabled={busy || stylePending} onClick={() => { close(); void exportBook('pdf') }}>导出汉化 PDF</button>
                <button type="button" role="menuitem" disabled={busy || stylePending} onClick={() => { close(); void exportBook('clean-pdf') }}>导出清字 PDF</button>
                <button type="button" role="menuitem" disabled={busy || stylePending} onClick={() => { close(); void exportBook('long-strip') }}>导出条漫长图（PNG / 分段 ZIP）</button>
                <button type="button" role="menuitem" disabled={busy || stylePending} onClick={() => { close(); void exportBook('compare-zip') }}>导出双拼校对包（左原图右汉化 ZIP）</button>
                <button type="button" role="menuitem" disabled={busy || stylePending} onClick={() => { close(); void exportBook('zip') }}>导出整册 ZIP（含 JSON）</button>
              </>}
            </PopoverMenu>
          </div>
        </div>

        {termDiscoveryOpen && <StudioSheet title="提取漫画专名与高频词" wide onClose={() => setTermDiscoveryOpen(false)}>
          <TermDiscoveryPanel
            mode="manga"
            key={`manga-discover-${project.id}`}
            fetchUrl={`/api/manga/projects/${project.id}/discover-terms`}
            busy={busy}
            onJump={(ex) => { if (ex.page_index) { setTermDiscoveryOpen(false); jumpToPage(ex.page_index, ex.id) } }}
            onApply={async ({ terms }) => {
              setBusy(true)
              setError('')
              try {
                const res = await mangaApi<{
                  saved: number
                  glossary_tsv: string
                  term_hints: Record<string, MangaTermHint>
                }>(`/api/manga/projects/${project.id}/apply-discovered-terms`, 'POST', { terms })
                setProject((curr) => curr && curr.id === project.id
                  ? { ...curr, glossary_tsv: res.glossary_tsv, term_hints: res.term_hints }
                  : curr)
                setProjectGlossaryDraft(res.glossary_tsv)
                setStatus(`已将 ${res.saved} 条专名加入本册词表并刷新术语提示`)
              } catch (e) { setError((e as Error).message) }
              finally { setBusy(false) }
            }}
            onClose={() => setTermDiscoveryOpen(false)}
          />
        </StudioSheet>}

        {searchReplaceOpen && <StudioSheet title="全册查找与批量替换" wide onClose={() => setSearchReplaceOpen(false)}>
          <MangaSearchReplace
            pages={project.pages}
            busy={busy}
            onJump={(targetPage, regionId) => { setSearchReplaceOpen(false); jumpToPage(targetPage, regionId) }}
            onApply={batchReplaceRegions}
            onClose={() => setSearchReplaceOpen(false)}
          />
        </StudioSheet>}

        {projectGlossaryOpen && <StudioSheet title="漫画工程词表" compact onClose={() => setProjectGlossaryOpen(false)}>
          <section className="series-glossary" aria-label="漫画工程词表">
            <h2>本册词表与通用术语库联动</h2>
            <p className="episode-editor-note">绑定或编辑词表后，选中气泡时将自动高亮命中术语并提供一键修正日文建议。</p>
            {sharedGlossaries.length > 0 && <div className="manga-field studio-field-group" style={{ marginTop: 8 }}>
              <span className="studio-field-label">合并通用术语库（可选，已有自定义词条优先）</span>
              <StudioSelect
                ariaLabel="合并通用术语库"
                value={projectGlossaryPick}
                options={[
                  { value: '', label: '不合并额外通用术语库' },
                  ...sharedGlossaries.map((g) => ({ value: g.id, label: `${g.name}（${g.count} 条）` })),
                ]}
                onChange={(val) => setProjectGlossaryPick(val)}
              />
            </div>}
            <label className="manga-field" style={{ marginTop: 8 }}>
              <span>工程词表 TSV（每行：日文[Tab]简中[Tab]别名1|别名2）</span>
              <textarea rows={4} value={projectGlossaryDraft} placeholder={'例：僕くん\t小弟弟\n憑依\t附身\t紗依|刷依'}
                onChange={(e) => setProjectGlossaryDraft(e.target.value)}/>
            </label>
            <div className="episode-editor-actions">
              <button type="button" className="mini" onClick={() => setProjectGlossaryOpen(false)}>收起</button>
              <button type="button" className="primary" disabled={busy} onClick={() => void saveProjectGlossary()}>保存并刷新术语提示</button>
            </div>
          </section>
        </StudioSheet>}

        {styleDraft && currentPage && <StudioSheet title="整册嵌字样式" wide onClose={() => setStyleDraft(undefined)}>
          <MangaStylePanel style={styleDraft}
            typefaces={library.typefaces ?? []} recommended={library.recommended_style}
            previewPath={`/api/manga/projects/${project.id}/pages/${currentPage.index}/style-preview${previewRegion ? `?region_id=${encodeURIComponent(previewRegion.id)}` : ''}`}
            previewLabel={previewRegion ? `气泡预览 · ${previewRegion.layout_id || previewRegion.id}` : '本页预览'}
            revision={project.revision} saving={busy} changed={stylePending}
            onChange={setStyleDraft} onClose={() => setStyleDraft(undefined)} onSave={() => void saveStyle()}
          />
        </StudioSheet>}

        <div className="manga-toolbar">
          <div className="manga-pager">
            <button className="secondary" type="button" disabled={pageIndex <= 1} onClick={() => jumpToPage(pageIndex - 1)} aria-label="上一页"><ChevronLeft size={16}/></button>
            <StudioSelect
              ariaLabel="切换页码"
              value={String(pageIndex)}
              options={project.pages.map((p) => {
                const pageReview = project.review_queue.items.filter((i) => i.page_index === p.index).length
                const pageDone = p.regions.filter((r) => r.reviewed).length
                return {
                  value: String(p.index),
                  label: `第 ${p.index} / ${project.pages.length} 页 · ${p.file}（确认 ${pageDone}/${p.regions.length}${pageReview ? ` · 待复核 ${pageReview}` : ''}）`,
                }
              })}
              onChange={(val) => jumpToPage(Number(val))}
            />
            <button className="secondary" type="button" disabled={pageIndex >= project.pages.length} onClick={() => jumpToPage(pageIndex + 1)} aria-label="下一页"><ChevronRight size={16}/></button>
          </div>
          <div className="manga-view-controls">
            <div className="manga-seg" role="group" aria-label="左栏视图">
              <button type="button" className={leftPane === 'original' ? 'on' : ''} onClick={() => setLeftPane('original')}>日文原图</button>
              <button type="button" className={leftPane === 'reference' ? 'on' : ''} disabled={Boolean(drawing) || !currentPage?.has_reference} onClick={() => setLeftPane('reference')}>中文参考</button>
            </div>
            <div className="manga-seg" role="group" aria-label="右栏视图">
              <button type="button" className={rightPane === 'translated' ? 'on' : ''} onClick={() => setRightPane('translated')}>汉化结果</button>
              <button type="button" className={rightPane === 'clean' ? 'on' : ''} onClick={() => setRightPane('clean')}>清字图</button>
            </div>
            <button type="button" className={`tag ${showBoxes ? 'active' : ''}`} onClick={() => setShowBoxes((v) => !v)}>
              {showBoxes ? <Eye size={14}/> : <EyeOff size={14}/>} {showBoxes ? '隐藏气泡框' : '显示气泡框'}
            </button>
            {project.pages.length > 1 && <button type="button" className={`tag ${showThumbs ? 'active' : ''}`}
              aria-pressed={showThumbs} onClick={() => setShowThumbs((v) => !v)}>
              <LayoutGrid size={14}/> 缩略图
            </button>}
            <button type="button" className="secondary" disabled={busy || loading || Boolean(drawing || styleDraft)} onClick={() => beginDrawing('add')}>
              <Plus size={15}/> 补框
            </button>
          </div>
        </div>

        {showThumbs && project.pages.length > 1 && <div className="manga-thumb-strip" role="navigation" aria-label="页码缩略图导航">
          {project.pages.map((p) => {
            const pBlocked = p.regions.some((r) => blockedMap.has(r.id))
            const pReview = p.regions.some((r) => reviewIds.has(r.id))
            const pDone = p.regions.length > 0 && p.regions.every((r) => r.reviewed)
            const active = p.index === pageIndex
            const thumbSrc = `/api/manga/projects/${project.id}/pages/${p.index}/thumb?kind=${rightPane}&v=${encodeURIComponent(imgVersion)}`
            return <button
              key={p.index}
              type="button"
              className={`manga-thumb ${active ? 'active' : ''}`}
              aria-current={active ? 'page' : undefined}
              title={`第 ${p.index} 页 · ${p.file}`}
              onClick={() => jumpToPage(p.index)}
            >
              <img src={thumbSrc} alt={`第 ${p.index} 页缩略图`} loading="lazy" draggable={false}/>
              <span className="manga-thumb-meta">
                <strong>P{p.index}</strong>
                {pBlocked ? <span className="manga-thumb-dot err" title="含拦截框"/>
                  : pReview ? <span className="manga-thumb-dot warn" title="含待复核"/>
                  : pDone ? <span className="manga-thumb-dot ok" title="本页已确认"/> : null}
              </span>
            </button>
          })}
        </div>}

        {drawing && <div className="manga-draw-tools" role="group" aria-label="画框工具">
          <span role="status">{drawing.action === 'split' ? '按阅读顺序在原图上拖出两个文字框' : '在原图上拖出文字框'}（{drawing.boxes.length}/{neededBoxes}）</span>
          <div className="studio-inline-select">
            <span>字色</span>
            <StudioSelect
              ariaLabel="画框字色"
              value={drawing.ink}
              disabled={busy}
              options={[
                { value: 'dark', label: '深色字' },
                { value: 'light', label: '浅色描边' },
              ]}
              onChange={(val) => setDrawing({ ...drawing, ink: val as Drawing['ink'] })}
            />
          </div>
          <button type="button" className="mini" disabled={busy || !drawing.boxes.length}
            onClick={() => setDrawing({ ...drawing, boxes: drawing.boxes.slice(0, -1) })}>撤回上一框</button>
          <button type="button" className="mini" disabled={busy} onClick={() => setDrawing(null)}>取消画框</button>
          <button type="button" className="primary" disabled={busy || drawing.boxes.length !== neededBoxes}
            onClick={() => void saveLayout(drawing)}>保存文字框</button>
        </div>}

        {maskEditorOpen && selectedRegion && currentPage && <MangaMaskEditor
          key={`mask-edit-${currentPage.index}-${selectedRegion.id}-${renderTick}`}
          originalSrc={`/api/manga/projects/${project.id}/pages/${currentPage.index}/image/original?v=${renderTick}`}
          maskSrc={`/api/manga/projects/${project.id}/pages/${currentPage.index}/regions/${selectedRegion.id}/mask?v=${renderTick}`}
          box={selectedRegion.box}
          regionLabel={selectedRegion.layout_id || selectedRegion.id}
          busy={busy}
          onSave={saveMaskStrokes}
          onClose={() => setMaskEditorOpen(false)}
        />}

        <div className="manga-workgrid">
          <section className={drawing ? 'manga-compare drawing' : 'manga-compare'} aria-label="漫画并排对照">
            {renderPageCanvas(leftPane, leftPane === 'reference' ? '中文参考版' : '日文原图')}
            {!drawing && renderPageCanvas(rightPane, rightPane === 'clean' ? '清字图' : '汉化嵌字')}
          </section>

          <section className="inspector manga-inspector" aria-label="气泡逐框校对">
            <div className="panel-head">
              <h2><FileText size={16}/> 气泡校对</h2>
              <div className="manga-jump-actions">
                <button type="button" className="mini" aria-expanded={shortcutsOpen} onClick={() => setShortcutsOpen((v) => !v)}><Keyboard size={12}/> 快捷键</button>
                <button type="button" className="mini" disabled={!project.review_queue.items.length} onClick={() => jumpNext('review')}>下个待复核</button>
                <button type="button" className="mini" disabled={(summary?.unreviewed_count ?? 0) === 0} onClick={() => jumpNext('unreviewed')}>下个未确认</button>
                <button type="button" className="mini" disabled={busy || cleanConfirmableCount === 0}
                  title="仅批量确认本页已嵌字且无任何告警的气泡，待复核与拦截框保持不变"
                  onClick={() => void confirmCleanPage()}>确认无告警框（{cleanConfirmableCount}）</button>
              </div>
            </div>
            {shortcutsOpen && <div className="shortcut-bar" role="note">
              <span><kbd>Ctrl+S</kbd> 保存并重渲染</span>
              <span><kbd>Ctrl+Enter</kbd> 确认并跳下个待复核</span>
              <span><kbd>Alt+N</kbd>/<kbd>P</kbd> 上下待复核</span>
              <span><kbd>[</kbd>/<kbd>]</kbd> 翻页</span>
            </div>}
            <div className="inspector-body">
              <div className="tabs" role="group" aria-label="气泡筛选">
                <button type="button" className={filter === 'all' ? 'on' : ''} onClick={() => setFilter('all')}>本页全部<span>{currentPage?.regions.length ?? 0}</span></button>
                <button type="button" className={filter === 'review' ? 'on' : ''} onClick={() => setFilter('review')}>全册待复核<span>{project.review_queue.items.length}</span></button>
                <button type="button" className={filter === 'unreviewed' ? 'on' : ''} onClick={() => setFilter('unreviewed')}>本页未确认<span>{currentPage?.regions.filter((r) => !r.reviewed).length ?? 0}</span></button>
                <button type="button" className={filter === 'reviewed' ? 'on' : ''} onClick={() => setFilter('reviewed')}>已确认<span>{currentPage?.regions.filter((r) => r.reviewed).length ?? 0}</span></button>
              </div>

              <div className="cue-list manga-region-list">
                {filter === 'review' ? (project.review_queue.items.length ? project.review_queue.items.map((item) => <button
                  key={`${item.page_index}-${item.id || item.layout_id}`}
                  type="button"
                  className={`cue ${item.page_index === pageIndex && item.id === selectedRegion?.id ? 'current' : ''}`}
                  onClick={() => jumpToPage(item.page_index, item.id || undefined)}
                >
                  <span className="cue-time">P{item.page_index} {item.layout_id || item.id}<Flag size={12}/></span>
                  <span className="cue-text">
                    <span lang="ja">{item.ja || '（空文本）'}</span>
                    <strong>{item.zh || item.reason}</strong>
                    <small className="manga-reason">{item.reason}</small>
                  </span>
                </button>) : <div className="list-empty">全册待复核清单已清空</div>) : (
                  visibleRegions.length ? visibleRegions.map((region) => <button
                    key={region.id}
                    type="button"
                    className={`cue ${region.id === selectedRegion?.id ? 'current' : ''}`}
                    onClick={() => selectRegion(region)}
                  >
                    <span className="cue-time">
                      {region.layout_id || `#${(currentPage?.regions.indexOf(region) ?? -1) + 1}`}
                      {region.reviewed ? <CheckCircle2 size={12} className="manga-ok-icon" aria-label="已确认"/>
                        : reviewIds.has(region.id) ? <Flag size={12} aria-label="待复核"/> : null}
                    </span>
                    <span className="cue-text">
                      <span lang="ja">{region.ja || '（未识别日文）'}</span>
                      <strong>{region.enabled && !blockedMap.has(region.id) ? (region.zh || '（空译文）') : `（留原图）${region.zh || ''}`}</strong>
                    </span>
                  </button>) : <div className="list-empty">当前筛选条件下暂无气泡</div>
                )}
              </div>

              {selectedRegion && <fieldset className="manga-editor" disabled={busy || loading || Boolean(drawing || styleDraft)} aria-label="编辑选中气泡">
                <div className="manga-editor-head">
                  <strong>{selectedRegion.layout_id || selectedRegion.id}</strong>
                  <span className="manga-pill">{selectedRegion.manual_mask ? '手动画框' : `OCR ${selectedRegion.confidence} 分`}</span>
                  {selectedRegion.reviewed && !blockedMap.has(selectedRegion.id)
                    ? <span className="manga-pill ok"><Check size={12}/> 已人工确认</span>
                    : reviewIds.has(selectedRegion.id)
                      ? <span className="manga-pill warn"><Flag size={12}/> 待复核</span>
                      : <span className="manga-pill">未人工确认</span>}
                </div>
                <div className="manga-region-tools" role="group" aria-label="文字框操作">
                  <button type="button" className="mini" title="对当前文字框执行单框 Tesseract OCR 并本地翻译"
                    onClick={() => void recognizeRegion({ ocr: true, translate: true, provider: 'local' })}>
                    <ScanText size={12}/> 识别此框
                  </button>
                  <button type="button" className="mini" disabled={!draftJa.trim()}
                    title="使用本地 HY-MT 模型与工程词表重译当前日文"
                    onClick={() => void recognizeRegion({ ocr: false, translate: true, provider: 'local' })}>
                    <RefreshCw size={12}/> 本地重译
                  </button>
                  {cloudTranslationReady && <button type="button" className="mini" disabled={!draftJa.trim()}
                    title={`使用在线模型（${cloudModel || 'API'}）带相邻气泡语境重译此框`}
                    onClick={() => void recognizeRegion({ ocr: false, translate: true, provider: 'cloud' })}>
                    <Sparkles size={12}/> API 重译
                  </button>}
                  <button type="button" className="mini" onClick={() => beginDrawing('redraw')}>重画框</button>
                  <button type="button" className="mini" onClick={() => beginDrawing('split')}>拆成两框</button>
                  <button type="button" className="mini" aria-pressed={showMask} onClick={() => { setLeftPane('original'); setShowMask(!showMask) }}>
                    {showMask ? '隐藏清字范围' : '显示清字范围'}
                  </button>
                  <button type="button" className="mini" aria-expanded={maskEditorOpen}
                    title="使用补擦画笔与保留橡皮微调当前气泡清字掩码"
                    onClick={() => setMaskEditorOpen((v) => !v)}>
                    <Paintbrush size={12}/> 精修清字掩码
                  </button>
                  <div className="studio-inline-select">
                    <span>阅读顺序</span>
                    <StudioSelect
                      ariaLabel="阅读顺序"
                      value={String(selectedIndex + 1)}
                      options={(currentPage?.regions ?? []).map((_, idx) => ({ value: String(idx + 1), label: String(idx + 1) }))}
                      onChange={(val) => void saveLayout({ action: 'move', region_id: selectedRegion.id, position: Number(val) })}
                    />
                  </div>
                  <button type="button" className="mini danger-btn" onClick={async () => {
                    const ok = await studioConfirm({
                      title: '删除文字框',
                      message: `确定删除文字框 ${selectedRegion.layout_id || selectedRegion.id} 并恢复该处原图吗？`,
                      confirmLabel: '确认删除',
                      danger: true,
                    })
                    if (ok) void saveLayout({ action: 'delete', region_id: selectedRegion.id })
                  }}>删除误框</button>
                </div>
                {blockedMap.has(selectedRegion.id) && <p className="form-error">{blockedMap.get(selectedRegion.id)}</p>}
                {draftPending && <small role="status">有未保存的修改</small>}
                <div className="manga-provenance">
                  <span>{selectedRegion.split_from ? '拆分前 OCR' : '原始 OCR'}：{(selectedRegion.ja_primary_ocr ?? selectedRegion.ja_initial ?? selectedRegion.ja_ocr ?? selectedRegion.ja) || '—'}</span>
                  {selectedRegion.ja_recheck && selectedRegion.ja_recheck !== selectedRegion.ja_primary_ocr && (
                    <span>二次识别：{selectedRegion.ja_recheck}</span>
                  )}
                  {selectedRegion.ja_raw_ocr && <span>清洗前：{selectedRegion.ja_raw_ocr}</span>}
                  {selectedRegion.zh_initial && selectedRegion.zh_initial !== selectedRegion.zh && (
                    <span>初译：{selectedRegion.zh_initial}</span>
                  )}
                  {(selectedRegion.initial_needs_review || selectedRegion.needs_review) && (
                    <span>初始提示：{selectedRegion.initial_needs_review || selectedRegion.needs_review}</span>
                  )}
                </div>
                <label className="manga-field">
                  <span>日文原文（修改时保留原始 OCR 记录）</span>
                  <textarea rows={2} lang="ja" value={draftJa} onChange={(e) => setDraftJa(e.target.value)}/>
                </label>
                {selectedTermHint && <div className="cue-term-hints" aria-label="词表术语提示">
                  <dl>{selectedTermHint.terms.map((term) => <div key={term.ja}><dt lang="ja">{term.ja}</dt><dd>{term.zh}</dd></div>)}</dl>
                  {selectedTermHint.suggested && <button type="button" className="mini" disabled={busy}
                    onClick={() => setDraftJa(selectedTermHint.suggested)}>采用词表日文</button>}
                </div>}
                <label className="manga-field">
                  <span>简体中文译文</span>
                  <textarea rows={3} value={draftZh} onChange={(e) => setDraftZh(e.target.value)}/>
                </label>
                <div className="manga-field-row">
                  <div className="manga-field studio-field-group">
                    <span className="studio-field-label">排版方向</span>
                    <StudioSelect
                      ariaLabel="排版方向"
                      value={draftDir}
                      options={[
                        { value: 'vertical', label: '竖排' },
                        { value: 'horizontal', label: '横排' },
                      ]}
                      onChange={(val) => setDraftDir(val as 'vertical' | 'horizontal')}
                    />
                  </div>
                  <div className="manga-field studio-field-group">
                    <span className="studio-field-label">单框样式（拟声词/旁白）</span>
                    <StudioSelect
                      ariaLabel="单框样式"
                      value={draftStylePreset}
                      options={[
                        { value: '', label: '跟随整册样式' },
                        ...(library.region_style_presets ?? [
                          { id: 'sfx_impact', label: '拟声词 · 黑字粗白边' },
                          { id: 'sfx_outline', label: '拟声词 · 白字粗黑边' },
                          { id: 'sfx_accent', label: '拟声词 · 醒目绛红' },
                          { id: 'narration_invert', label: '旁白 · 暗底白字' },
                        ]).map((preset) => ({ value: preset.id, label: preset.label })),
                      ]}
                      onChange={(val) => setDraftStylePreset(val)}
                    />
                  </div>
                </div>
                <ScrubSlider
                  label="单框字号倍率"
                  value={Math.round(draftFontScale * 100)}
                  min={60}
                  max={160}
                  step={5}
                  defaultValue={100}
                  unit="%"
                  disabled={busy}
                  onChange={(pct) => setDraftFontScale(pct / 100)}
                />
                <label className="manga-field">
                  <span>校对备注</span>
                  <input type="text" value={draftNote} placeholder="可选备注" onChange={(e) => setDraftNote(e.target.value)}/>
                </label>
                <div className="manga-checks">
                  <StudioSwitch label="启用清字与嵌字" checked={draftEnabled} disabled={busy} onChange={setDraftEnabled}/>
                  <StudioSwitch label="已人工确认完成" checked={draftReviewed} disabled={busy} onChange={setDraftReviewed}/>
                </div>
                <div className="manga-editor-actions">
                  <button type="button" className="secondary" disabled={busy} onClick={() => void saveRegion()}>
                    <Save size={15}/> 保存并重渲染本页
                  </button>
                  <button type="button" className="secondary" disabled={busy} onClick={() => void saveRegion(true)}>
                    <Check size={15}/> 保存并标记已完成
                  </button>
                  <button type="button" className="primary" disabled={busy} title="Ctrl+Enter" onClick={() => void saveRegion(true, true)}>
                    <Check size={15}/> 确认并跳下一条
                  </button>
                </div>
              </fieldset>}
            </div>
          </section>
        </div>
      </>}
    </main>

    <dialog ref={importDialog} className="manga-dialog">
      <form onSubmit={(e) => void startImport(e)}>
        <div className="dialog-title">
          <h2>导入漫画 PDF</h2>
          <button type="button" className="icon" aria-label="关闭导入窗口" onClick={() => importDialog.current?.close()}><X size={18}/></button>
        </div>
        <div className="manga-dialog-body">
          <div className="manga-field">
            <span>日文原版 PDF（必填）</span>
            <div className="manga-upload-row">
              <StudioSelect
                ariaLabel="日文原版 PDF"
                value={jaPdf}
                placeholder="选择本地漫画目录中的 PDF…"
                options={[
                  { value: '', label: '选择本地漫画目录中的 PDF…' },
                  ...library.pdfs.map((p) => ({
                    value: p.id,
                    label: `${p.name}（${p.pages ? `${p.pages} 页 · ` : ''}${formatSize(p.size)}）`,
                  })),
                ]}
                onChange={(val) => {
                  setJaPdf(val)
                  const chosen = library.pdfs.find((p) => p.id === val)
                  if (chosen?.pages) setEndPage(chosen.pages)
                }}
              />
              <label className="secondary manga-upload-btn">
                <Upload size={14}/> {uploading === 'ja' ? '上传中…' : '上传 PDF'}
                <input type="file" accept="application/pdf,.pdf" hidden disabled={uploading !== null} onChange={(e) => void uploadPdf('ja', e)}/>
              </label>
            </div>
          </div>

          <div className="manga-field">
            <span>中文对照 PDF（可选，用于辅助气泡定位与并排对照）</span>
            <div className="manga-upload-row">
              <StudioSelect
                ariaLabel="中文对照 PDF"
                value={zhPdf}
                options={[
                  { value: '', label: '不使用中文对照 PDF' },
                  ...library.pdfs.filter((p) => p.id !== jaPdf).map((p) => ({
                    value: p.id,
                    label: `${p.name}（${p.pages ? `${p.pages} 页 · ` : ''}${formatSize(p.size)}）`,
                  })),
                ]}
                onChange={(val) => setZhPdf(val)}
              />
              <label className="secondary manga-upload-btn">
                <Upload size={14}/> {uploading === 'zh' ? '上传中…' : '上传对照'}
                <input type="file" accept="application/pdf,.pdf" hidden disabled={uploading !== null} onChange={(e) => void uploadPdf('zh', e)}/>
              </label>
            </div>
          </div>

          <div className="form-row">
            <label className="manga-field">
              <span>工程名称（可选）</span>
              <input type="text" value={projectName} placeholder={selectedJaPdf ? selectedJaPdf.name.replace(/\.pdf$/i, '') : '默认沿用文件名'} onChange={(e) => setProjectName(e.target.value)}/>
            </label>
            <div className="manga-field studio-field-group">
              <span className="studio-field-label">默认文字方向</span>
              <StudioSelect
                ariaLabel="默认文字方向"
                value={importDir}
                options={[
                  { value: 'auto', label: '自动识别（推荐）' },
                  { value: 'vertical', label: '全部竖排' },
                  { value: 'horizontal', label: '全部横排' },
                ]}
                onChange={(val) => setImportDir(val as 'auto' | 'vertical' | 'horizontal')}
              />
            </div>
          </div>

          <div className="form-row">
            <label className="manga-field">
              <span>起始页（跳过横版封面可填 2）</span>
              <input type="number" min={1} max={selectedJaPdf?.pages ?? 500} value={startPage} onChange={(e) => setStartPage(Math.max(1, Number(e.target.value) || 1))}/>
            </label>
            <label className="manga-field">
              <span>结束页（留空为末页）</span>
              <input type="number" min={startPage} max={selectedJaPdf?.pages ?? 500} value={endPage} onChange={(e) => setEndPage(e.target.value ? Number(e.target.value) : '')}/>
            </label>
          </div>

          {sharedGlossaries.length > 0 && <div className="manga-field studio-field-group">
            <span className="studio-field-label">从通用术语库载入（可选，与下方自定义词条自动合并）</span>
            <StudioSelect
              ariaLabel="从通用术语库载入"
              value={importGlossaryId}
              options={[
                { value: '', label: '不使用通用术语库' },
                ...sharedGlossaries.map((g) => ({ value: g.id, label: `${g.name}（${g.count} 条）` })),
              ]}
              onChange={(val) => setImportGlossaryId(val)}
            />
          </div>}
          <label className="manga-field">
            <span>作品词表 TSV（可选，每行「日文[Tab]简中[Tab]别名1|别名2」）</span>
            <textarea rows={3} value={glossaryText} placeholder={'例：僕くん\t小弟弟\n憑依\t附身\t紗依|刷依'} onChange={(e) => setGlossaryText(e.target.value)}/>
          </label>
          {!library.ready && <p className="fineprint">提示：请确认本地翻译模型（HY-MT）和 OCR 数据（jpn / jpn_vert）已安装就绪。</p>}
          {formError && <p className="form-error">{formError}</p>}
        </div>
        <div className="dialog-actions">
          <button type="button" className="secondary" onClick={() => importDialog.current?.close()}>取消</button>
          <button type="submit" className="primary" disabled={busy || uploading !== null || !jaPdf}>开始导入并出稿</button>
        </div>
      </form>
    </dialog>
  </div>
}
