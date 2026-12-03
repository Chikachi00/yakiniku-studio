# Design System Specification: 烤肉工坊 (Yakiniku Studio)

> **Aesthetic Direction**: Warm-Paper Editorial Program (暖纸手工场刊风) — low-glare warm parchment surfaces paired with deep plum ink and restrained crimson accents, engineered for multi-hour subtitle and manga proofreading without visual fatigue.

---

## 1. Visual Theme & Atmosphere

- **Density**: High-density working studio (subtitle inspector, synchronized video/waveform stage, dual-language timeline, manga bubble canvas) with calm visual hierarchy.
- **Anti-Generic Guardrails**:
  - Never use cold pure white (`#ffffff`) or harsh pure black (`#000000`) for primary reading surfaces; use warm paper (`#fffcf6`), ground (`#f6f2e9`), and plum ink (`#261b26`).
  - Reserve high-saturation crimson (`#842b37`) strictly for primary CTAs, active selections, and focus cues.
  - Never rely on color alone for review/warning states — pair color with explicit icons, dashed/dotted borders, or badges.
  - Keep all animations GPU-composited (`transform`, `opacity`) and strictly honor `prefers-reduced-motion: reduce`.

---

## 2. Color Palette & Semantic Tokens

All runtime tokens live in `web/src/style.css` (`:root`).

| Role | Token | Hex / Value | Usage |
| --- | --- | --- | --- |
| **Workspace Ground** | `--ground` | `#f6f2e9` | Page canvas and recessed tool boxes |
| **Card / Paper Surface** | `--paper` | `#fffcf6` | Panels, inspector cards, menus, dialogs |
| **Sidebar Shell** | `--light-shell` | `#eee7de` | Left project library rail |
| **Hairline Border** | `--line` | `#e5dcd1` | Panel dividers and subtle control edges |
| **Primary Ink** | `--ink` | `#261b26` | Body text, headings, primary labels |
| **Muted Ink** | `--muted` | `#6e6067` | Metadata, timestamps, secondary hints |
| **Top Bar Plum** | `--plum` | `#342335` | Global 62px navigation bar |
| **Brand Tile** | `--brand-tile` | `#e7b49d` | Brand badge and workspace switcher highlight |
| **Primary Accent (Crimson)** | `--accent` | `#842b37` | Primary buttons, active borders, badges |
| **Accent Hover / Pressed** | `--accent-hover` / `--accent-pressed` | `#6e1c2c` / `#581725` | Interactive button hover and active states |
| **Focus Ring** | `--focus` | `#a34057` | `2px solid` `:focus-visible` outline (`3px` offset) |
| **Active Selection Wash** | `--lavender-soft` / `--lavender-edge` / `--lavender-ink` | `#f7e8ed` / `#e2c7d1` / `#6b344e` | Current cue, active project, active tool toggle |
| **Review / Warning (Amber)** | `--review-bg` / `--review-edge` / `--review-ink` | `#f6ebd5` / `#c48944` / `#79501e` | Flagged cues, gap candidates, OCR review |
| **Error / Blocked** | `--error-bg` / `--error-ink` | `#f9e4e1` / `#7f2c35` | Inline alerts, blocked manga bubbles |
| **Online / Ready** | `--online` | `#b8cf96` | Local workspace live indicator |
| **Timeline Tracks** | `--track-ja` / `--track-zh` / `--track-selection` | `#dfc9d9` / `#edc6b1` / `#9b4b69` | Japanese track, Chinese track, active range |
| **Video Stage Ground** | `--video-ground` | `#261e29` | Media player and 16:9 / 9:16 preview matte |

---

## 3. Typography & Hierarchy

- **UI & Tabular Numbers** (`--type-ui`, `--numbers`): `"DM Sans Variable", "Microsoft YaHei UI", "PingFang SC", sans-serif` with `font-variant-numeric: tabular-nums` on all timecodes, counters, and CPS/width badges.
- **Japanese Text** (`--type-ja`, `[lang="ja"]`): `"DM Sans Variable", "Yu Gothic UI", "Meiryo", "Microsoft YaHei UI", sans-serif` to preserve native Japanese kanji and kana proportions.
- **Scale**:
  - Project H1: `20px–22px`, weight `760`
  - Panel H2: `14px–16px`, weight `760`, paired with `16px–17px` Lucide icons
  - Body / Cue Text: `13px–14px`, generous line-height for bilingual comparison
  - Micro / Metadata / Badges: `11px–12px`, weight `600–700`

---

## 4. Layout, Spacing & Elevation

- **Global Top Bar**: `62px` height (`52px` on `<570px`), deep plum `#342335`, workspace segmented switcher (`字幕工作台` / `漫画工作台`), 4 utility drawer triggers (`术语库`, `任务日志`, `模型 API`, `环境自检`), and local status indicator.
- **Subtitle Workbench**:
  - Desktop 3-region shell: `224px` (`246px` on `≥1450px`) project rail + main workspace (`max-width: 1800px`).
  - Project Header Action Bar: grouped into **工程工具** dropdown (`分集设置`, `系列词表`, `角色分组`, `工程词库`, `调轴 / 换源`, `提取专名` with active count badge) + high-frequency direct actions (`歌词对齐`, `查找替换`, `硬压成品`/`分享视频`, `保存`, `导出字幕`).
  - Split Workgrid: `1.57fr` media/caption stage + `1fr` cue inspector, anchored above a full-width synchronized waveform & bilingual timeline.
- **Radii**: `12px` major panels, `8px` menus/boxes, `7px` primary/secondary buttons, `6px` inputs & tags, `999px` badges & swatches.
- **Shadows**: Soft plum-tinted shadows (`--modal-shadow: #271a2844`) reserved exclusively for floating dropdowns and modal dialogs.

---

## 5. Motion & Continuity System

- **Curve**: `--ease-out-expo: cubic-bezier(0.32, 0.72, 0, 1)`
- **GPU-Only Rule**: Animate strictly `transform` and `opacity` (zero layout-reflow animations).
- **Primitives**:
  - **Drawer / Inline Panel Enter (`panel-enter`)**: `220ms`, `translateY(-6px)` + `opacity: 0 → 1`.
  - **Dropdown Menu Pop (`menu-pop`)**: `160ms`, `transform-origin: top right`, `translateY(-4px) scale(0.98)` + `opacity: 0 → 1`.
  - **Modal Dialog Enter (`dialog-enter`)**: `200ms`, `translateY(8px) scale(0.985)` + `opacity: 0 → 1`.
  - **Tactile Press**: `140ms` button `:active` (`scale(0.985)`) and oshi-color swatch hover/press (`scale(1.08)` / `scale(0.95)`).
  - **Reduced Motion**: `@media (prefers-reduced-motion: reduce)` replaces all translation/scale animations with `140ms` `fade-only` and disables skeleton shimmer.

---

## 6. Accessibility Contract (WCAG 2.2 AA)

- **Keyboard & Focus**:
  - Global `:focus-visible` ring (`2px solid var(--focus)`, `outline-offset: 3px`).
  - Pressing `Escape` dismisses the topmost open dropdown (`details.export[open]`), utility drawer, or inline panel and restores keyboard focus to the triggering control.
  - Native `<dialog>` modals preserve native Escape closing and backdrop isolation.
- **Minimum Target Size (SC 2.5.8)**: All interactive buttons, swatches (`.oshi-swatch`), and icon controls meet `≥ 24px × 24px` (primary controls `≥ 39px` height).
- **Non-Color Redundancy**: Flagged cues, fast CPS badges, lyrics segments (`♪`), and manga bubble states combine icons/line-styles with color.
