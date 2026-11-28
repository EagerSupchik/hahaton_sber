# Prototype Instructions

## Agreed product direction

- Web UI only. Use the course navigation, restrained typography, and profile-specific palettes. Keep explanatory labels in the UI only where they help the learner act.
- Russian interface. The course overview opens first. Keep the tutor inside the shared platform layout.
- No answers, solution formulas, definitions, or hidden model assessments in tutor messages.
- Frontend owner: Илья. This checkout is the website. The team coordinates the .NET desktop client, Telegram client, and model work separately.
- The first tutor screen is an empty chat. Keep demo conversations separate from real practice. The public UI does not label the tutoring method.
- Profiles, themes, attempts, and confirmed exercises can be demonstrated locally. Treat the backend as the authority once real accounts and shared progress are integrated.
- Present the problem in the chat as a plain instruction followed by a large, centered formula. Keep the exercise free of cards and borders. The composer supports solution attachments.
- Keep the API contract in ../docs/API.md stable. Coordinate model and API changes with Павел using INTEGRATION.md.

Run the local server yourself and open the preview in the browser available to this environment. Do not give the user server-start instructions when you can run it.

Before making substantial visual changes, use the Product Design plugin's `get-context` skill when the visual source is unclear or no longer matches the current goal. When the user gives durable prototype-specific design feedback, preferences, or decisions, record them in `AGENTS.md`.

When implementing from a selected generated mock, treat that image as the source of truth for layout, component anatomy, density, spacing, color, typography, visible content, and hierarchy.

Build app UI in `src/`. Keep `.openai/hosting.json`, `worker/index.js`, `scripts/prepare-sites-build.mjs`, and `tests/sites-worker.test.mjs` intact so the same local prototype can be handed to Sites. Before a Sites handoff, run `npm run build` and `npm run test:sites`; the build must leave `dist/client/index.html`, `dist/server/index.js`, and `dist/.openai/hosting.json`.
