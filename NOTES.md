# Beyond Accuracy · talk page

From `gooey-gui`, run the usual dev server:

```sh
npm ci
PORT=3000 REDIS_URL=redis://localhost:6379 npm run dev
```

Open [localhost:3000/beyond-accuracy](http://localhost:3000/beyond-accuracy). The page scrolls normally, with section links under the title. All content is present on load. The entrance effects play once per visit and are disabled under reduced motion.

- **F** toggles fullscreen. **N** and **T** open a separate window for speaker notes and a timer. The notes follow the scroll position, and the timer starts at the first scroll. Use the laptop display for this window if you’re projecting.
- Tab to the EcoCost example picker, the conversation-turns slider, the target-language control and the self-run switch to use them from the keyboard.
- The EcoCost section renders the product’s own “Run Cost & Environment Impact” panel (`EcoImpactPanel` from `EcoModal.tsx`) offline. Its data in `ecocost-runs.json` is the unmodified `ecocost.estimate()` output (ecocost 0.2.14, method 0.3.0) for the two published runs. External sources and the Gooey.ai link require a connection only if opened.

## Content and components

Edit copy, sources, estimates, model facts and speaker notes in `gooey-gui/app/components/BeyondAccuracyTalk/article-content.ts`.

- Reused: the EcoCost impact panel and its styles, which were extracted from `EcoModal` without behaviour changes; Font Awesome icons, vendored locally; and the Gooey theme’s typography, colors, spacing and radii. The entrance effects use the recipe workspace’s easing.
- New components: the hero scorecard, the Agent-first work section, the leaderboard columns graphic, the sovereignty pillars, and the sourced model selection exercise. The model exercise filters on self-run availability rather than inventing comparable scores.
- Sources on the page include Gooey.ai’s EcoCost and sovereignty articles (the essay lives at `gooey.ai/sovereignty`), OpenAI’s Digital Green case study and model documentation, and AI4Bharat’s IndicTrans2 model card. The displayed EcoCost runs are different workloads; don’t infer a model ranking from their energy values.
- Brand assets: the unchanged official Gooey wordmark, repository favicons, and the locally generated Gooey.ai QR code. See `gooey-gui/public/talk-assets/README.md` for provenance. No provisional images or client logos are used.

## Local checks

Run `npm test` and `npm run typecheck` from `gooey-gui`. With the dev server running, test Chrome with external requests blocked:

```sh
TALK_URL=http://localhost:3000/beyond-accuracy \
CHROME_PATH="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" \
node scripts/check-talk.mjs
```

Omit `CHROME_PATH` if Puppeteer’s Chromium is installed.
