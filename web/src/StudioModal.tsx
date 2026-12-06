import { useEffect, useRef, useState } from 'react'
import { AnimatePresence, m } from 'motion/react'
import { Check, X } from 'lucide-react'
import { SPRING_SNAPPY } from './styles/motion'

export interface StudioModalRequest {
  readonly mode: 'confirm' | 'prompt'
  readonly title: string
  readonly message?: string
  readonly placeholder?: string
  readonly defaultValue?: string
  readonly confirmLabel?: string
  readonly cancelLabel?: string
  readonly danger?: boolean
  readonly maxLength?: number
}

export interface StudioModalProps {
  readonly request: StudioModalRequest | null
  readonly onResolve: (result: string | boolean | null) => void
}

type ModalHandler = (request: StudioModalRequest) => Promise<string | boolean | null>
let activeModalHandler: ModalHandler | null = null

export function registerStudioModalHandler(handler: ModalHandler | null) {
  activeModalHandler = handler
}

export async function studioConfirm(request: Omit<StudioModalRequest, 'mode'>): Promise<boolean> {
  if (activeModalHandler) {
    return Boolean(await activeModalHandler({ ...request, mode: 'confirm' }))
  }
  return false
}

export async function studioPrompt(request: Omit<StudioModalRequest, 'mode'>): Promise<string | null> {
  if (activeModalHandler) {
    const res = await activeModalHandler({ ...request, mode: 'prompt' })
    return typeof res === 'string' ? res : null
  }
  return null
}

export function StudioModal({ request, onResolve }: StudioModalProps) {
  const dialogRef = useRef<HTMLDialogElement>(null)
  const inputRef = useRef<HTMLInputElement>(null)
  const [value, setValue] = useState('')

  useEffect(() => {
    const dialog = dialogRef.current
    if (!dialog) return
    if (request) {
      setValue(request.defaultValue ?? '')
      if (!dialog.open) dialog.showModal()
      if (request.mode === 'prompt') {
        requestAnimationFrame(() => {
          inputRef.current?.focus()
          inputRef.current?.select()
        })
      }
    } else if (dialog.open) {
      dialog.close()
    }
  }, [request])

  function cancel() {
    if (!request) return
    onResolve(request.mode === 'prompt' ? null : false)
  }

  function confirm() {
    if (!request) return
    onResolve(request.mode === 'prompt' ? value : true)
  }

  return <dialog
    ref={dialogRef}
    className="studio-modal"
    aria-labelledby="studio-modal-title"
    onCancel={(e) => {
      e.preventDefault()
      cancel()
    }}
  >
    {request && <form onSubmit={(e) => { e.preventDefault(); confirm() }}>
      <div className="dialog-title">
        <h2 id="studio-modal-title">{request.title}</h2>
        <button type="button" className="icon" aria-label="关闭" onClick={cancel}><X size={18}/></button>
      </div>
      {request.message && <p className="studio-modal-message">{request.message}</p>}
      {request.mode === 'prompt' && <input
        ref={inputRef}
        type="text"
        className="studio-modal-input"
        value={value}
        maxLength={request.maxLength ?? 120}
        placeholder={request.placeholder}
        onChange={(e) => setValue(e.target.value)}
      />}
      <div className="dialog-actions">
        <button type="button" className="secondary" onClick={cancel}>{request.cancelLabel || '取消'}</button>
        <button type="submit" className={request.danger ? 'primary studio-modal-danger' : 'primary'}>
          {request.confirmLabel || '确定'}
        </button>
      </div>
    </form>}
  </dialog>
}

export interface ToastBarProps {
  readonly message: string
  readonly onDismiss: () => void
}

export function ToastBar({ message, onDismiss }: ToastBarProps) {
  useEffect(() => {
    if (!message) return
    const timer = window.setTimeout(onDismiss, 3600)
    return () => window.clearTimeout(timer)
  }, [message, onDismiss])

  return <AnimatePresence>
    {message && <m.div
      className="studio-toast"
      role="status"
      aria-live="polite"
      initial={{ opacity: 0, y: 12, scale: 0.96 }}
      animate={{ opacity: 1, y: 0, scale: 1 }}
      exit={{ opacity: 0, y: 8, scale: 0.96 }}
      transition={SPRING_SNAPPY}
    >
      <Check size={15}/>
      <span>{message}</span>
      <button type="button" className="icon" aria-label="关闭提示" onClick={onDismiss}><X size={14}/></button>
    </m.div>}
  </AnimatePresence>
}
