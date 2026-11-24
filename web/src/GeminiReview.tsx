import { useEffect, useRef, useState } from 'react'
import { Download, X } from 'lucide-react'

export type ReviewPreview = {
  original: { ja: string; zh: string }
  proposed: { ja: string; zh: string }
  note: string
  uncertain: boolean
  insertion: boolean
  can_apply: boolean
}

type Props = {
  time: string
  mediaAvailable: boolean
  frameAvailable: boolean
  onDownload: (frame: boolean) => Promise<void>
  onPreview: (text: string) => Promise<ReviewPreview>
  onApply: (text: string) => Promise<void>
  onClose: () => void
}

export function GeminiReview({ time, mediaAvailable, frameAvailable, onDownload, onPreview, onApply, onClose }: Props) {
  const dialog = useRef<HTMLDialogElement>(null)
  const previewHeading = useRef<HTMLHeadingElement>(null)
  const [frame, setFrame] = useState(false)
  const [text, setText] = useState('')
  const [preview, setPreview] = useState<ReviewPreview>()
  const [pending, setPending] = useState<'download' | 'preview' | 'apply'>()
  const [status, setStatus] = useState('')
  const [error, setError] = useState('')

  useEffect(() => { dialog.current?.showModal() }, [])
  useEffect(() => { if (preview) previewHeading.current?.focus() }, [preview])

  async function run(action: NonNullable<typeof pending>) {
    setPending(action)
    setError('')
    setStatus('')
    try {
      if (action === 'download') {
        await onDownload(frame)
        setStatus('材料已下载。')
      } else if (action === 'preview') {
        setPreview(undefined)
        setPreview(await onPreview(text))
      } else {
        await onApply(text)
        dialog.current?.close()
      }
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setPending(undefined)
    }
  }

  return <dialog ref={dialog} className="gemini-dialog" aria-labelledby="gemini-review-title"
    onClose={onClose} onCancel={(event) => { if (pending) event.preventDefault() }}>
    <div className="dialog-title">
      <h2 id="gemini-review-title">Gemini 校对 <span>{time}</span></h2>
      <button type="button" className="icon" aria-label="关闭校对" disabled={Boolean(pending)} onClick={() => dialog.current?.close()}><X size={20}/></button>
    </div>
    <section className="gemini-step" aria-labelledby="gemini-material-title">
      <h3 id="gemini-material-title">导出校对材料</h3>
      <p>解压后，在 Gemini 桌面应用或 <a href="https://gemini.google.com/" target="_blank" rel="noreferrer">Gemini 网页</a>上传 audio.wav，粘贴 prompt.txt 的内容。需要看硬字幕时，把 frame.jpg 一起上传。</p>
      <div className="gemini-actions">
        <button type="button" className="secondary" disabled={!mediaAvailable || Boolean(pending)} onClick={() => void run('download')}>
          <Download size={15}/>{pending === 'download' ? '正在截取…' : '下载校对材料'}
        </button>
        {frameAvailable && <label className="gemini-frame"><input type="checkbox" checked={frame} disabled={Boolean(pending)}
          onChange={(event) => setFrame(event.target.checked)}/> 附一张截图</label>}
      </div>
      {!mediaAvailable && <p>当前找不到原片。放回本地媒体库后可以下载材料。</p>}
      {status && <p role="status">{status}</p>}
    </section>
    <section className="gemini-step" aria-labelledby="gemini-import-title">
      <h3 id="gemini-import-title">导入建议</h3>
      <label htmlFor="gemini-result">Gemini 返回的 JSON</label>
      <textarea id="gemini-result" rows={4} maxLength={24000} spellCheck={false} disabled={Boolean(pending)}
        value={text} onChange={(event) => { setText(event.target.value); setPreview(undefined); setError('') }}/>
      <div className="gemini-actions">
        <button type="button" className="secondary" disabled={!text.trim() || Boolean(pending)} onClick={() => void run('preview')}>
          {pending === 'preview' ? '正在检查…' : '查看建议'}
        </button>
      </div>
      {error && <p className="form-error" role="alert">{error}</p>}
      {preview && <div className="gemini-result">
        <h4 tabIndex={-1} ref={previewHeading}>{preview.insertion ? '漏句候选' : '字幕对照'}{preview.uncertain && <span>仍有疑点</span>}</h4>
        <dl className="gemini-comparison">
          <div><dt>当前日文</dt><dd lang="ja">{preview.original.ja || '空白'}</dd></div>
          <div><dt>建议日文</dt><dd lang="ja">{preview.proposed.ja || '空白'}</dd></div>
          <div><dt>当前简中</dt><dd>{preview.original.zh || '待填中文'}</dd></div>
          <div><dt>建议简中</dt><dd>{preview.proposed.zh || '待填中文'}</dd></div>
        </dl>
        {preview.note && <p>{preview.note}</p>}
        {preview.can_apply
          ? <button type="button" className="primary" disabled={Boolean(pending)} onClick={() => void run('apply')}>
            {pending === 'apply' ? '正在保存…' : preview.insertion ? '采纳并加入字幕' : '采纳并保存'}
          </button>
          : <p>这条建议没有可写入字幕的内容。</p>}
      </div>}
    </section>
  </dialog>
}
