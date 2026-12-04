import { Check, ChevronDown } from 'lucide-react'
import { PopoverMenu } from './PopoverMenu'

export interface StudioSelectOption {
  readonly value: string
  readonly label: string
  readonly disabled?: boolean
}

export interface StudioSelectProps {
  readonly value: string
  readonly options: readonly StudioSelectOption[]
  readonly onChange: (value: string) => void
  readonly ariaLabel?: string
  readonly placeholder?: string
  readonly disabled?: boolean
  readonly align?: 'left' | 'right'
  readonly className?: string
}

export function StudioSelect({
  value,
  options,
  onChange,
  ariaLabel,
  placeholder = '请选择',
  disabled = false,
  align = 'left',
  className = '',
}: StudioSelectProps) {
  const current = options.find((opt) => opt.value === value)
  return <PopoverMenu
    align={align}
    triggerClassName={`studio-select-trigger ${className}`.trim()}
    menuClassName="studio-select-menu"
    triggerAriaLabel={ariaLabel}
    menuAriaLabel={ariaLabel}
    disabled={disabled}
    trigger={<>
      <span className="studio-select-label">{current ? current.label : placeholder}</span>
      <ChevronDown size={13}/>
    </>}
  >
    {(close) => <>
      {options.map((opt) => {
        const active = opt.value === value
        return <button
          key={opt.value}
          type="button"
          role="menuitemradio"
          aria-checked={active}
          disabled={opt.disabled}
          className={active ? 'active' : undefined}
          onClick={() => {
            close()
            if (opt.value !== value) onChange(opt.value)
          }}
        >
          <span className="studio-select-option-label">{opt.label}</span>
          {active && <Check size={13}/>}
        </button>
      })}
    </>}
  </PopoverMenu>
}
