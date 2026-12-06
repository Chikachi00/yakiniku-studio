import { useEffect, useRef } from 'react'
import type { ReactNode } from 'react'
import { m } from 'motion/react'
import { PanelRightClose, PanelRightOpen, X } from 'lucide-react'
import { SPRING_SMOOTH } from './styles/motion'

type Props = {
  title: string
  children: ReactNode
  wide?: boolean
  compact?: boolean
  collapsed?: boolean
  onToggle?: () => void
  onClose: () => void
}

export function StudioSheet({ title, children, wide, compact, collapsed, onToggle, onClose }: Props) {
  const close = useRef<HTMLButtonElement>(null)
  const returnFocusRef = useRef<HTMLElement | null>(null)

  useEffect(() => {
    const active = document.activeElement
    if (active instanceof HTMLElement && active !== document.body) {
      returnFocusRef.current = active
    }
    close.current?.focus({ preventScroll: true })
    return () => {
      const target = returnFocusRef.current
      if (target && target.isConnected) {
        requestAnimationFrame(() => target.focus({ preventScroll: true }))
      }
    }
  }, [])

  useEffect(() => {
    if (collapsed) return
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.stopPropagation()
        onClose()
      }
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [collapsed, onClose])

  const sheetClass = [
    'studio-sheet',
    wide ? 'wide' : '',
    compact ? 'compact' : '',
    collapsed ? 'collapsed' : 'centered',
  ].filter(Boolean).join(' ')

  if (collapsed) {
    return <m.aside
      className={sheetClass}
      aria-label={title}
      initial={{ opacity: 0, y: 12, scale: 0.96 }}
      animate={{ opacity: 1, y: 0, scale: 1 }}
      exit={{ opacity: 0, y: 12, scale: 0.96 }}
      transition={SPRING_SMOOTH}
    >
      <div className="studio-sheet-bar">
        <strong>{title}</strong>
        {onToggle && <button type="button" className="icon" aria-expanded={false} onClick={onToggle}
          aria-label="展开工具" title="展开工具">
          <PanelRightOpen size={16}/>
        </button>}
        <button type="button" className="icon" ref={close} aria-label={`关闭${title}`} onClick={onClose}><X size={17}/></button>
      </div>
    </m.aside>
  }

  return <m.div
    className="studio-sheet-backdrop"
    initial={{ opacity: 0 }}
    animate={{ opacity: 1 }}
    exit={{ opacity: 0 }}
    transition={{ duration: 0.16 }}
    onPointerDown={(e) => {
      if (e.target === e.currentTarget) onClose()
    }}
  >
    <m.aside
      className={sheetClass}
      role="dialog"
      aria-modal="true"
      aria-label={title}
      initial={{ opacity: 0, scale: 0.96, y: 10 }}
      animate={{ opacity: 1, scale: 1, y: 0 }}
      exit={{ opacity: 0, scale: 0.96, y: 10 }}
      transition={SPRING_SMOOTH}
    >
      <div className="studio-sheet-bar">
        <strong>{title}</strong>
        {onToggle && <button type="button" className="icon" aria-expanded={true} onClick={onToggle}
          aria-label="最小化到右下角" title="最小化到右下角以便查看预览">
          <PanelRightClose size={16}/>
        </button>}
        <button type="button" className="icon" ref={close} aria-label={`关闭${title}`} onClick={onClose}><X size={17}/></button>
      </div>
      <div className="studio-sheet-content">{children}</div>
    </m.aside>
  </m.div>
}
