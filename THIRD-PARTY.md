# Third-party software

This repository contains no third-party code, fonts, images or data. Everything in it is under the MIT licence in LICENSE.

## Optional, not included

- **Playwright** (https://github.com/microsoft/playwright), Apache License 2.0. `npm install` downloads it into `node_modules/` when you want pictures; `server/shoot.mjs` uses it to open the page in Chromium and take the picture. It is not part of this repository.
- **Chromium**, downloaded by `npx playwright install chromium` under its own licences. It is not part of this repository.

## Made here

- `docs/note-box.png` is a screenshot of the demo page in this repository with the panel open, taken with Playwright.
