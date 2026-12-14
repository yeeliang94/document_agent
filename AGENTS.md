# Working on Document Agent

- **Taste:** before any building, writing, design, architecture, agent-prompt or analysis work, read `~/.agents/taste/README.md` and the file it names for that work. It holds the owner's principles; this project's own files win where they are more specific. If that folder is not on this machine, say so and continue with this project's files.
- **Ask before adding a setting.** For each new feature switch or limit, ask the owner first: a setting on the Settings page, or a fixed default the app decides? Prefer a fixed default when the app can decide well by itself.
- **No hidden settings.** Every feature switch and limit that is a setting is a Settings value (`app/app_settings.py`) with a control on the Settings page (`web/pages.js`, `settingsPage`). `tests/test_settings_controls.py` fails when one has no control. `.env` holds only secrets and the endpoint.
- **Read `DESIGN.md` before any front-end work**: any screen, popover, dialog, CSS or prototype HTML. It holds this app's colours, type, spacing and components. If you add a component or change a style value, update `DESIGN.md` in the same change.
- **Screens start as a prototype** that the owner approves before the app code changes.
- **Plans** live in `docs/`; the current one is `docs/PLAN-IMPROVEMENTS.md`. Mark a step done only after its Verify line has been checked.
- **Browsers:** Chrome and Edge on desktop only. Features they support need no fallback, and Firefox or Safari problems are out of scope.
