# Visual QA

final result: blocked

- Source visual truth: first displayed generated image in this conversation, green/ivory «Шаг» desktop UI, selected by the user. No local image file was supplied.
- Implementation: web/src/App.jsx and web/src/styles.css; no rendered screenshot available.
- Target viewport: desktop approximately 1440 × 1024 and mobile 390 px. Source displayed image: 1487 × 1058 px. Implementation pixel dimensions/density normalization: unavailable until rendered capture.
- State: actual new session, with an initial tutor question. Source shows an ongoing example conversation; never insert a canned solved conversation into a real student session to imitate the mock.
- Full-view/focused comparison evidence: blocked; cannot claim fidelity from source code alone.
- Browser interactions and console checks: not yet performed.

## Blocker

The Product Design starter was initialized. npm install --offline failed because yallist@3.1.1 is missing from the available cache. A normal prefer-offline install failed with ENOTFOUND registry.npmjs.org. No frontend build or browser verification has been completed. Local HTTP client connections are also denied by the execution sandbox (WinError 10013).

## Required checks after dependencies are available

1. Fonts/typography: compare Georgia headings and Arial body against the source; verify line wrapping.
2. Spacing/layout: compare sidebar width, heading, MathML task, conversation and persistent composer at matched viewport/state.
3. Colors/tokens: check forest-green foreground, ivory background and muted message surfaces, focus/disabled contrast.
4. Image/asset fidelity: source contains no raster illustrations; MathML is exact mathematical content, avatars are letter labels. Check the intentionally simplified navigation without chat icons.
5. Copy/content: real session questions come from API, no hardcoded answer transcript. Verify all states in Russian.
6. Test new/custom task, recent-session restore, sending, simpler question, loading/error/retry, completion, keyboard and mobile overflow. Check browser console.
7. Capture source and implementation in one comparison input, fix P0/P1/P2 issues, recapture before changing final result to passed.

Owner: Лёша; independent reviewer: Егор. No visual acceptance is claimed.

