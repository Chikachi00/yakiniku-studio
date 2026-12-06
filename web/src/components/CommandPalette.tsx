import { useEffect, useMemo, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { m } from 'motion/react'
import { Search } from 'lucide-react'
import { SPRING_SNAPPY } from '../styles/motion'

export interface CommandItem {
  readonly id: string
  readonly group: string
  readonly label: string
  readonly keywords?: string
  readonly shortcut?: string
  readonly icon?: ReactNode
  readonly disabled?: boolean
  readonly onSelect: () => void
}

export function CommandPalette({
  items,
  onClose,
}: {
  readonly items: readonly CommandItem[]
  readonly onClose: () => void
}) {
  const [query, setQuery] = useState('')
  const [activeIndex, setActiveIndex] = useState(0)
  const inputRef = useRef<HTMLInputElement>(null)
  const returnFocusRef = useRef<HTMLElement | null>(null)

  useEffect(() => {
    const active = document.activeElement
    if (active instanceof HTMLElement && active !== document.body) {
      returnFocusRef.current = active
    }
    inputRef.current?.focus({ preventScroll: true })
    return () => {
      const target = returnFocusRef.current
      if (target && target.isConnected) {
        requestAnimationFrame(() => target.focus({ preventScroll: true }))
      }
    }
  }, [])

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase()
    const available = items.filter((item) => !item.disabled)
    if (!q) return available
    return available.filter((item) =>
      `${item.label} ${item.group} ${item.keywords ?? ''}`.toLowerCase().includes(q),
    )
  }, [items, query])

  useEffect(() => {
    setActiveIndex(0)
  }, [query])

  const safeIndex = Math.min(activeIndex, Math.max(0, filtered.length - 1))

  function execute(item: CommandItem | undefined) {
    if (!item || item.disabled) return
    onClose()
    item.onSelect()
  }

  return <m.div
    className="command-palette-backdrop"
    initial={{ opacity: 0 }}
    animate={{ opacity: 1 }}
    exit={{ opacity: 0 }}
    transition={{ duration: 0.14 }}
    onPointerDown={(e) => {
      if (e.target === e.currentTarget) onClose()
    }}
  >
    <m.div
      className="command-palette"
      role="dialog"
      aria-modal="true"
      aria-label="全局命令面板"
      initial={{ opacity: 0, scale: 0.96, y: -10 }}
      animate={{ opacity: 1, scale: 1, y: 0 }}
      exit={{ opacity: 0, scale: 0.96, y: -10 }}
      transition={SPRING_SNAPPY}
      onKeyDown={(e) => {
        if (e.key === 'Escape') {
          e.preventDefault()
          e.stopPropagation()
          onClose()
        } else if (e.key === 'ArrowDown') {
          e.preventDefault()
          setActiveIndex((cur) => filtered.length ? (cur + 1) % filtered.length : 0)
        } else if (e.key === 'ArrowUp') {
          e.preventDefault()
          setActiveIndex((cur) => filtered.length ? (cur - 1 + filtered.length) % filtered.length : 0)
        } else if (e.key === 'Enter') {
          e.preventDefault()
          execute(filtered[safeIndex])
        }
      }}
    >
      <div className="command-palette-search">
        <Search size={15}/>
        <input
          ref={inputRef}
          type="text"
          value={query}
          placeholder="输入命令、工具名或工程名称…"
          aria-label="搜索命令或工程"
          onChange={(e) => setQuery(e.target.value)}
        />
        <kbd>Esc</kbd>
      </div>
      <div className="command-palette-list" role="listbox" aria-label="匹配命令">
        {filtered.length === 0 ? (
          <p className="command-palette-empty">没有找到匹配「{query}」的命令或工程</p>
        ) : filtered.map((item, idx) => {
          const prevGroup = idx > 0 ? filtered[idx - 1].group : ''
          const showGroup = item.group !== prevGroup
          const isActive = idx === safeIndex
          return <div key={item.id}>
            {showGroup && <div className="command-palette-group">{item.group}</div>}
            <button
              type="button"
              role="option"
              aria-selected={isActive}
              className={`command-palette-item ${isActive ? 'active' : ''}`}
              onMouseEnter={() => setActiveIndex(idx)}
              onClick={() => execute(item)}
            >
              <span className="command-palette-item-lead">
                {item.icon}
                <span>{item.label}</span>
              </span>
              {item.shortcut && <kbd>{item.shortcut}</kbd>}
            </button>
          </div>
        })}
      </div>
    </m.div>
  </m.div>
}
