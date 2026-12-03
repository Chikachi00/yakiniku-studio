export interface StudioSwitchProps {
  readonly checked: boolean
  readonly onChange: (checked: boolean) => void
  readonly label?: string
  readonly disabled?: boolean
}

export function StudioSwitch({ checked, onChange, label, disabled = false }: StudioSwitchProps) {
  return <button
    type="button"
    role="switch"
    aria-checked={checked}
    disabled={disabled}
    className={`studio-switch ${checked ? 'on' : ''}`}
    onClick={() => onChange(!checked)}
  >
    <span className="studio-switch-track" aria-hidden="true">
      <span className="studio-switch-thumb"/>
    </span>
    {label && <span className="studio-switch-label">{label}</span>}
  </button>
}
