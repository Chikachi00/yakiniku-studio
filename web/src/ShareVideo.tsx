import { useEffect, useId, useState } from 'react'
import { Download, Play } from 'lucide-react'

type Settings = {
  start_ms: number; end_ms: number; title: string; cover: string | null
  captions: 'zh' | 'bilingual' | 'ja' | 'none'; speakers: boolean
}
type Job = { id: string; state: 'running' | 'done' | 'error'; has_captions: boolean; error?: string }
type Props = {
  projectId: string
  start: number
  end: number
  clock: number
  revision: string
  format: (ms: number, fractions?: boolean) => string
  saveSubtitles: () => Promise<boolean>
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

export function ShareVideo({ projectId, start, end, clock, revision, format, saveSubtitles, listen }: Props) {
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
  const coverControl = useId()

  useEffect(() => {
    const controller = new AbortController()
    const load = async () => {
      try {
        const { settings, job } = await (await checked(base, { signal: controller.signal })).json() as
          { settings: Settings; job: Job | null }
        if (controller.signal.aborted) return
        setSettings(settings)
        setSaved(settings)
        setAt(settings.start_ms)
        setJob(job)
      } catch (e) { if (!controller.signal.aborted) setError((e as Error).message) }
    }
    void load()
    return () => controller.abort()
  }, [base, reload])

  const length = settings ? settings.end_ms - settings.start_ms : 0
  const valid = Boolean(settings && start <= settings.start_ms && settings.end_ms <= end && length >= 1000 && length <= 180000)
  const atMs = settings && valid ? Math.max(settings.start_ms, Math.min(at, settings.end_ms - 1)) : 0
  const dirty = settings !== saved
  useEffect(() => {
    if (!settings || !valid || showResult) return
    const controller = new AbortController()
    let blobUrl = ''
    setPreviewError('')
    setStill('')
    const timer = window.setTimeout(async () => {
      try {
        const response = await checked(base + '/preview', json('POST', { settings, at_ms: atMs }, controller.signal))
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
  }, [base, settings, atMs, valid, revision, showResult])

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

  const result = job?.state === 'done' ? `${base}/results/${job.id}` : ''
  if (!settings) return <section className="share-video" aria-label="分享视频">
    <p className="share-placeholder" role="status">{error || '正在打开分享视频设置'}</p>
    {error && <button type="button" className="mini" onClick={() => { setError(''); setReload((value) => value + 1) }}>重新加载</button>}
  </section>

  const running = job?.state === 'running'
  const lock = busy || running
  const clockInProject = Number.isFinite(clock) && start <= clock && clock <= end
  const seconds = (ms: number) => Number.isFinite(ms) ? ms / 1000 : ''
  return <section className="share-video" aria-label="分享视频">
    <div className="share-preview">
      <div className="share-frame">
        {result && showResult ? <video src={result + '/video.mp4'} controls playsInline preload="metadata" aria-label="成片"/>
          : still && valid ? <img src={still} width="1280" height="720" alt="封面与字幕预览"/>
          : <p className="share-placeholder" role="status">{!valid ? '请设置有效的选段' : previewError || '正在生成预览'}</p>}
      </div>
      <div className="share-scrub">
        <input type="range" min={valid ? settings.start_ms : 0} max={valid ? settings.end_ms - 1 : 1}
          step={50} value={atMs} aria-label="预览时间" aria-valuetext={format(atMs, true)}
          disabled={!valid || showResult} onChange={(event) => setAt(Number(event.target.value))}/>
        <output>{format(atMs, true)}</output>
      </div>
      {result && <div className="share-downloads">
        <button type="button" className="mini" onClick={() => setShowResult(!showResult)}>{showResult ? '查看设置预览' : '播放成片'}</button>
        <a className="secondary" href={result + '/video.mp4?download=true'} download><Download size={15}/> 下载 MP4</a>
        {job?.has_captions && <a className="secondary" href={result + '/captions.srt?download=true'} download>下载 SRT</a>}
      </div>}
    </div>
    <div className="share-settings">
      <fieldset disabled={lock}>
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
        <p className="share-duration">{valid ? `选段 ${format(length, true)}` : '选段需位于工程范围内，长度为 1–180 秒。'}</p>
        <label>视频标题<input value={settings.title} maxLength={100} onChange={(event) => change({ title: event.target.value })}/></label>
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
          <label>字幕
            <select aria-label="字幕语言" value={settings.captions} onChange={(event) => change({ captions: event.target.value as Settings['captions'] })}>
              <option value="bilingual">中日双语</option><option value="zh">简中</option><option value="ja">日文</option><option value="none">无字幕</option>
            </select>
          </label>
          <label className="share-speakers"><input type="checkbox" checked={settings.speakers} disabled={settings.captions === 'none'}
            onChange={(event) => change({ speakers: event.target.checked })}/>显示角色名</label>
        </div>
      </fieldset>
      <div className="share-actions">
        <button type="button" className="secondary" disabled={!valid} onClick={() => {
          setShowResult(false)
          listen(settings.start_ms, settings.end_ms)
        }}><Play size={14}/>试听选段</button>
        <button type="button" className="secondary" disabled={lock || !valid || !dirty} onClick={() => void action(async () => {
          await checked(base, json('PUT', settings))
          setSaved(settings)
          setStatus('设置已保存')
        })}>保存设置</button>
        <button type="button" className="primary" disabled={lock || !valid} onClick={() => void action(async () => {
          if (!await saveSubtitles()) return
          const next = await (await checked(base + '/render', json('POST', settings))).json() as Job
          setShowResult(false)
          setJob(next)
          setSaved(settings)
        })}>{running ? '正在导出' : '导出 MP4'}</button>
      </div>
      {(error || job?.error) && <p className="form-error" role="alert">{error || job?.error}</p>}
      {status && <p className="share-duration" role="status">{status}</p>}
    </div>
  </section>
}
