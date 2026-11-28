import { useEffect, useId, useState } from 'react'
import { Download, Play, Type } from 'lucide-react'
import type { CaptionLayout } from './CaptionSettings'

type Settings = {
  aspect: '16:9' | '9:16'
  scope: 'clip' | 'full'
  start_ms: number; end_ms: number; title: string; credit: string; credit_ms: number
  cover: string | null
  captions: 'layout' | 'bilingual' | 'zh' | 'ja' | 'none'; speakers: boolean
  dynamic_wave?: boolean
  progress_bar?: boolean
}
type Job = {
  id: string; state: 'running' | 'done' | 'error'; has_captions: boolean
  scope?: 'clip' | 'full'; aspect?: '16:9' | '9:16'; duration_ms?: number
  progress_pct?: number; eta_seconds?: number | null; error?: string
}
type Props = {
  projectId: string
  start: number
  end: number
  clock: number
  revision: string
  layout: CaptionLayout
  format: (ms: number, fractions?: boolean) => string
  onChangeLayout: (layout: CaptionLayout) => void
  saveSubtitles: () => Promise<boolean>
  saveLayout: () => Promise<boolean>
  openCaptionSettings: () => void
  listen: (start: number, end: number) => void
}

async function checked(url: string, init?: RequestInit) {
  const response = await fetch(url, init)
  if (!response.ok) {
    const content = await response.json().catch(() => ({}))
    throw new Error(typeof content.detail === 'string' ? content.detail : '操作失败，请检查选段后重试。')
  }
  return response
}

const json = (method: string, body: unknown, signal?: AbortSignal): RequestInit => ({
  method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body), signal,
})

const MAX_CLIP_MS = 180_000
const MAX_FULL_MS = 7_200_000

export function ShareVideo({
  projectId, start, end, clock, revision, layout, format,
  onChangeLayout, saveSubtitles, saveLayout, openCaptionSettings, listen,
}: Props) {
  const base = `/api/projects/${projectId}/share-video`
  const [settings, setSettings] = useState<Settings>()
  const [saved, setSaved] = useState<Settings>()
  const [job, setJob] = useState<Job | null>(null)
  const [at, setAt] = useState(0)
  const [still, setStill] = useState('')
  const [showResult, setShowResult] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [previewError, setPreviewError] = useState('')
  const [status, setStatus] = useState('')
  const [reload, setReload] = useState(0)
  const [seriesMeta, setSeriesMeta] = useState<{ id: string | null; title: string; hasTemplate: boolean }>({
    id: null, title: '', hasTemplate: false,
  })
  const coverControl = useId()

  useEffect(() => {
    const controller = new AbortController()
    const load = async () => {
      try {
        const data = await (await checked(base, { signal: controller.signal })).json() as {
          settings: Settings; job: Job | null
          series_id?: string | null; series_title?: string; has_series_template?: boolean
        }
        if (controller.signal.aborted) return
        setSettings(data.settings)
        setSaved(data.settings)
        setAt(data.settings.scope === 'full' ? start : data.settings.start_ms)
        setJob(data.job)
        setSeriesMeta({
          id: data.series_id ?? null,
          title: data.series_title || '',
          hasTemplate: Boolean(data.has_series_template),
        })
      } catch (e) { if (!controller.signal.aborted) setError((e as Error).message) }
    }
    void load()
    return () => controller.abort()
  }, [base, reload, start])

  const effectiveStart = settings ? (settings.scope === 'full' ? start : settings.start_ms) : start
  const effectiveEnd = settings ? (settings.scope === 'full' ? end : settings.end_ms) : end
  const length = effectiveEnd - effectiveStart
  const creditMsValid = Boolean(settings && Number.isInteger(settings.credit_ms) && settings.credit_ms >= 1000 && settings.credit_ms <= 30000)
  const rangeValid = Boolean(settings && (settings.scope === 'full'
    ? length >= 1000 && length <= MAX_FULL_MS
    : start <= settings.start_ms && settings.end_ms <= end && length >= 1000 && length <= MAX_CLIP_MS))
  const valid = rangeValid && creditMsValid
  const atMs = settings && valid ? Math.max(effectiveStart, Math.min(at, effectiveEnd - 1)) : 0
  const dirty = settings !== saved

  useEffect(() => {
    if (!settings || !valid || showResult) return
    const controller = new AbortController()
    let blobUrl = ''
    setPreviewError('')
    setStill('')
    const timer = window.setTimeout(async () => {
      try {
        const response = await checked(base + '/preview', json('POST', { settings, at_ms: atMs, layout }, controller.signal))
        const blob = await response.blob()
        if (controller.signal.aborted) return
        blobUrl = URL.createObjectURL(blob)
        setStill(blobUrl)
      } catch (e) { if (!controller.signal.aborted) setPreviewError((e as Error).message) }
    }, 180)
    return () => {
      controller.abort()
      window.clearTimeout(timer)
      if (blobUrl) URL.revokeObjectURL(blobUrl)
    }
  }, [base, settings, atMs, valid, revision, showResult, layout])

  useEffect(() => {
    if (job?.state !== 'running') return
    const controller = new AbortController()
    let timer: number
    async function poll() {
      try {
        const next = await (await checked(base + '/status', { signal: controller.signal })).json() as Job | null
        if (controller.signal.aborted) return
        setJob(next)
        if (next?.state === 'done') setShowResult(true)
      } catch {
        if (!controller.signal.aborted) timer = window.setTimeout(poll, 1500)
      }
    }
    timer = window.setTimeout(poll, 650)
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

  function change(patch: Partial<Settings>) {
    setShowResult(false)
    setStatus('')
    setSettings((value) => value && { ...value, ...patch })
  }

  function toggleLayer(id: string) {
    setShowResult(false)
    if (settings && settings.captions !== 'layout') {
      change({ captions: 'layout' })
    }
    onChangeLayout({
      ...layout,
      layers: layout.layers.map((layer) => layer.id === id ? { ...layer, enabled: !layer.enabled } : layer),
    })
  }

  const result = job?.state === 'done' ? `${base}/results/${job.id}` : ''
  if (!settings) return <section className="share-video" aria-label="分享视频">
    <p className="share-placeholder" role="status">{error || '正在打开分享视频设置'}</p>
    {error && <button type="button" className="mini" onClick={() => { setError(''); setReload((value) => value + 1) }}>重新加载</button>}
  </section>

  const running = job?.state === 'running'
  const lock = busy || running
  const clockInProject = Number.isFinite(clock) && start <= clock && clock <= end
  const seconds = (ms: number) => Number.isFinite(ms) ? ms / 1000 : ''
  const activeSummary = layout.layers.filter((layer) => layer.enabled)
    .map((layer) => `${layer.name}（${layer.font} ${layer.size}px）`).join(' · ')
  const resultLabel = `${job?.aspect === '9:16' ? '竖屏' : ''}${job?.scope === 'full' ? '整集 MP4' : '片段 MP4'}`
  const activeAspect = result && showResult ? (job?.aspect ?? settings.aspect) : settings.aspect
  const isVertical = activeAspect === '9:16'
  const progressText = running
    ? `正在导出 ${job?.progress_pct ?? 0}%${typeof job?.eta_seconds === 'number' && job.eta_seconds > 0 ? ` · 预计剩余 ${job.eta_seconds} 秒` : ''}`
    : ''

  return <section className="share-video" aria-label="分享视频">
    <div className="share-preview">
      <div className={isVertical ? 'share-frame vertical' : 'share-frame'}>
        {result && showResult ? <video src={result + '/video.mp4'} controls playsInline preload="metadata" aria-label="成片"/>
          : still && valid ? <img src={still} width={isVertical ? 1080 : 1280} height={isVertical ? 1920 : 720} alt="封面与字幕预览"/>
          : <p className="share-placeholder" role="status">{!valid ? '请设置有效的导出范围与参数' : previewError || '正在生成预览'}</p>}
      </div>
      <div className="share-scrub">
        <input type="range" min={valid ? effectiveStart : 0} max={valid ? effectiveEnd - 1 : 1}
          step={50} value={atMs} aria-label="预览时间" aria-valuetext={format(atMs, true)}
          disabled={!valid || showResult} onChange={(event) => setAt(Number(event.target.value))}/>
        <output>{format(atMs, true)}</output>
      </div>
      {result && <div className="share-downloads">
        <button type="button" className="mini" onClick={() => setShowResult(!showResult)}>{showResult ? '查看设置预览' : `播放${resultLabel}`}</button>
        <a className="secondary" href={result + '/video.mp4?download=true'} download><Download size={15}/> 下载{resultLabel}</a>
        {job?.has_captions && <a className="secondary" href={result + '/captions.srt?download=true'} download>下载 SRT</a>}
      </div>}
    </div>
    <div className="share-settings">
      <fieldset disabled={lock}>
        <div className="share-scope" role="group" aria-label="画面比例">
          <button type="button" className={settings.aspect === '16:9' ? 'tag active' : 'tag'} aria-pressed={settings.aspect === '16:9'}
            onClick={() => change({ aspect: '16:9' })}>横屏 16:9（1280×720）</button>
          <button type="button" className={settings.aspect === '9:16' ? 'tag active' : 'tag'} aria-pressed={settings.aspect === '9:16'}
            onClick={() => change({ aspect: '9:16' })}>竖屏 9:16（1080×1920）</button>
        </div>
        <div className="share-scope" role="group" aria-label="导出范围">
          <button type="button" className={settings.scope === 'clip' ? 'tag active' : 'tag'} aria-pressed={settings.scope === 'clip'}
            onClick={() => change({ scope: 'clip' })}>片段（1–180 秒）</button>
          <button type="button" className={settings.scope === 'full' ? 'tag active' : 'tag'} aria-pressed={settings.scope === 'full'}
            onClick={() => { change({ scope: 'full' }); setAt(start) }}>整集导出</button>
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
          <p className="share-duration">{rangeValid ? `选段 ${format(length, true)}` : '选段需位于工程范围内，长度为 1–180 秒。'}</p>
        </> : <p className="share-duration">{rangeValid
          ? `整集范围 ${format(start, true)} – ${format(end, true)}（共 ${format(length, true)}）`
          : '整集导出支持 1 秒至 2 小时的音频工程。'}</p>}
        <label>视频标题<input value={settings.title} maxLength={100} onChange={(event) => change({ title: event.target.value })}/></label>
        <div className="share-credit">
          <label>片头署名<input value={settings.credit} maxLength={120} placeholder="如：翻译 / 校对 / 压制"
            onChange={(event) => change({ credit: event.target.value })}/></label>
          <label>署名时长（秒）<input type="number" min={1} max={30} step={1} disabled={!settings.credit.trim()}
            value={seconds(settings.credit_ms)}
            onChange={(event) => change({ credit_ms: Math.round(event.target.valueAsNumber * 1000) })}/></label>
        </div>
        <div className="share-cover">
          <div>
            <label htmlFor={coverControl}>封面</label>
            <div className="share-cover-picker">
              <span className="secondary" aria-hidden="true">{settings.cover ? '更换封面' : '选择封面'}</span>
              <input id={coverControl} type="file" accept="image/jpeg,image/png,image/webp" onChange={(event) => {
                const file = event.target.files?.[0]
                event.target.value = ''
                if (!file) return
                void action(async () => {
                  const { cover } = await (await checked(base + '/cover', { method: 'POST', body: file })).json() as { cover: string }
                  change({ cover })
                })
              }}/>
            </div>
          </div>
          {settings.cover && <button type="button" className="mini" onClick={() => change({ cover: null })}>移除封面</button>}
        </div>
        <div className="share-caption-options">
          <label>字幕轨道
            <select aria-label="字幕轨道" value={settings.captions} onChange={(event) => change({ captions: event.target.value as Settings['captions'] })}>
              <option value="layout">跟随字幕样式</option>
              <option value="bilingual">中日双语</option>
              <option value="zh">仅简中</option>
              <option value="ja">仅日文</option>
              <option value="none">无字幕</option>
            </select>
          </label>
          <label className="share-speakers"><input type="checkbox" checked={settings.speakers} disabled={settings.captions === 'none'}
            onChange={(event) => change({ speakers: event.target.checked })}/>显示角色名</label>
        </div>
        <div className="share-visual-options">
          <label className="share-speakers"><input type="checkbox" checked={Boolean(settings.dynamic_wave)}
            onChange={(event) => change({ dynamic_wave: event.target.checked })}/>动态音频波形（实时跳动）</label>
          <label className="share-speakers"><input type="checkbox" checked={Boolean(settings.progress_bar)}
            onChange={(event) => change({ progress_bar: event.target.checked })}/>底部播放进度条</label>
        </div>
        {seriesMeta.id && <div className="share-series-template">
          <span>系列模板 · {seriesMeta.title || seriesMeta.id}</span>
          <div className="share-series-actions">
            <button type="button" className="mini" disabled={lock || !valid} onClick={() => void action(async () => {
              await checked(base + '/series-template', json('PUT', settings))
              setSeriesMeta((curr) => ({ ...curr, hasTemplate: true }))
              setStatus('已保存为本系列默认分享模板（同系列新集将自动继承）')
            })}>存为系列模板</button>
            {seriesMeta.hasTemplate && <button type="button" className="mini" disabled={lock} onClick={() => void action(async () => {
              const res = await (await checked(base + '/apply-series-template', { method: 'POST' })).json() as { settings: Settings }
              setSettings(res.settings)
              setSaved(res.settings)
              setShowResult(false)
              setStatus('已套用系列默认模板')
            })}>套用系列模板</button>}
          </div>
        </div>}
        {settings.captions !== 'none' && <div className="share-style-bar">
          <div className="share-style-head">
            <span>共用字幕样式与轨道</span>
            <button type="button" className="mini" onClick={openCaptionSettings}><Type size={13}/>调整字体与位置</button>
          </div>
          <div className="share-layer-chips" role="group" aria-label="字幕层开关">
            {layout.layers.map((layer) => <button key={layer.id} type="button"
              className={layer.enabled ? 'tag active' : 'tag'} aria-pressed={layer.enabled}
              onClick={() => toggleLayer(layer.id)}>{layer.name}</button>)}
          </div>
          <p className="share-duration">{activeSummary || '当前未启用任何字幕层。'}</p>
        </div>}
      </fieldset>
      <div className="share-actions">
        <button type="button" className="secondary" disabled={!valid} onClick={() => {
          setShowResult(false)
          listen(effectiveStart, effectiveEnd)
        }}><Play size={14}/>{settings.scope === 'full' ? '试听整集' : '试听选段'}</button>
        <button type="button" className="secondary" disabled={lock || !valid || !dirty} onClick={() => void action(async () => {
          await checked(base, json('PUT', settings))
          setSaved(settings)
          setStatus('设置已保存')
        })}>保存设置</button>
        <button type="button" className="primary" disabled={lock || !valid} onClick={() => void action(async () => {
          if (!await saveSubtitles()) return
          if (!await saveLayout()) return
          const next = await (await checked(base + '/render', json('POST', settings))).json() as Job
          setShowResult(false)
          setJob(next)
          setSaved(settings)
        })}>{running ? (progressText || '正在导出') : settings.aspect === '9:16'
          ? (settings.scope === 'full' ? '导出竖屏整集 MP4' : '导出竖屏片段 MP4')
          : (settings.scope === 'full' ? '导出整集 MP4' : '导出片段 MP4')}</button>
      </div>
      {running && <div className="encode-progress-row">
        <progress className="encode-progress" value={job?.progress_pct ?? 0} max={100} aria-label="分享视频导出进度"/>
        <span>{progressText}</span>
      </div>}
      {(error || job?.error) && <p className="form-error" role="alert">{error || job?.error}</p>}
      {status && <p className="share-duration" role="status">{status}</p>}
    </div>
  </section>
}
