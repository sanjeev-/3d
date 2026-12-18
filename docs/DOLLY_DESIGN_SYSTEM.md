# Dolly — "Loop" design language

Design rules for **Dolly**, a 2D/3D animation tool built around modal editing (Object, Edit, Pose, Draw), like Blender. Follow this file for any screen, component, page or asset you make for Dolly.

**Brand feel:** fast, colorful, sophisticated. Black and white like a sheep, mostly a whiter off-white, a range of warm grays, and **one** pop color: a golden, reddish orange (marigold) like warm skin tones in golden-hour film.

**The idea in one line:** a clean, minimal, modern interface where **one hand-drawn black line is allowed to misbehave**. Curls and loop-de-loops show motion, selection and waiting. Everything else stays flat, quiet and fast.

---

## 1. The four laws (never break these)

1. **One doodle per view.** A screen, panel, card or dialog gets **at most one** curly, hand-drawn line. If two want in, the less important one becomes a straight line or goes away.
2. **Lines, never fills.** Doodles are ink strokes only: about 2 px, round caps, round joins, `fill: none`, color `#121211`. Never fill a doodle, never color it, never put it behind text, never use it as a background pattern or texture.
3. **Circle the take.** The selected item (current mode, chosen option, active take) is shown by a **hand-drawn circle** around it, like a director circling the good take on a camera report. The text inside also turns ink and bold.
4. **Marigold is a dot.** The pop color appears almost only as a **dot or small solid mark**: the current frame, recording, the dot on the primary button, the selected keyframe, Dolly's cheek pixel. Never use marigold for large backgrounds, body text, borders of big areas or decoration.

When in doubt: remove the doodle, keep the grid.

---

## 2. Color

### Tokens

| Token | Hex | Role | Contrast on paper |
|---|---|---|---|
| `paper` | `#FBFBF9` | Main background. **About 70% of every screen.** Also the canvas and viewport. | base |
| `sheet` | `#FFFFFF` | Panels, the editor window, fields, chips, keycaps | 1.0 : 1 (separate with a hairline) |
| `mist` | `#EEEDE9` | Quiet fills: selected tool button, secondary chips, inactive track | — |
| `chalk` | `#DEDCD7` | Hairlines and borders (1 px), ground lines, slider tracks | 1.3 : 1, decoration only |
| `pencil` | `#B9B6AF` | Future/dashed paths, inactive keyframes, ticks, disabled marks | 2.0 : 1, never for text |
| `lead` | `#6B6862` | Secondary text, labels, captions, unselected modes | 5.4 : 1 ✓ |
| `graphite` | `#3A3935` | Body text, notes | 11.2 : 1 ✓ |
| `ink` | `#121211` | Headings, primary text, every doodle, Dolly's outline and sunglasses, primary button fill | 18.1 : 1 ✓ |
| `marigold` | `#D47A3E` | **Dots only** (see law 4) | 3.0 : 1, never for text |
| `marigold-700` | `#A0531F` | The only way to write text "in marigold": frame numbers, small highlighted labels, rule numbers | 5.4 : 1 ✓ |
| `blush` | `#F8E4D4` | Rare soft tint (a highlighted row). Use sparingly or not at all. | — |

### Proportions on a typical screen

- **70%** paper and sheet (off-white and white)
- **20%** warm grays (mist, chalk, pencil, lead)
- **8%** ink
- **2%** marigold

If marigold covers more than a few dots on a screen, something is wrong.

### Contrast rules

- Body and label text: use `ink`, `graphite` or `lead` only. `lead` is the lightest allowed text color; it passes on paper and white (5.4–5.6 : 1) but only just on `mist` (4.7 : 1), so don't go lighter on gray fills.
- Text on ink (primary button): white `#FFFFFF`, 18.7 : 1.
- If anything ever sits on a marigold fill, its text must be `ink` (5.9 : 1), never white (3.2 : 1 fails).
- `pencil`, `chalk` and `marigold` are never used for text.
- Never tell two states apart by color alone: pair marigold with a shape or position change (a dot, a circle, bold text).

---

## 3. Typography

Google Fonts:
```html
<link href="https://fonts.googleapis.com/css2?family=Bricolage+Grotesque:opsz,wght@12..96,400..800&family=Hanken+Grotesk:wght@400;500;600;700&family=Fragment+Mono&family=Caveat:wght@500;600&display=swap" rel="stylesheet">
```

| Role | Font | Weight | Notes |
|---|---|---|---|
| Display / headings | **Bricolage Grotesque** | 600–700 | Tight tracking: −0.065em at 200 px, −0.05em at 60 px, −0.03em at 20–40 px. Line height 0.82–1.0 for big titles. |
| Interface / body | **Hanken Grotesk** | 400, 500, 600 (700 only for the selected mode) | 14–17 px, line height 1.45–1.55. Plain and even, so the doodle gets the attention. |
| Values, timecode, hex, labels | **Fragment Mono** | 400 | 11–13 px for labels, 20–30 px for big timecode. |
| Hand notes **only** | **Caveat** | 600 | 22–32 px, `graphite`, lowercase, a few words. Only for annotation-style notes (comments on the canvas, margin notes like "the only color"). **Never** for buttons, menus, labels, headings or UI chrome. At most one per view. |

Type scale (px): **200 · 62 · 38 · 22 · 20 · 17 · 15 · 14 · 13 · 12 · 11**

- Section headings: Bricolage 38 / 600, with a 1 px `chalk` line under the heading row.
- Card or panel titles: Bricolage 20–22 / 600.
- Small mono labels sit above values: Fragment Mono 12, `lead`.

---

## 4. Layout, spacing and shape

- **Grid:** 12 columns, 32 px gutters (48 px between big side-by-side sections).
- **Page padding:** 64 px. **Gap between major sections:** 72 px. Inside sections: 24–28 px.
- **Radius:** pills (`999px`) for buttons, chips and toggles; 12 px for inputs; 9 px for keycaps; 14 px for tool buttons; 16 px for swatches and viewports; 20 px for windows and panels.
- **Borders:** 1 px `chalk` (`#DEDCD7`) or inset `box-shadow: inset 0 0 0 1px #DEDCD7`. Inner dividers can use `#EEEDE9`.
- **Shadows:** none. Hierarchy comes from paper vs. white, hairlines and space.
- **Whitespace is part of the style.** Prefer more space and fewer boxes. No cards inside cards.
- **No gradients, no glows, no textures, no emoji.**
- Touch targets are at least 44 × 44 px.

---

## 5. Doodles

### Allowed doodles (and only these)

| Doodle | Used for | Spec |
|---|---|---|
| **Loop-de-loop line** | Motion paths, hero illustrations | A line with upright loops (a prolate cycloid). Solid ink for the past, dashed `pencil` (`stroke-dasharray: 1 8`) for the future. Small `pencil` dots along it mark frames. |
| **Hand-drawn circle** | Selection (current mode, chosen swatch or option, circled take) | An uneven loop that overshoots its start a little and doesn't close perfectly. 1.5–1.8 px. Sits around the item, never over its text. |
| **Mini loop row** | Waiting and repeating: loading, "drawing preview", loop playback, the logo mark | 3 small loops in a row, about 30–34 × 12–16 px. Animate by drawing the stroke on, then repeating. |
| **Arc** | Loop-playback range on the timeline | One gentle arc from the in point to the out point, with Fragment Mono labels `in 24` / `out 168`. |

Anything else (squiggle underlines, scribbles, stars, arrows, curly borders, doodled icons, doodles as backgrounds) is **not allowed**. Icons stay simple 1.8 px stroke line icons with round caps.

### Stroke spec

```css
stroke: #121211;
stroke-width: 2px;          /* 1.5 for small UI circles, up to 2.2 for big paths */
stroke-linecap: round;
stroke-linejoin: round;
fill: none;
vector-effect: non-scaling-stroke;  /* when the SVG is stretched to fit a button */
```

### Generating the shapes (use these so every loop looks related)

```js
// Loop-de-loop line (loops stand upright). Returns an SVG path "d".
// x0,y0 = start on the baseline; a = forward speed per radian;
// bmax = loop size (needs bmax > a for real loops); loops = how many.
function loopPath(x0, y0, a, bmax, loops, N = 240) {
  const P = loops + 1, t0 = Math.PI, t1 = 2 * Math.PI * P - Math.PI;
  const pts = [];
  for (let i = 0; i <= N; i++) {
    const t = t0 + (t1 - t0) * i / N, u = i / N;
    let r = Math.min(1, u / 0.18, (1 - u) / 0.18); r = r * r * (3 - 2 * r);
    const b = bmax * (0.25 + 0.75 * r);           // ease in and out of the loops
    pts.push([x0 + a * (t - t0) - b * Math.sin(t), y0 - b * (1 + Math.cos(t))]);
  }
  return 'M' + pts.map(p => p[0].toFixed(1) + ' ' + p[1].toFixed(1)).join(' L');
}
// Examples: hero trail loopPath(10,110,9.2,19,3)   loader loopPath(2,22,4.2,8,3,110)
//           motion path loopPath(30,262,44,72,2)

// Hand-drawn selection circle in a 100 x 42 box (stretch it to the item,
// preserveAspectRatio="none" + vector-effect: non-scaling-stroke).
function handCircle(cx = 50, cy = 21, rx = 45, ry = 16, N = 70) {
  const a0 = -0.6, a1 = 2 * Math.PI + 0.25, pts = [];
  for (let i = 0; i <= N; i++) {
    const a = a0 + (a1 - a0) * i / N;
    const k = 1 + 0.05 * Math.sin(3 * a + 0.7) + 0.05 * (i / N);
    pts.push([cx + rx * k * Math.cos(a), cy + ry * k * Math.sin(a) - 3 * (i / N)]);
  }
  return 'M' + pts.map(p => p[0].toFixed(1) + ' ' + p[1].toFixed(1)).join(' L');
}
```

Selection circle in markup (place it inside a `position: relative` button, sized to the button):
```html
<svg aria-hidden="true" viewBox="0 0 100 42" preserveAspectRatio="none"
     style="position:absolute; left:-4px; top:2px; width:calc(100% + 8px); height:40px; overflow:visible; pointer-events:none">
  <path d="…handCircle()…" fill="none" stroke="#121211" stroke-width="1.6"
        stroke-linecap="round" vector-effect="non-scaling-stroke"/>
</svg>
```

---

## 6. Components

**Buttons** (all pills, min height 44–48 px, Hanken Grotesk 15 / 600)
- **Primary:** `ink` fill, white text, a **marigold 8 px dot** before the label ("● Render shot"). One per view.
- **Secondary:** transparent, 1 px `ink` border, ink text.
- **Text button:** no border, `graphite` text, underline in `pencil`, 5 px underline offset.
- Never make a marigold-filled button.

**Mode switcher** (Object · Edit · Pose · Draw): plain text buttons, no track or box. Unselected = `lead`, weight 500. Selected = `ink`, weight 700, **hand-drawn circle** around it. `Tab` cycles modes; also show the mode in a white pill in the viewport's top-left ("Edit mode").

**Keycaps:** Fragment Mono 13, white, 9 px radius, 1 px `chalk` inset border, min 30 × 30, followed by a `lead` word ("Tab mode", "L loop").

**Text input:** white, 1 px `chalk` border, 12 px radius, 46 px tall, 14 px padding, Hanken 16 ink, with a 14 / 600 label above.

**Slider:** 2 px `chalk` track, 2 px `ink` filled part, solid 20 px `ink` round thumb. Value in Fragment Mono at the right of the label row.

**Toggle:** 44 × 26 pill. On = `ink` with a white knob. Off = `mist` with a white knob.

**Chips:** 34 px pills. White with a `chalk` hairline, or `mist` fill. A status chip leads with a marigold dot ("● Recording keys"). The loading chip leads with the mini loop row ("Drawing preview").

**Keyframes:** dots, not diamonds. 9 px `ink` dot = key. 12 px **marigold** dot = selected or current key. 9 px hollow ring (1.5 px ink) = breakdown or ghost. `pencil` dot = inactive or locked.

**Playhead:** 1.5 px `ink` line with a 10 px `ink` round head. The current key under it is the marigold dot.

**Timeline:** 34 px rows separated by `#F1F0EC` hairlines, track names 14 / 500 (selected track 700), Fragment Mono 11 frame ruler in `lead`, the loop-playback arc above the ruler.

**Panels and windows:** `sheet` white, 1 px `chalk` border, 20 px radius, no shadow. Inspector rows are label (`lead`) on the left and value on the right, with `#EEEDE9` dividers.

**Viewport:** `paper`, 16 px radius, a dot grid (`radial-gradient(#E4E2DD 1.2px, transparent 1.2px)`, 22 px spacing), a `chalk` ground line. Overlays: mode pill top-left, Fragment Mono info top-right ("path · 2 loops · 96 f"). The motion path is the view's one doodle.

**Tool rail:** 44 px buttons with 14 px radius. Active = `mist` fill. Icons are 1.8 px stroke.

---

## 7. Dolly, the mascot

*Updated 2026-12-18. This replaces the original line-drawn sheep.*

- **A pixel-art sheep in sunglasses**, side view, facing right. The sprite is a 21 × 13 grid, rendered with
  `shape-rendering: crispEdges` and never anti-aliased or smoothed. The source is `frontend/src/PixelSheep.tsx`.
- **Colours:**
  - wool: white with an `ink` pixel outline;
  - face and ears: `lead` (warm grey, so the glasses read);
  - sunglasses: an `ink` band with two white glint pixels;
  - cheek: one `marigold` pixel (it counts as a marigold dot);
  - legs: `ink`.
- **The logo** is the sheep standing on a strip of scenery: a `chalk` ground line, far hills and clouds in `chalk`,
  near fence posts and rail in `pencil`, and grass pixels in `lead`. Inside the project top bar, the logo links to
  all projects.
- **Hover is a horizontal dolly shot.** While the logo (or a link around it) is hovered:
  - the sheep walks in place: two leg frames swapped every 180 ms, with a 1 px body bob;
  - the scenery scrolls past behind it in two parallax layers, far at 9 s per loop and near at 3.2 s;
  - the camera tracks with the sheep, so the sheep stays centred while the world moves.
- **Reduced motion:** under `prefers-reduced-motion: reduce`, nothing moves and the sheep simply stands.
- **Not a doodle.** The pixel sheep is a sprite, not a hand-drawn line, so it doesn't count toward the one-doodle
  limit. Keep the rest of the view quiet next to it anyway.
- Don't recolour the wool, don't smooth or outline the pixels with strokes, and don't add accessories beyond the
  sunglasses.
- The favicon is the same sprite (`frontend/public/favicon.svg`).

---

## 8. Motion

- Fast and direct: 120–180 ms for UI changes, ease-out. No bounces, no long fades.
- Doodles **draw themselves on** with `stroke-dashoffset` over 240–400 ms when they first appear (the selection circle draws when a mode is chosen).
- The mini loop row runs only while something is actually loading or looping.
- Under `prefers-reduced-motion: reduce`, show every doodle fully drawn and stop all loops.

---

## 9. Writing style

- Short, plain, warm. Sentence case for labels and buttons ("Render shot", "Not now").
- Filmmaking words are welcome where they're accurate: shot, take, frame, dolly, loop, cut.
- Caveat notes are lowercase and a few words ("nice arc, hold 2 frames").
- No exclamation-mark hype and no emoji.

---

## 10. CSS tokens

```css
:root {
  /* color */
  --paper: #FBFBF9;
  --sheet: #FFFFFF;
  --mist: #EEEDE9;
  --chalk: #DEDCD7;
  --pencil: #B9B6AF;
  --lead: #6B6862;
  --graphite: #3A3935;
  --ink: #121211;
  --marigold: #D47A3E;      /* dots only */
  --marigold-700: #A0531F;  /* marigold text */
  --blush: #F8E4D4;
  --divider: #EEEDE9;

  /* type */
  --font-display: 'Bricolage Grotesque', sans-serif;
  --font-ui: 'Hanken Grotesk', sans-serif;
  --font-mono: 'Fragment Mono', monospace;
  --font-note: 'Caveat', cursive;   /* annotations only */

  /* shape */
  --radius-pill: 999px;
  --radius-input: 12px;
  --radius-key: 9px;
  --radius-tool: 14px;
  --radius-view: 16px;
  --radius-panel: 20px;
  --hairline: 1px solid var(--chalk);

  /* doodle */
  --doodle-stroke: 2px;
  --doodle-color: var(--ink);

  /* space */
  --page-pad: 64px;
  --section-gap: 72px;
  --gutter: 32px;

  /* motion */
  --dur-ui: 150ms;
  --dur-draw: 320ms;
  --ease: cubic-bezier(.2, .7, .2, 1);
}
```

---

## 11. Checklist before you ship a screen

- [ ] At least about 70% of the screen is `paper` or `sheet`.
- [ ] At most **one** doodle in this view, and it's one of the five allowed kinds.
- [ ] Every doodle is an unfilled ink stroke with round caps, not behind text.
- [ ] Marigold appears only as dots or small marks; any marigold text uses `#A0531F`.
- [ ] Exactly one primary (ink + marigold dot) button.
- [ ] The selected mode or option is hand-circled **and** bold ink.
- [ ] Text colors are `ink`, `graphite` or `lead` only, never lighter.
- [ ] Caveat is used only for a short note, at most once.
- [ ] No shadows, gradients, textures or emoji.
- [ ] Touch targets are at least 44 px; reduced motion stops all loops.
