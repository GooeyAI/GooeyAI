# Beyond Accuracy local assets

The scroll article and `/beyond-accuracy?presenter` load without external images,
fonts, stylesheets or APIs. Sources and the closing link are outbound links, not
resources fetched by the page. Workflow and case-study cards use sourced text.

- `gooey-logo.png` is the unchanged official wordmark from
  `sovereign-scrolly-page:static/sovereign/assets/gooey-logo.png`. The favicon
  variants are from the repository’s `static/` directory.
- `gooey-qr.svg` was generated locally with Python `qrcode` and points to
  `https://gooey.ai`.
- `vendor/bootstrap-5.2.3.min.css` is the Bootstrap 5.2.3 distribution stylesheet
  with only its source-map reference removed. Its MIT license is in
  `vendor/bootstrap-LICENSE`.
- `vendor/fontawesome/` is Font Awesome Free 6.7.2 (`all.min.css` plus the
  solid, regular, brands and v4-compatibility woff2 files), replacing the app’s
  CDN kit on this route. Icons are CC BY 4.0, fonts SIL OFL 1.1, code MIT; see
  `vendor/fontawesome/LICENSE.txt`.
- The shared Inter and Domine font files and their SIL Open Font Licenses are
  in `gooey-gui/app/styles/fonts/`.
