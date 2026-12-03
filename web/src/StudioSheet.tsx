import { useEffect, useRef } from 'react'
import type { ReactNode } from 'react'
import { PanelRightClose, PanelRightOpen, X } from 'lucide-react'

type Props = {
  title: string
  children: ReactNode
  wide?: boolean
  collapsed?: boolean
  onToggle?: () => void
  onClose: () => void
}

export function StudioSheet({ title, children, wide, collapsed, onToggle, onClose }: Props) {
  const close = useRef<HTMLButtonElement>(null)

  useEffect(() => {
    close.current?.focus({ preventScroll: true })
  }, [])

  return <aside className={`studio-sheet${wide ? ' wide' : ''}${collapsed ? ' collapsed' : ''}`} aria-label={title}>
    <div className="studio-sheet-bar">
      <strong>{title}</strong>
      {onToggle && <button type="button" className="icon" aria-expanded={!collapsed} onClick={onToggle}
        aria-label={collapsed ? '展开工具' : '收起工具'} title={collapsed ? '展开工具' : '收起工具'}>
        {collapsed ? <PanelRightOpen size={16}/> : <PanelRightClose size={16}/>}
      </button>}
      <button type="button" className="icon" ref={close} aria-label={`关闭${title}`} onClick={onClose}><X size={17}/></button>
    </div>
    <div className="studio-sheet-content" hidden={collapsed}>{children}</div>
  </aside>
}
