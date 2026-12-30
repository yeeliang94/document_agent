# Document Agent

Local web app where an AI agent turns a folder of source files into a filled Excel workbook. Python, FastAPI, SQLite.

## Run

Python 3.12+. Copy `.env.example` to `.env`, add your API key, then run `./start.sh` (macOS/Linux) or `start.bat` (Windows). Opens at http://127.0.0.1:8003.

## Security

- On its own computer the app needs no sign-in: it answers only that computer, and no other website open in the browser. Other programs and people signed in to the same computer can reach it while it runs.
- To use it from another computer, set `DI_ACCESS_TOKEN` (see `.env.example`) and put HTTPS in front with a reverse proxy that also limits slow and idle connections.
- The data folder holds the documents themselves, unencrypted. Keep it on an encrypted disk.
- Deleting a run removes its files, its history, the copies later runs took of it and the page readings no other run uses. Two things stay: tests a playbook kept from its comments, and its name and goal in the technical log of a later run that was offered it as an example.
- The agent can save documents, tables and pictures, never programs, web pages or ZIPs. A file holding a macro, or a formula that reaches the web, is marked with a warning wherever it can be opened.
- Word files from outside are never opened in Word or LibreOffice on this computer. The app and the agent read their text and pictures instead.

## Tests

```bash
.venv/bin/python -m pytest
```
