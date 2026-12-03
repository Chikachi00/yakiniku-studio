export interface VisualStyleThumb {
  readonly id: string
  readonly name: string
  readonly subtitle?: string
  readonly fill: string
  readonly stroke: string
  readonly swatches?: string[]
  readonly active?: boolean
}

export interface PresetThumbGridProps {
  readonly items: VisualStyleThumb[]
  readonly disabled?: boolean
  readonly onSelect: (id: string) => void
}

export function PresetThumbGrid({ items, disabled = false, onSelect }: PresetThumbGridProps) {
  return <div className="preset-thumb-grid" role="list">
    {items.map((item) => (
      <button
        key={item.id}
        type="button"
        role="listitem"
        disabled={disabled}
        className={`preset-thumb-card${item.active ? ' active' : ''}`}
        onClick={() => onSelect(item.id)}
      >
        <div className="preset-thumb-stage" aria-hidden="true">
          <span
            className="preset-thumb-sample"
            style={{
              color: item.fill,
              WebkitTextStroke: `2.4px ${item.stroke}`,
            }}
          >
            Aa 字幕
          </span>
          {Boolean(item.swatches?.length) && <span className="preset-thumb-dots">
            {item.swatches!.slice(0, 5).map((hex, i) => (
              <i key={`${hex}-${i}`} style={{ background: hex }}/>
            ))}
          </span>}
        </div>
        <div className="preset-thumb-meta">
          <strong>{item.name}</strong>
          {item.subtitle && <small>{item.subtitle}</small>}
        </div>
      </button>
    ))}
  </div>
}
