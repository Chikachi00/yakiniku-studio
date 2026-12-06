# Design System Specification: 烤肉工坊 (Yakiniku Studio) v3.1

> **Aesthetic Direction**: Obsidian & Mica Floating Studio (黑曜石暗色 / 云母日间悬浮岛屿工作台) — inspired by native desktop creative tools (Recordly / Screen Studio / Linear), combining airy floating surfaces, subtle optical specular bevels, dotted canvas mats, pastel timeline capsules, and spring-driven micro-motion.

---

## 1. Visual Theme & Spatial Atmosphere

- **Layout Architecture**: `100dvh` floating-island desktop workbench (`10px` outer gutter, `14px` card radius). Left project sidebar is hidden by default and invoked via top-bar `PopoverMenu` project switcher (or `Ctrl+B`), dedicating 100% of the viewport to the active creation canvas.
- **Stage Surface**: `18px` dotted studio mat with a soft radial ambient vignette behind a `14px` rounded floating video/manga frame and deep diffused elevation shadow.
- **Anti-Generic Guardrails**:
  - Zero native `<select>` dropdowns across the entire app — always use `StudioSelect` / `PopoverMenu`.
  - Keep primary crimson (`#e11d48`) strictly for the single primary CTA (Export), active playhead, active selection bar, and focus cues.
  - Pair status colors with explicit icons, dashed borders, or badges (never color alone).
  - Use `motion/react` `LazyMotion + domAnimation` springs with `<MotionConfig reducedMotion="user">` and full `@media (prefers-reduced-motion: reduce)` CSS fallbacks.

---

## 2. Color Palette & Semantic Tokens (`web/src/styles/tokens.css`)

| Role | Token | Dark (Obsidian · Default) | Light (Mica) |
| --- | --- | --- | --- |
| **Canvas Ground** | `--ground` | `#090a0e` | `#eef1f6` |
| **Floating Island Surface** | `--paper` | `#13161d` | `#ffffff` |
| **Recessed Well / Control** | `--neutral-soft` | `#1b1f29` | `#f4f6fa` |
| **Hover Control Fill** | `--neutral-strong` | `#232937` | `#e8ecf3` |
| **Hairline Border** | `--line` | `rgba(255, 255, 255, 0.08)` | `rgba(15, 23, 42, 0.08)` |
| **Primary Ink** | `--ink` | `#f3f4f6` | `#0f172a` |
| **Muted Ink** | `--muted` | `#9ca4b4` | `#64748b` |
| **Primary Accent** | `--accent` | `#e11d48` | `#e11d48` |
| **Review / Warning** | `--review-bg` / `--review-edge` | `rgba(245,158,11,0.14)` / `rgba(245,158,11,0.45)` | `rgba(245,158,11,0.12)` / `rgba(217,119,6,0.45)` |
| **Timeline JA / ZH Clips** | Pastel gradients | Soft indigo / soft rose translucent capsules | `#e0e7ff→#c7d2fe` / `#fce7f3→#fbcfe8` |

---

## 3. Geometry, Typography & Primitives

- **Radius Scale**: `--radius-sm: 6px` · `--radius-md: 10px` · `--radius-lg: 14px` · `--radius-pill: 999px` (always concentric: `R_inner = R_outer - padding`).
- **Typography**: System UI + `DM Sans Variable` (`--type-ui`), Japanese fallback stack (`--type-ja`), and tabular monospace (`JetBrains Mono` / `Cascadia Mono`, `--numbers`) for timecodes, durations, and CPS metrics.
- **Core Primitives (`web/src/components/`)**:
  - `PopoverMenu`: Frosted spring dropdown with Escape focus return.
  - `StudioSelect`: Controlled select built on `PopoverMenu` with `disabled` option support.
  - `StudioSwitch`: Spring capsule toggle switch.
  - `ScrubSlider`: `28px` thick pill-track scrubbable slider with tabular readout and Reset micro-link.
  - `PresetThumbGrid`: 4-card visual 16:9 style preset selector.
  - `StudioSheet`: Centered adaptive modal dialog (`wide` / `compact` / `collapsed` corner pill) with automatic focus restoration.
