import { Children, useLayoutEffect, useRef } from 'react'
import type { KeyboardEvent, ReactNode } from 'react'

type Props = {
  active: string
  className: string
  label: string
  children: ReactNode
  as?: 'nav' | 'div'
  role?: 'tablist' | 'group'
}

export function SegmentedControl({ active, className, label, children, as: Element = 'div', role }: Props) {
  const track = useRef<HTMLDivElement>(null)
  const count = Children.count(children)

  useLayoutEffect(() => {
    const element = track.current
    if (!element) return
    const buttons = Array.from(element.querySelectorAll<HTMLButtonElement>('button[data-option]'))
    const selected = buttons.find((button) => button.dataset.option === active)
    if (!selected) {
      element.style.removeProperty('--segment-width')
      return
    }
    const measure = () => {
      element.style.setProperty('--segment-x', `${selected.offsetLeft}px`)
      element.style.setProperty('--segment-width', `${selected.offsetWidth}px`)
    }
    const observer = new ResizeObserver(measure)
    buttons.forEach((button) => observer.observe(button))
    measure()
    return () => observer.disconnect()
  }, [active, count])

  function navigate(event: KeyboardEvent<HTMLDivElement>) {
    if (role !== 'tablist') return
    const buttons = Array.from(event.currentTarget.querySelectorAll<HTMLButtonElement>('button[role="tab"]'))
    const index = buttons.indexOf(event.target as HTMLButtonElement)
    if (index < 0) return
    const next = {
      ArrowRight: (index + 1) % buttons.length,
      ArrowLeft: (index + buttons.length - 1) % buttons.length,
      Home: 0,
      End: buttons.length - 1,
    }[event.key]
    if (next === undefined) return
    event.preventDefault()
    buttons[next].focus()
    buttons[next].click()
  }

  return <Element className={`${className} segmented-control`} role={role} aria-label={label}>
    <div className="segment-track" ref={track} onKeyDown={navigate}>{children}</div>
  </Element>
}
