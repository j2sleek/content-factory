# Brand Assets

The Africa Startup Ledger visual identity.

## Palette

| Token | Hex | Use |
|---|---|---|
| Ink | `#071A2B` | Backgrounds, end cards, dark type |
| Gold | `#E8B44A` | Primary accent, wordmark, subscribe button |
| Ivory | `#F6EEDC` | Body type, secondary strokes |
| Teal | `#1C9C8F` | Crossbar, handle, secondary accent |

## Files

| File | Use |
|---|---|
| `logo-mark.svg` | Primary tile mark, 1024×1024. |
| `logo-mark-1024.png` | YouTube avatar and social profile. |
| `logo-mark-2048.png`, `logo-mark-4096.png` | High-resolution exports. |
| `logo-mark-transparent.svg` | Mark with no background, for dark footage. |
| `logo-mark-transparent-1024.png` | Transparent PNG overlay. |
| `logo-mark-mono-ink.svg` | Single-colour mark for light backgrounds. |
| `logo-mark-mono-ivory.svg` | Single-colour mark for dark photography. |
| `logo-horizontal.svg` | Primary horizontal lockup, 2400×800 viewBox. |
| `logo-horizontal-4096.png` | 4096 px wide export for title cards/banners. |
| `logo-stacked.svg` | Square stacked lockup, 1600×1600 viewBox. |
| `logo-stacked-2048.png` | 2048×2048 export for posts/end cards. |
| `end-card.svg` | 16:9 end-card master. |
| `end-card-1920x1080.png` | 1080p end card. |
| `end-card-3840x2160.png` | 4K end card. |

## Usage notes

- Keep clear space around the mark equal to at least the width of the gold left leg.
- Do not stretch, rotate, recolour the gold/teal strokes, or add a second outline.
- On busy photography, use the mono ivory mark or the ink tile.
- On light backgrounds, use the mono ink mark.
- The end card already includes the subscribe button; do not add a second competing CTA.
- Fonts are Inter with DejaVu Sans as a fallback. Install Inter for exact rendering.

## Re-render

```bash
cd assets/brand
rsvg-convert -w 1024 -h 1024 logo-mark.svg -o logo-mark-1024.png
rsvg-convert -w 4096 logo-horizontal.svg -o logo-horizontal-4096.png
rsvg-convert -w 2048 logo-stacked.svg -o logo-stacked-2048.png
rsvg-convert -w 1920 -h 1080 end-card.svg -o end-card-1920x1080.png
rsvg-convert -w 3840 -h 2160 end-card.svg -o end-card-3840x2160.png
```
