# Working on Document Agent

- **Taste:** before any building, writing, design, architecture, agent-prompt or analysis work, read `~/.agents/taste/README.md` and the file it names for that work. It holds the owner's principles; this project's own files win where they are more specific. If that folder is not on this machine, say so and continue with this project's files.
- **Ask before adding a setting.** For each new feature switch or limit, ask the owner first: a setting on the Settings page, or a fixed default the app decides? Prefer a fixed default when the app can decide well by itself.
- **No hidden settings.** Every feature switch and limit that is a setting is a Settings value (`app/app_settings.py`) with a control on the Settings page (`web/pages.js`, `settingsPage`). `tests/test_settings_controls.py` fails when one has no control. `.env` holds only secrets, the endpoint and model, and where the app listens and keeps its data (`app/config.py`).
- **Read `DESIGN.md` before any front-end work**: any screen, popover, dialog, CSS or prototype HTML. It holds this app's colours, type, spacing and components. If you add a component or change a style value, update `DESIGN.md` in the same change.
- **Screens start as a prototype** that the owner approves before the app code changes. Save it in `docs/local/prototypes/` (not in git); older ones are on the `prototypes` branch. The `prototype/` folder is the engine's command line and test packets, not screens.
- **Plans** live in `docs/`; the current one is `docs/PLAN-IMPROVEMENTS.md`. Mark a step done only after its Verify line has been checked.
- **Browsers:** Chrome and Edge on desktop only. Features they support need no fallback, and Firefox or Safari problems are out of scope.

## Run and check

- **Checks:** `.venv/bin/python -m pytest` and `.venv/bin/ruff check .` must both pass before work is done. If pytest or ruff is missing, run `.venv/bin/python -m pip install -r requirements-dev.txt` (`./start.sh` skips it). Leave `ruff format` off: it would rewrite dozens of files you did not touch.
- **On GitHub:** `.github/workflows/checks.yml` runs both on every pull request from a fresh install, and scans for unsafe packages and leaked keys. A failure there that passes here usually means this Mac holds older packages: reproduce it in a new virtual environment, because reinstalling into `.venv` keeps the old ones.
- **See your change:** `web/` edits need only a browser refresh. Python edits need a restart, because `./start.sh` leaves a running server on the old code. `./start.sh --restart` stops any run in progress, so check for one first.
- **Test beside the owner's app:** port 8003 and `data/` hold the owner's real runs. Use your own: `DI_PORT=8013 DI_DATA_DIR=<temp folder> ./start.sh --no-browser`. Repeat both values with `--restart`; without them it restarts the owner's app. On a shared port, a second checkout reports "already running" and shows the other checkout's app.
- **Anything that reaches the model costs money,** using the key in `.env`: runs in the app or in `prototype/sandbox_agent`, improving instructions, tidying tests, dictation and the connection checks. Tell the owner the rough cost before each one.

## Where things are

- A run goes `app/main.py` (API) → `app/runtime.py` (queue) → `app/engine/service.py` (job to engine) → `app/engine/agent.py` (the agent loop). `app/engine/checks.py` checks every save.
- `app/guard.py` is the door every web request passes: host, origin, token, size and the browser protections. A new route needs nothing of its own, except that a WebSocket asks for the token itself (`guard.right_token`).
- Files from outside and from the agent are untrusted. Open a workbook with `app/books.py`, a ZIP with `app/zips.py` and the agent's JSON with `app/safe_json.py`, never with the library directly; `tests/test_hostile_files.py` holds the attacks they stop. Never start another program on this computer with one of these files.
- `web/` is plain JavaScript with no build step: `core.js` holds shared state, `app.js` draws and handles events. Most files in `app/` and `web/` open with a comment saying what they are for; read it before you edit.
- `app/engine/house_style.py` is copied into the agent's sandbox, so it must not import from the app; `tests/test_house_style.py` lists what it may.
