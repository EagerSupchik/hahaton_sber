# Prototype Instructions

## Agreed product direction

- Web UI only. Use the course navigation, restrained typography, and profile-specific palettes. Keep explanatory labels in the UI only where they help the learner act.
- Russian interface. The topic library opens first. Keep the tutor inside the shared platform layout. Show only the dashboard, topics, assessments, and free chat in the main sidebar. The menu button collapses that sidebar on desktop and opens it on mobile.
- No answers, solution formulas, definitions, or hidden model assessments in tutor messages.
- Generate every tutor question, including opening questions and simplification. Allow concise acknowledgements and moderate guidance. Block explicit answers, key transformations, and substantive mathematical errors. When a candidate is rejected, ask the model for a brief hint and display it as a normal reply if it passes. If both attempts are rejected, retain the learner's message and offer to continue. A generation outage leaves the draft retryable. The demo login seeds the two case statements in its own account.
- Frontend owner: Илья. This checkout is the website. The team coordinates the .NET desktop client, Telegram client, and model work separately.
- Free chats use only their own conversation. Topics share relevant context for the same account and own their assessment history. Topics have no subfolders in the UI. Opening the assessments tab lists saved work. Create assessments only after a tutor offer and learner confirmation.
- Keep account, topic, progress, and assessment data authoritative on the backend. Use SVG interface icons and consistent mathematical rendering across chat and assessment views.
- Present the problem in the chat as a plain instruction followed by a large, centered formula. Keep the exercise free of cards and borders. The composer supports solution attachments and uses equal-size attach and hint controls. For topic chats, ask what to practise first and allow changing the subtopic in the composer.
- Put the learner's name in the top bar. Render the main exercise expression with KaTeX. Keep contextual conditions in the instruction and messages as plain text. Leave learner messages unlabeled.
- Start with questions about observations and the learner's own reasoning. Offer more specific prompts only after repeated requests for help and keep the solution steps with the learner. Use compact, consistently sized radio inputs in assessment forms.
- Keep the API contract in ../docs/API.md stable. Coordinate model and API changes with Павел using INTEGRATION.md.

Run the local server yourself and open the preview in the browser available to this environment. Do not give the user server-start instructions when you can run it.

Before making substantial visual changes, use the Product Design plugin's `get-context` skill when the visual source is unclear or no longer matches the current goal. When the user gives durable prototype-specific design feedback, preferences, or decisions, record them in `AGENTS.md`.

When implementing from a selected generated mock, treat that image as the source of truth for layout, component anatomy, density, spacing, color, typography, visible content, and hierarchy.

Build app UI in `src/`. Keep `.openai/hosting.json`, `worker/index.js`, `scripts/prepare-sites-build.mjs`, and `tests/sites-worker.test.mjs` intact so the same local prototype can be handed to Sites. Before a Sites handoff, run `npm run build` and `npm run test:sites`; the build must leave `dist/client/index.html`, `dist/server/index.js`, and `dist/.openai/hosting.json`.
