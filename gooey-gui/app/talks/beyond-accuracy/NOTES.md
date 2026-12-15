# Beyond Accuracy — talk page notes

"Beyond Accuracy: Sovereignty and the True Cost of AI" — Anish Saxena (Gooey.ai),
User & Agents Bengaluru, 19 Dec 2026.

## Run it

```bash
cd gooey-gui
npm run dev          # or the Procfile's `ui` process: PORT=3000 npm run dev
```

Open **http://localhost:3000/talks/beyond-accuracy** in Chrome or Edge (Firefox 126+ also
works; the stage scales with CSS `zoom`). Press **F** for fullscreen.

The page needs only the gooey-gui dev server: no Python backend, no redis, no network.
Fonts (Inter, Domine) and icons (Font Awesome Free) are bundled. The URL keeps your
place (`#section.build`), so a reload stays on the same step.

## Keys

| Key | Does |
| --- | --- |
| → · Space · PageDown | next build, then next section |
| ← · PageUp · Backspace | previous build / section |
| Home / End | first / last section |
| N | speaker notes (hidden by default) |
| T | timer (starts when you first leave the title) |
| O | overview grid — arrows to move, Enter to jump, O / Esc to close |
| F | fullscreen |
| B | demo's backup screenshot (jumps to the demo section from anywhere) |

Keys inside a section (← / → always navigate, so a clicker never gets stuck):

| Section | Keys |
| --- | --- |
| 3 Hidden costs | ↑ / ↓ pick a model · H / K Hindi / Kannada |
| 6 AC showroom | 1 / 2 record the room's vote |
| 8 ISEER | ↑ / ↓ move the slider · L switch temperature ↔ language |
| 10 Defaults | ↑ / ↓ turn the thermostat |
| 11 Live demo | Enter opens the demo URL in a new tab |
| 12 AI star label | 1–3 task · E / H / K language |

Everything is also clickable, and Tab reaches every control in the section on stage.

**Note:** the speaker-notes panel draws on the same screen as the talk. Open it only while
the projector shows something else, or read notes from a second copy of the page in
another window. The two windows don't sync.

## Change the demo URL

Edit `sections.demo.url` in `talk-content.ts` (currently a `// TODO` placeholder,
`http://localhost:3000/`). Replace `demo-fallback.svg` (same folder) with a real
screenshot. Any image type works: keep the file name, or change the import in
`sections/closing.tsx`.

## Where things live

All copy, numbers, sources, TODO data and speaker notes are in **`talk-content.ts`**.

| File | What |
| --- | --- |
| `route.tsx` | Remix route `/talks/beyond-accuracy` (registered in `remix.config.js`) |
| `BeyondAccuracyTalk.tsx` | the page: the 13 sections, in order, and their build counts |
| `TalkDeck.tsx` | presentation engine: keys, builds, hash, notes, overview, timer, progress, fit-to-screen |
| `sections/opening.tsx` | 1 Title · 2 Which model? · 3 Hidden costs · 4 Scale · 5 Turn |
| `sections/airConditioners.tsx` | 6 Showroom · 7 Label anatomy · 8 ISEER · 9 Timeline · 10 Defaults |
| `sections/closing.tsx` | 11 Live demo · 12 AI star label · 13 Close |
| `talk.css` | route-scoped styles; design-system tokens only |

## Components reused

| From | Used for |
| --- | --- |
| `ModelRow` (`app/components/ModelPicker.tsx`) | the model list in sections 2, 3, 13 |
| `RegionChips`, `EcoChip` (same file) | flag chip in 3; CO₂e chip in 10 (13 gets both through `ModelRow`) |
| `.gooey-model-picker-header`, `.gooey-model-list-overline` | picker dialog header and list overline |
| `.gooey-model-trigger` (+ `-label`, `-end`, `.gooey-model-divider`) | the picker trigger in 10 |
| `.gooey-model-segmented` | Hindi/Kannada (3), Temperature/Language (8), task & language (12) |
| `.gooey-model-chip` | badges: accuracy, "Your pick", "Default", lessons, TODO / Illustrative marks, timer |
| `.gooey-model-btn`, `.gooey-model-btn-primary` | thermostat ± buttons; "Open the live demo" |
| `.gooey-eco-stat` (+ `-label`, `-value`, `.gooey-eco-green`) | stat cards in 3 and 8 |
| `formatWh`, `flagEmoji` (`app/components/ecoScale.ts`) | energy readouts, label flags |
| Design-system range slider (`app.css`, `.gooey-ds-page` scope) | ISEER slider |
| `.gooey-ds-page` scope | Inter UI face, design-system form controls |

Tokens used, all from `app/styles/app.css`: `--gooey-ink`, `--gooey-ink-muted`,
`--gooey-bg-page`, `--gooey-surface-50/100/200`, `--gooey-line-soft/default/strong`,
`--gooey-row-selected`, `--gooey-accent`, `--gooey-brand`, `--gooey-warn`,
`--gooey-status-running(-ink/-bg/-line)`, `--gooey-status-warn(-bg/-line)`,
`--gooey-status-error(-bg)`, `--gooey-font-ui`, `--gooey-font-heading`,
`--gooey-text-xs…2xl`, `--gooey-leading-*`, `--gooey-weight-*`, `--gooey-tracking-caps`,
`--gooey-space-1…6`, `--gooey-radius-xs…full`, `--gooey-control-height`.

Sizing: the stage is laid out at 960×540 and zoomed to fit (2× on 1920×1080), so the
tokens are used as-is. Body text (`--gooey-text-base`) reads as 32px, lead and captions
(`--gooey-text-lg`) as 40px, headings (`--gooey-text-2xl`, Domine) as 64px. Chips and
source lines are smaller, 24–26px.

## New components (composed from existing primitives)

- **`TalkDeck`**: presentation engine, plus `Build`, `useSectionKeys` and the
  notes/overview panels.
- **`StarLabel`** and **`Stars`**: the Indian star-label style card, shared by sections 7, 9
  and 12.
- **`TalkModelList`**: a picker list pane of `ModelRow`s with a score column; rows slide
  when re-sorted.
- **`ClimateChart`**: SVG lab-vs-real chart, temperature or language axis.
- **`QrCode`**: SVG QR code, generated in the browser.
- **Section widgets**: `AcCard`, `ScaleBar`, the thermostat dial (section 10).
- **`useCountUp`**: the animated ₹ counters.

## New tokens and shared-file changes

- **New motion tokens** in `app/styles/app.css`: `--gooey-ease-out`,
  `--gooey-motion-fast` (150ms ease) and `--gooey-motion-base` (280ms). They're named from
  values the CSS already repeated.
- **`app/styles/app.css`**: Inter and Domine are now self-hosted from `app/styles/fonts/`.
  These are the same Google Fonts woff2 files (SIL OFL). This also changes the main app:
  the fonts now come from the build, not fonts.gstatic.com.
- **`app/root.tsx`**: a route with `handle: { offline: true }` skips the Font Awesome CDN
  stylesheet. No other route sets it.
- **`app/components/ModelPicker.tsx`**: `ModelRow`, `ModelIcon`, `RegionChips`, `EcoChip`
  and `Price` are now exported. Side effect: `components/index.ts` re-exports them, so the
  dynamic renderer could resolve those names. Nothing renders them from Python.
- **`remix.config.js`**: registers the route.
- **New npm dependencies**:
  - `@fortawesome/fontawesome-free@6.7.2`: the same version the CDN link loads.
  - `qrcode-generator@1.4.4`: MIT, no dependencies.

## TODO data (all in `talk-content.ts`, each marked `// TODO`)

While `showTodoMarks: true`, sections that use TODO data show a small "TODO data" chip
in the bottom-right corner. Set it to `false` once the data is real.

- **`models[]`** (6 placeholder models, sections 2, 3, 10, 12, 13). For each: `label`,
  `creator`, `accuracy`, `inrPer1k`, `whPer1k`, `quality.en/hi/kn`, `builtIn`,
  `countryCode`, `controlledBy`, `sovereignty` (1–5), `price`, `co2e`.
- **`ratingBands`**: the cut-offs that turn quality, ₹ and Wh into 1–5 stars (12, 13).
- **`sections.aiLabel`**:
  - `tasks[].tokenFactor` and `qualityFactor`: how a task scales cost, energy and quality.
  - `modelIds`: which 3 models get labels.
  - `assumptions`: the line under the labels.
- **`sections.close.language` / `task`**: which label the closing list is re-sorted by.
  Currently Kannada / customer support.
- **`sections.demo.url`** and **`demo-fallback.svg`**: the live demo URL and the backup
  screenshot (currently a drawn placeholder).

## Illustrative numbers (labelled "Illustrative" on screen)

- **AC showroom (6)**:
  - price ₹38,000
  - 1,400 vs 800 kWh/year
  - tariff ₹8/kWh
  - 10-year horizon

  The speaker notes say to call these illustrative out loud.
- **Label anatomy (7)**: 800 kWh/year and the validity dates. The ~1,600 hours figure is
  sourced.
- **ISEER (8)**: both curves, i.e. `iseer.temperature.real` and
  `iseer.language.points`.
- **Scale (4)**: the bar lengths for "today" and Japan. Only 945 TWh is a number. Japan
  is drawn just short of it, as the IEA's "slightly more than" implies. "Today" is drawn
  below half, as "more than double" implies.

## Sourced facts (in `talk-content.ts` → `sources`)

- BEE voluntary star labels for fixed-speed room ACs in 2006; mandatory from 12 Jan
  2009. Source: PIB, Ministry of Power.
- ISEER voluntary for inverter ACs in June 2015; mandatory from 1 Jan 2018; accounts for
  India's varying temperatures. Source: PIB.
- 24°C default setting mandatory from 1 Jan 2020. Source: PIB.
- The label's annual kWh assumes ~1,600 hours of cooling a year. Source: Down To Earth /
  CSE.
- Under 2026 norms an older 5-star corresponds to 4-star. Source: BEE norms, via
  manufacturers.
- Data-centre electricity is projected to more than double to ~945 TWh by 2030, slightly
  more than Japan's total today; AI is the main driver. Source: IEA, Energy and AI (2025).

## Checked

- Playwright at 1920×1080 with every non-localhost request blocked: stepped through all
  13 sections and every build using only the keyboard. Also exercised N, T, O (with
  arrow and Enter jump), B, and the section keys.
- Zero console errors or warnings and zero external requests, with and without
  `prefers-reduced-motion`.
- `npm run build`, `tsc` and `vitest` pass.

**Caveat:** flag emoji (section 12 labels, region chips) need an emoji font; Windows shows
letter pairs instead of flags.
