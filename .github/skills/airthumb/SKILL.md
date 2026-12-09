---
name: airthumb
description: Inspect and control connected iPhone and Android devices through AirThumb. Use when asked to open, inspect, test, capture, navigate, tap, type, verify, or automate a mobile app, especially when WDA or ADB is available. Prefer AirThumb's semantic UI tree and element IDs; use direct coordinates or recursive visual grid only when UI accessibility is unavailable.
---

# AirThumb Mobile Control

Use AirThumb as the single client for connected mobile devices. Do not call
WDA, ADB, or device-specific shell commands directly when the equivalent
AirThumb operation exists.

## First Check

1. Ask which device only when the request is ambiguous.
2. Discover daemon and device state:

   ```powershell
   python -m airthumb status --json
   ```

3. A normal command auto-starts a detached local daemon when the local
   connection is refused. Do not start a second daemon while one is ready.
4. If the current directory has no AirThumb config, use the user config,
   `AIRTHUMB_CONFIG`, or a known daemon URL:

   ```powershell
   python -m airthumb status --url http://127.0.0.1:18100 --json
   ```

5. Query the live API contract instead of guessing:

   ```powershell
   python -m airthumb api-help
   python -m airthumb api-help actions --json
   python -m airthumb schema ActionsRequest --json
   ```

## Operating Policy

Prefer this order:

1. Semantic UI observation and numbered elements.
2. Recipe execution when a proven recipe exists.
3. Recursive visual grid for UI without accessibility data.
4. Direct coordinate tap only as a final fallback.

Never guess a coordinate when an exact element ID or selector is available.

## Semantic UI Workflow

Observe the screen:

```powershell
python -m airthumb observe --device iphone --json
python -m airthumb observe --device android --json
```

Use the returned element index and preserve `generation` for guarded actions:

```powershell
python -m airthumb tap 3 --device iphone
python -m airthumb replace 8 "120" --device iphone
```

Batch related actions through `POST /v1/actions` with `refresh: false`, then
observe once after the page transition. Re-observe after an unexpected popup
or stale-generation error.

## Wait and Verify

Use condition waits instead of fixed sleeps:

```powershell
python -m airthumb wait "Manage Octopus" --device iphone --timeout-ms 15000
```

Re-observe after important actions and report only verified results. Do not
shut down the daemon after ordinary tasks.

## No-UI-Tree Visual Workflow

For Flutter, Canvas, games, custom WebViews, or missing labels:

```powershell
python -m airthumb visual-reset --device iphone --grid 3
python -m airthumb visual-screenshot --device iphone --out airthumb-grid.jpg
python -m airthumb visual-zoom 5 --device iphone
python -m airthumb visual-screenshot --device iphone --out airthumb-grid-2.jpg
python -m airthumb tap-cell 5 --device iphone
```

Repeat zoom until a cell covers the target. Use `visual-undo` for the wrong
region. The daemon converts normalized regions into viewport coordinates; do
not calculate Retina screenshot pixels manually.

One-off image fallback:

```powershell
python -m airthumb screenshot --device iphone --grid 3 --out screen.jpg
python -m airthumb screenshot --device iphone --max-edge 960 --out screen.jpg
```

## Direct Coordinates

Only as a final fallback:

```powershell
python -m airthumb tap-point 196 426 --device iphone
```

Points use device viewport coordinates, not screenshot pixels.

## Recipes

```powershell
python -m airthumb recipes
python -m airthumb recipe return-home --device android
```

Prefer exact selectors over absolute coordinates. Resolve only the failed
step instead of replaying the full recipe after an uncertain side effect.

## Financial and Security Actions

AirThumb does not simulate side-button presses, biometrics, passcodes, bank
authorization, or secure user attestation.

For payment and purchase flows:

1. Re-read the app, payment method, currency, amount, and recipient.
2. Require explicit user confirmation for the exact action.
3. Do not add `--approve-payment` without that current confirmation.
4. Stop if any expected value differs.
5. Never expose full card numbers, CVV, tokens, passcodes, or account secrets.
6. After authorization, verify the result only; do not repeat an uncertain
   payment.

If a device is offline, report it accurately. Do not bypass restrictions or
claim a successful action without observable evidence.

## Troubleshooting

- Check `status` first.
- Use `--no-auto-start` to isolate daemon startup behavior.
- Query `api-help` instead of guessing endpoint shapes.
- Read the daemon log reported by failed auto-start metadata.
- Avoid raw UI JSON and full-resolution screenshots unless needed.
- Never commit `airthumb.json`; it may contain private device addresses.
