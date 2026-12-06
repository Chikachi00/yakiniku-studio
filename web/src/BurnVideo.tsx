import { useEffect, useState } from 'react'
import { Download, Film, Play, Type } from 'lucide-react'
import type { CaptionLayout } from './CaptionSettings'
import { StudioSelect } from './components/StudioSelect'
import { mediaUrl } from './engineConfig'
import { checkedRequest as checked, jsonRequest as json } from './http'

type BurnSettings = {
  scope: 'clip' | 'full'
  start_ms: number
  end_ms: number
  captions: 'layout' | 'bilingual' | 'zh' | 'ja'
  crf: number
}

type BurnJob = {
  id: string
  state: 'running' | 'done' | 'error'
  scope?: 'clip' | 'full'
  width?: number
  height?: number
  duration_ms?: number
  has_ass?: boolean
  progress_pct?: number
  eta_seconds?: number | null
  error?: string
}

type Props = {
  projectId: string
  start: number
  end: number
  clock: number
  layout: CaptionLayout
  format: (ms: number, fractions?: boolean) => string
  onChangeLayout: (layout: CaptionLayout) => void
  saveSubtitles: () => Promise<boolean>
  saveLayout: () => Promise<boolean>
  openCaptionSettings: () => void
  previewRange: (start: number, end: number) => void
}

const MAX_CLIP_MS = 180_000
const MAX_FULL_MS = 7_200_000

export function BurnVideo({
  projectId, start, end, clock, layout, format,
  onChangeLayout, saveSubtitles, saveLayout, openCaptionSettings, previewRange,
}: Props) {
  const base = `/api/projects/${projectId}/burn-video`
  const [settings, setSettings] = useState<BurnSettings>()
  const [saved, setSaved] = useState<BurnSettings>()
  const [job, setJob] = useState<BurnJob | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [status, setStatus] = useState('')
  const [reload, setReload] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    const load = async () => {
      try {
        const data = await (await checked(base, { signal: controller.signal })).json() as
          { settings: BurnSettings; job: BurnJob | null }
        if (controller.signal.aborted) return
        setSettings(data.settings)
        setSaved(data.settings)
        setJob(data.job)
      } catch (e) { if (!controller.signal.aborted) setError((e as Error).message) }
    }
    void load()
    return () => controller.abort()
  }, [base, reload])

  useEffect(() => {
    if (job?.state !== 'running') return
    const controller = new AbortController()
    let timer = 0
    async function poll() {
      try {
        const next = await (await checked(base + '/status', { signal: controller.signal })).json() as BurnJob | null
        if (controller.signal.aborted) return
        setJob(next)
        if (next?.state === 'done') setStatus('硬压成品已生成')
      } catch {
        if (!controller.signal.aborted) timer = window.setTimeout(poll, 1500)
      }
    }
    timer = window.setTimeout(poll, 750)
    return () => {
      controller.abort()
      window.clearTimeout(timer)
    }
  }, [base, job])

  async function action(work: () => Promise<void>) {
    setBusy(true)
    setError('')
    setStatus('')
    try { await work() }
    catch (e) { setError((e as Error).message) }
    finally { setBusy(false) }
  }

  function change(patch: Partial<BurnSettings>) {
    setStatus('')
    setSettings((value) => value && { ...value, ...patch })
  }

  function toggleLayer(id: string) {
    if (settings && settings.captions !== 'layout') {
      change({ captions: 'layout' })
    }
    onChangeLayout({
      ...layout,
      layers: layout.layers.map((layer) => layer.id === id ? { ...layer, enabled: !layer.enabled } : layer),
    })
  }

  if (!settings) {
    return <section className="share-video burn-video" aria-label="硬压成品视频">
      <p className="share-placeholder" role="status">{error || '正在打开硬压视频设置'}</p>
      {error && <button type="button" className="mini" onClick={() => { setError(''); setReload((v) => v + 1) }}>重新加载</button>}
    </section>
  }

  const effectiveStart = settings.scope === 'full' ? start : settings.start_ms
  const effectiveEnd = settings.scope === 'full' ? end : settings.end_ms
  const length = effectiveEnd - effectiveStart
  const rangeValid = settings.scope === 'full'
    ? length >= 1000 && length <= MAX_FULL_MS
    : start <= settings.start_ms && settings.end_ms <= end && length >= 1000 && length <= MAX_CLIP_MS
  const running = job?.state === 'running'
  const lock = busy || running
  const dirty = settings !== saved
  const clockInProject = Number.isFinite(clock) && start <= clock && clock <= end
  const seconds = (ms: number) => Number.isFinite(ms) ? ms / 1000 : ''
  const result = job?.state === 'done' ? `${base}/results/${job.id}` : ''
  const activeSummary = layout.layers.filter((layer) => layer.enabled)
    .map((layer) => `${layer.name}（${layer.font} ${layer.size}px）`).join(' · ')
  const resultLabel = job?.scope === 'full' ? '全片硬压 MP4' : '片段硬压 MP4'
  const progressText = running
    ? `正在硬压 ${job?.progress_pct ?? 0}%${typeof job?.eta_seconds === 'number' && job.eta_seconds > 0 ? ` · 预计剩余 ${job.eta_seconds} 秒` : ''}`
    : ''

  async function downloadSoftsub(container: 'mkv' | 'mp4') {
    if (!settings) return
    await action(async () => {
      if (!await saveSubtitles()) return
      if (!await saveLayout()) return
      const response = await checked(base + '/softsub', json('POST', { settings, container }))
      const url = URL.createObjectURL(await response.blob())
      const link = document.createElement('a')
      link.href = url
      link.download = `${projectId}-softsub.${container}`
      link.click()
      window.setTimeout(() => URL.revokeObjectURL(url), 1000)
      setStatus(`已秒封软字幕 ${container.toUpperCase()}（零重编码）`)
    })
  }

  return <section className="share-video burn-video" aria-label="硬压成品视频">
    <div className="share-preview">
      <div className="share-frame">
        {result ? <video key={job?.id} src={mediaUrl(result + '/video.mp4')} controls playsInline preload="metadata" aria-label="硬压成品预览"/>
          : <div className="burn-empty">
            <Film size={28}/>
            <p>{running ? progressText : '设置范围与字幕轨道后，点击右侧按钮一键硬压成品 MP4 或秒封软字幕'}</p>
            {running && <progress className="encode-progress" value={job?.progress_pct ?? 0} max={100} aria-label="硬压进度"/>}
          </div>}
      </div>
      {result && <div className="share-downloads">
        {job?.width && job?.height && <span className="burn-meta">{job.width}×{job.height}{job.duration_ms ? ` · ${format(job.duration_ms, true)}` : ''}</span>}
        <a className="secondary" href={mediaUrl(result + '/video.mp4?download=true')} download><Download size={15}/> 下载{resultLabel}</a>
        {job?.has_ass && <a className="secondary" href={mediaUrl(result + '/ja-zh.ass?download=true')} download>下载样式 ASS</a>}
      </div>}
    </div>
    <div className="share-settings">
      <fieldset disabled={lock}>
        <div className="share-scope" role="group" aria-label="硬压范围">
          <button type="button" className={settings.scope === 'clip' ? 'tag active' : 'tag'} aria-pressed={settings.scope === 'clip'}
            onClick={() => change({ scope: 'clip' })}>片段试压（1–180 秒）</button>
          <button type="button" className={settings.scope === 'full' ? 'tag active' : 'tag'} aria-pressed={settings.scope === 'full'}
            onClick={() => change({ scope: 'full' })}>全片压制</button>
        </div>
        {settings.scope === 'clip' ? <>
          <div className="share-times">
            <div>
              <label>起点（秒）<input type="number" min={start / 1000} max={end / 1000} step=".001"
                value={seconds(settings.start_ms)} onChange={(event) => change({ start_ms: Math.round(event.target.valueAsNumber * 1000) })}/></label>
              <button type="button" className="mini" disabled={!clockInProject} onClick={() => change({ start_ms: clock })}>用当前播放头</button>
            </div>
            <div>
              <label>终点（秒）<input type="number" min={start / 1000} max={end / 1000} step=".001"
                value={seconds(settings.end_ms)} onChange={(event) => change({ end_ms: Math.round(event.target.valueAsNumber * 1000) })}/></label>
              <button type="button" className="mini" disabled={!clockInProject} onClick={() => change({ end_ms: clock })}>用当前播放头</button>
            </div>
          </div>
          <p className="share-duration">{rangeValid ? `试压片段 ${format(length, true)}` : '片段范围需位于工程区间内，长度为 1–180 秒。'}</p>
        </> : <p className="share-duration">{rangeValid
          ? `全片范围 ${format(start, true)} – ${format(end, true)}（共 ${format(length, true)}）`
          : '全片压制支持 1 秒至 2 小时的视频工程。'}</p>}

        <div className="share-caption-options">
          <div className="studio-field-group">
            <span className="studio-field-label">字幕轨道</span>
            <StudioSelect
              ariaLabel="硬压字幕轨道"
              value={settings.captions}
              disabled={lock}
              options={[
                { value: 'layout', label: '跟随字幕样式' },
                { value: 'bilingual', label: '中日双语' },
                { value: 'zh', label: '仅简中' },
                { value: 'ja', label: '仅日文' },
              ]}
              onChange={(value) => change({ captions: value as BurnSettings['captions'] })}
            />
          </div>
          <div className="studio-field-group">
            <span className="studio-field-label">压制画质</span>
            <StudioSelect
              ariaLabel="压制画质"
              value={String(settings.crf)}
              disabled={lock}
              options={[
                { value: '18', label: '高画质（CRF 18）' },
                { value: '20', label: '均衡推荐（CRF 20）' },
                { value: '23', label: '轻量快速（CRF 23）' },
              ]}
              onChange={(value) => change({ crf: Number(value) })}
            />
          </div>
        </div>

        <div className="share-style-bar">
          <div className="share-style-head">
            <span>共用字幕样式与位置</span>
            <button type="button" className="mini" onClick={openCaptionSettings}><Type size={13}/>调整字体与位置</button>
          </div>
          <div className="share-layer-chips" role="group" aria-label="字幕层开关">
            {layout.layers.map((layer) => <button key={layer.id} type="button"
              className={layer.enabled ? 'tag active' : 'tag'} aria-pressed={layer.enabled}
              onClick={() => toggleLayer(layer.id)}>{layer.name}</button>)}
          </div>
          <p className="share-duration">{activeSummary || '当前未启用任何字幕层。'}</p>
        </div>
      </fieldset>
      <div className="share-actions">
        <button type="button" className="secondary" disabled={!rangeValid} onClick={() => previewRange(effectiveStart, effectiveEnd)}>
          <Play size={14}/>{settings.scope === 'full' ? '预览全片' : '预览片段'}
        </button>
        <button type="button" className="secondary" disabled={lock || !rangeValid || !dirty} onClick={() => void action(async () => {
          await checked(base, json('PUT', settings))
          setSaved(settings)
          setStatus('设置已保存')
        })}>保存设置</button>
        <button type="button" className="secondary" disabled={lock || !rangeValid}
          title="不重编码视频画质，秒级封装带完整样式的 ASS 软字幕 MKV"
          onClick={() => void downloadSoftsub('mkv')}>秒封 MKV（样式 ASS）</button>
        <button type="button" className="secondary" disabled={lock || !rangeValid}
          title="不重编码视频画质，秒级封装通用软字幕 MP4（mov_text）"
          onClick={() => void downloadSoftsub('mp4')}>秒封 MP4（软字幕）</button>
        <button type="button" className="primary" disabled={lock || !rangeValid} onClick={() => void action(async () => {
          if (!await saveSubtitles()) return
          if (!await saveLayout()) return
          const next = await (await checked(base + '/render', json('POST', settings))).json() as BurnJob
          setJob(next)
          setSaved(settings)
        })}>{running ? (progressText || '正在硬压...') : settings.scope === 'full' ? '硬压全片 MP4' : '硬压片段 MP4'}</button>
      </div>
      {(error || job?.error) && <p className="form-error" role="alert">{error || job?.error}</p>}
      {status && <p className="share-duration" role="status">{status}</p>}
    </div>
  </section>
}
