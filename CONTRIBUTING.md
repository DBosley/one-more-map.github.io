# Contributing

Contributions are welcome - localization patches especially. By contributing
you agree your work is released under the repository's MIT license.

## Dev setup

```bash
npm install
npm run dev      # Vite dev server on http://localhost:5173
npm run build    # tsc --noEmit + production build (must pass before a PR)
```

## Where things live

- `src/logic/parser.ts` - clipboard chart-text importer. Item detection
  (`Item Class: Chart`), header reward stats (`HEADER_STATS` regexes), chart
  shapes (`SHAPE_EDGES`), and the fuzzy implicit-mod matcher (`matchImplicit`).
  Localization hooks belong here: alternate header/shape tables per language,
  detected from the pasted text.
- `src/data/mods.ts` - canonical voyage/border modifier definitions. Mod `id`s
  are the stable keys used by scoring, strategies and saved state - do not
  change them; add localized alias text instead.
- `src/components/ImportPanel.tsx` - paste box + the global Ctrl+V handler
  (currently gated on `/Item Class:\s*Chart/i` - a localization patch should
  extend that detection).
- `src/logic/scoring.ts`, `src/logic/solver.ts` - solver internals; a parsing/
  localization PR should not need to touch these.
- `public/voyage-import.ahk` (Windows) and `public/voyage-import.py` (Linux) -
  the bulk importers. They are independent programs that meet only at the
  clipboard: both emit chart item text plus `=== VOYAGE BORDER n ===` blocks
  for `parseBorderOcrPayload`, and both read the same `voyage-import.ini`, so a
  dual-boot player calibrates once. Changing the payload format means changing
  both. `tests/border-ocr-regression.cjs` asserts the invariants of each.

## Linux importer notes

PoE runs under Proton as an X11 client, so the Linux script drives it over
X11/Xwayland regardless of whether the desktop session is X11 or Wayland. Two
Xwayland behaviours are load-bearing and were expensive to find, so please do
not "simplify" them away:

- Screenshots must come from the game's own drawable. `GetImage` on the root
  window fails with `BadMatch` under Xwayland, even at (0, 0).
- Keystrokes must go through `xdotool`. python-xlib's XTEST requests do not
  reach the game, with the same window focused in the same instant.

Run its offline checks with `npm run test:linux-importer` (a wrapper for
`python3 public/voyage-import.py --self-test`); they cover the geometry, the
lavender text mask, the border assignment and the end-of-sweep reporting
without needing PoE, an X display or a screenshot. They are a separate script
rather than part of `npm test` so contributors without Python are unaffected.

## Localization notes

- Keep canonical mod ids and shape names internal; map localized text onto
  them at the parser boundary.
- Reject unknown shapes with a clear reason (see `ParseResult.rejected`)
  rather than guessing a layout.
- Please include clipboard fixtures (sample copied item text) for any language
  you add, so parser changes can be checked against real client output.

## PRs

Fork, branch, and open a pull request against `main`. Merges to `main`
auto-deploy to the public site via GitHub Actions, so PRs should build clean
(`npm run build`) and describe how they were tested.
