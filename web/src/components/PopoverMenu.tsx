import { useEffect, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { AnimatePresence, m } from 'motion/react'
import { SPRING_SNAPPY } from '../styles/motion'

export interface PopoverMenuProps {
  readonly trigger: ReactNode
  readonly triggerClassName?: string
  readonly triggerTitle?: string
  readonly triggerAriaLabel?: string
  readonly align?: 'left' | 'right'
  readonly menuClassName?: string
  readonly menuAriaLabel?: string
  readonly disabled?: boolean
  readonly children: (close: () => void) => ReactNode
}

export function PopoverMenu({
  trigger,
  triggerClassName = 'secondary',
  triggerTitle,
  triggerAriaLabel,
  align = 'right',
  menuClassName = '',
  menuAriaLabel,
  disabled = false,
  children,
}: PopoverMenuProps) {
  const [open, setOpen] = useState(false)
  const rootRef = useRef<HTMLDivElement>(null)
  const btnRef = useRef<HTMLButtonElement>(null)

  useEffect(() => {
    if (!open) return
    const onPointerDown = (event: PointerEvent) => {
      if (rootRef.current && !rootRef.current.contains(event.target as Node)) {
        setOpen(false)
      }
    }
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.stopPropagation()
        setOpen(false)
        requestAnimationFrame(() => btnRef.current?.focus())
      }
    }
    document.addEventListener('pointerdown', onPointerDown)
    document.addEventListener('keydown', onKeyDown, true)
    return () => {
      document.removeEventListener('pointerdown', onPointerDown)
      document.removeEventListener('keydown', onKeyDown, true)
    }
  }, [open])

  return <div ref={rootRef} className={`studio-popover ${align}`}>
    <button
      ref={btnRef}
      type="button"
      className={triggerClassName}
      title={triggerTitle}
      aria-label={triggerAriaLabel}
      aria-haspopup="menu"
      aria-expanded={open}
      disabled={disabled}
      onClick={() => setOpen((cur) => !cur)}
    >
      {trigger}
    </button>
    <AnimatePresence>
      {open && <m.div
        className={`studio-popover-menu ${menuClassName}`}
        role="menu"
        aria-label={menuAriaLabel}
        initial={{ opacity: 0, scale: 0.96, y: -4 }}
        animate={{ opacity: 1, scale: 1, y: 0 }}
        exit={{ opacity: 0, scale: 0.96, y: -4 }}
        transition={SPRING_SNAPPY}
      >
        {children(() => {
          setOpen(false)
          btnRef.current?.focus({ preventScroll: true })
        })}
      </m.div>}
    </AnimatePresence>
  </div>
}
