# Optional browser regression

The 200 unittest cases do **not** require a browser. These scripts are optional
real-browser checks and require Playwright/Chromium; they are not installed by
the normal Python-only startup path.

```bash
python3 -m venv .runtime/browser-venv
.runtime/browser-venv/bin/pip install -r tests/browser/requirements.txt
.runtime/browser-venv/bin/python -m playwright install chromium

# v0.2 main SPA: M1 map, M3 recon/move, M4 battle, replay read-only, settings
.runtime/browser-venv/bin/python tests/browser/v2_flow.py

# v1 compatibility page, if it is intentionally retained
```

On a machine with Chromium already installed, set `PLAYWRIGHT_BROWSERS_PATH`
to that cache. The script starts its own temporary server and data directory;
it never touches the user's campaign.

`v2_flow.py` checks replay read-only controls, battle result cards, force
selection, spectator AI action, settings storage, objectives and the main
navigation. The base `python3` environment used for the unit suite does not
include Playwright; run the commands above in the browser venv.

#The old v1 page has been moved out of `static/` to `archive/v1/`; it is not
served by the application and has no browser regression.
