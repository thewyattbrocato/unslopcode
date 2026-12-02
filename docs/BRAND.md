# Brand

How unslopcode looks, in one page. The aim is a plain, calm identity that never needs a font download, an
image host or a third-party logo, and that stays readable in light and dark.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../assets/brand/wordmark-dark.svg">
  <img src="../assets/brand/wordmark.svg" alt="unslopcode wordmark: the mark, then the name" width="360">
</picture>

## Files

| File | What it is |
|---|---|
| [`assets/brand/mark.svg`](../assets/brand/mark.svg) | The mark alone: a dark rounded square holding three code lines, the middle one in mint (the rule you chose to keep). Also as [`mark.png`](../assets/brand/mark.png), 512 by 512. |
| [`assets/brand/wordmark.svg`](../assets/brand/wordmark.svg) | The mark and the name on a light background. |
| [`assets/brand/wordmark-dark.svg`](../assets/brand/wordmark-dark.svg) | The same on a dark background. |
| [`assets/brand/social-preview.svg`](../assets/brand/social-preview.svg) | The 1280 by 640 preview image for link cards. Also as [`social-preview.png`](../assets/brand/social-preview.png), because a repository host takes a raster image for its preview. |
| [`assets/how-it-works.svg`](../assets/how-it-works.svg) | The diagram on the README. It follows the system's light or dark setting. |

Every image is a hand-written SVG with a `viewBox`, a `title` and a `desc`, no script and no outside address.
The two PNG files are renderings of their SVG; the SVG is the source.

## Palette

Eight colours and two border colours. Each one has a job; do not add a ninth. The one-page site (`site/`, built from the README by `scripts/build_site.py`) follows these palettes and this type stack and adds no colour.

| Name | Hex | Job |
|---|---|---|
| Ink | #14212B | Text on light backgrounds; the dark background; the mark's tile |
| Paper | #FAFAF7 | The light background; text on dark backgrounds |
| Card | #FFFFFF | A raised surface on a light background |
| Night | #1C2B36 | A raised surface on a dark background |
| Slate | #52606D | Secondary text on light backgrounds |
| Mist | #A9B8C4 | Secondary text on dark backgrounds |
| Teal | #0F766E | The accent on light backgrounds: links between steps, badges, the name's last word |
| Mint | #5EEAD4 | The accent on dark backgrounds |
| Line | #D3DAE0 | A border on light backgrounds (not text) |
| Night line | #3A4C59 | A border on dark backgrounds (not text) |

### Contrast

Text must reach at least 4.5 to 1 against what it sits on (WCAG 2.x, level AA, normal-size text). Every pair
the images use is below. A test recomputes each ratio from the hex values in this page and from the fills in
the SVG files, and fails if a pair drops under 4.5 or if a number here is wrong.

| Use | Text | Background | Ratio |
|---|---|---|---|
| Body text, light | Ink #14212B | Paper #FAFAF7 | 15.7:1 |
| Body text on a card, light | Ink #14212B | Card #FFFFFF | 16.4:1 |
| Secondary text, light | Slate #52606D | Paper #FAFAF7 | 6.2:1 |
| Secondary text on a card, light | Slate #52606D | Card #FFFFFF | 6.5:1 |
| Accent text, light | Teal #0F766E | Paper #FAFAF7 | 5.2:1 |
| Accent text on a card, light | Teal #0F766E | Card #FFFFFF | 5.5:1 |
| Number on a badge, light | Paper #FAFAF7 | Teal #0F766E | 5.2:1 |
| Body text, dark | Paper #FAFAF7 | Ink #14212B | 15.7:1 |
| Body text on a card, dark | Paper #FAFAF7 | Night #1C2B36 | 13.9:1 |
| Secondary text, dark | Mist #A9B8C4 | Ink #14212B | 8.1:1 |
| Secondary text on a card, dark | Mist #A9B8C4 | Night #1C2B36 | 7.1:1 |
| Accent text, dark | Mint #5EEAD4 | Ink #14212B | 11.1:1 |
| Accent text on a card, dark | Mint #5EEAD4 | Night #1C2B36 | 9.8:1 |
| Number on a badge, dark | Ink #14212B | Mint #5EEAD4 | 11.1:1 |

Teal on Ink is 3.0 to 1, so it is never used for text on a dark background; Mint is.

## Typeface

One choice: the system interface sans-serif stack, and nothing is downloaded.

```
system-ui, -apple-system, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif
```

Names and titles are bold (700), everything else regular (400). Code in a README or a page is set by the
reader's own monospace font; this brand does not pick one.

## Using the mark

- Clear space: keep a margin of one quarter of the mark's width free of text and other shapes on every side
  (16 px around a 64 px mark).
- Smallest size: 16 px wide for the mark, 120 px wide for the wordmark.
- Use the mark and the wordmark as drawn. Do not recolour, stretch, rotate, outline, add a shadow or put a
  second mark inside the tile.
- On a light page use `wordmark.svg`; on a dark page use `wordmark-dark.svg`. The mark works on both.
- No stock imagery, no emoji, no logo that is not ours.

## Spacing

One base unit of 8 px; sizes are 4, 8, 16, 24, 32 and 48. Boxes in the diagram are 260 by 124 with a 12 px
corner, 60 px apart.

## Voice

Plain words and short sentences. Say what it does and what it does not. A claim carries its evidence or is
not made; the [testing page](TESTING.md) says what is proven and what is not.
