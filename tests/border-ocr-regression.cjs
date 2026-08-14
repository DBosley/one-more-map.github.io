const assert = require('node:assert/strict')
const fs = require('node:fs')
const ts = require('typescript')

require.extensions['.ts'] = (module, filename) => {
  const source = fs.readFileSync(filename, 'utf8')
  const output = ts.transpileModule(source, {
    compilerOptions: {
      esModuleInterop: true,
      module: ts.ModuleKind.CommonJS,
      target: ts.ScriptTarget.ES2022,
    },
    fileName: filename,
  }).outputText
  module._compile(output, filename)
}

const { parseBorderOcrPayload } = require('../src/logic/borderOcr.ts')
const { BORDER_MODS } = require('../src/data/mods.ts')

const CURRENT_BORDER_TOOLTIPS = [
  ['b-pack-1', '16% increased Pack Size in adjacent Areas'],
  ['b-pack-2', '24% increased Pack Size in adjacent Areas'],
  ['b-pack-3', '32% increased Pack Size in adjacent Areas'],
  ['b-minmagic', 'Monsters in adjacent Areas are at least Magic'],
  ['b-rare-1', '50% increased number of Rare Monsters in adjacent Areas'],
  ['b-rare-2', '75% increased number of Rare Monsters in adjacent Areas'],
  ['b-rare-3', '100% increased number of Rare Monsters in adjacent Areas'],
  ['b-beasts-1', 'Adjacent Areas contain 8 additional packs of Sea Beasts'],
  ['b-beasts-2', 'Adjacent Areas contain 12 additional packs of Sea Beasts'],
  ['b-beasts-3', 'Adjacent Areas contain 16 additional packs of Sea Beasts'],
  ['b-crabs-1', 'Adjacent Areas contain 8 additional packs of Crabs'],
  ['b-crabs-2', 'Adjacent Areas contain 12 additional packs of Crabs'],
  ['b-crabs-3', 'Adjacent Areas contain 16 additional packs of Crabs'],
  ['b-drowned-1', 'Adjacent Areas contain 8 additional packs of the Drowned'],
  ['b-drowned-2', 'Adjacent Areas contain 12 additional packs of the Drowned'],
  ['b-drowned-3', 'Adjacent Areas contain 16 additional packs of the Drowned'],
  ['b-mag-1', 'Adjacent Areas have 40% increased explicit modifier magnitudes'],
  ['b-mag-2', 'Adjacent Areas have 60% increased explicit modifier magnitudes'],
  ['b-mag-3', 'Adjacent Areas have 80% increased explicit modifier magnitudes'],
  [
    'b-keep-1',
    'Adjacent Charts have 30% chance to not be consumed when beginning a Voyage',
  ],
  [
    'b-keep-2',
    'Adjacent Charts have 50% chance to not be consumed when beginning a Voyage',
  ],
  ['b-octoboss', 'Adjacent Areas contain Filthscrabble'],
  [
    'b-lanterns',
    'Placing Lanterns does not reduce your Lantern count in adjacent Areas',
  ],
  [
    'b-ancient',
    'Rare Monsters in adjacent Areas drop an additional Ancient Orb',
  ],
  ['b-divine', 'Rare Monsters in adjacent Areas drop an additional Divine Orb'],
  [
    'b-exalt',
    'Rare Monsters in adjacent Areas drop an additional Exalted Orb',
  ],
  [
    'b-annul',
    'Rare Monsters in adjacent Areas drop an additional Orb of Annulment',
  ],
  ['b-chaos', 'Rare Monsters in adjacent Areas drop an additional Chaos Orb'],
  ['b-vaal', 'Rare Monsters in adjacent Areas drop an additional Vaal Orb'],
  [
    'b-gcp',
    "Rare Monsters in adjacent Areas drop an additional Gemcutter's Prism",
  ],
  [
    'b-chrome',
    'Rare Monsters in adjacent Areas drop an additional Chromatic Orb',
  ],
  [
    'b-regret',
    'Rare Monsters in adjacent Areas drop an additional Orb of Regret',
  ],
  [
    'b-blessed',
    'Rare Monsters in adjacent Areas drop an additional Blessed Orb',
  ],
  ['b-regal', 'Rare Monsters in adjacent Areas drop an additional Regal Orb'],
  [
    'b-support',
    'Rare Monsters in adjacent Areas have 20% chance to drop a Support Gem',
  ],
  ['b-locker', "Adjacent Areas contain a lost Pirate's Locker"],
  ['b-pirates', 'Adjacent Areas contain a Brinerot raiding party'],
  [
    'b-rareconn-1',
    '50% increased number of Rare monsters in adjacent Areas per connection',
  ],
  [
    'b-rareconn-2',
    '75% increased number of Rare monsters in adjacent Areas per connection',
  ],
  [
    'b-quantconn-1',
    '50% reduced quantity of items found in adjacent Areas per connection\n120% increased Quantity of Items found in adjacent Areas',
  ],
  [
    'b-quantconn-2',
    '50% reduced quantity of items found in adjacent Areas per connection\n180% increased Quantity of Items found in adjacent Areas',
  ],
  [
    'b-gold-1',
    '25% of Equipment dropped by monsters in adjacent Areas is converted to Gold',
  ],
  [
    'b-gold-2',
    '50% of Equipment dropped by monsters in adjacent Areas is converted to Gold',
  ],
  [
    'b-decks',
    'Basic Currency items dropped by Monsters in adjacent Areas will instead drop as Stacked Decks',
  ],
  [
    'b-scarabdrop',
    'Rare Monsters in adjacent Areas drop an additional Scarab',
  ],
  ['b-curr-1', '50% more Currency found in adjacent Areas'],
  ['b-curr-2', '75% more Currency found in adjacent Areas'],
  ['b-curr-3', '100% more Currency found in adjacent Areas'],
  ['b-scarab-1', '50% more Scarabs found in adjacent Areas'],
  ['b-scarab-2', '75% more Scarabs found in adjacent Areas'],
  ['b-scarab-3', '100% more Scarabs found in adjacent Areas'],
  ['b-rarity-1', '50% more Rarity of Items found in adjacent Areas'],
  ['b-rarity-2', '75% more Rarity of Items found in adjacent Areas'],
  ['b-rarity-3', '100% more Rarity of Items found in adjacent Areas'],
  ['b-crabboss', 'Adjacent Areas contain Captainsbane'],
  ['b-exp-1', 'Players in adjacent Areas gain 100% increased Experience'],
  ['b-exp-2', 'Players in adjacent Areas gain 150% increased Experience'],
  ['b-exp-3', 'Players in adjacent Areas gain 200% increased Experience'],
  [
    'b-magicmods',
    'Magic Monsters in adjacent Areas have an additional modifier',
  ],
  ['b-anchor-1', 'Adjacent Areas contain 2 additional Treasure Anchors'],
  ['b-anchor-2', 'Adjacent Areas contain 4 additional Treasure Anchors'],
  [
    'b-sulphdrop',
    "Rare Monsters in adjacent Areas drop Dead Man's Sulphur",
  ],
  ['b-goldlantern', 'Adjacent Areas contain 4 additional Golden Lanterns'],
  ['b-izaro', 'Adjacent Areas contain 2 Altars to the Goddess'],
]

const block = (text, index = 0) =>
  `=== VOYAGE BORDER ${index} ===\n${text}\n=== END VOYAGE BORDER ===`

assert.equal(CURRENT_BORDER_TOOLTIPS.length, 64)

for (const [expectedId, tooltip] of CURRENT_BORDER_TOOLTIPS) {
  const result = parseBorderOcrPayload(block(tooltip))
  assert.equal(
    result.matches[0]?.id,
    expectedId,
    `${expectedId} was parsed as ${result.matches[0]?.id ?? 'MISS'}: ${tooltip}`,
  )
}

let legacyAliasCount = 0
for (const mod of BORDER_MODS) {
  for (const alias of mod.aliases ?? []) {
    legacyAliasCount++
    const result = parseBorderOcrPayload(block(alias))
    assert.equal(
      result.matches[0]?.id,
      mod.id,
      `${mod.id} alias was parsed as ${result.matches[0]?.id ?? 'MISS'}: ${alias}`,
    )
  }
}
assert.equal(legacyAliasCount, 12)

const unknown = parseBorderOcrPayload(block('Adjacent Areas contain TotallyUnknownBoss'))
assert.equal(unknown.matches.length, 0)
assert.equal(unknown.misses.length, 1)

const noisyFilthscrabble = parseBorderOcrPayload(
  block('Adjacent Areas contain Filthscrabblc'),
)
assert.equal(noisyFilthscrabble.matches[0]?.id, 'b-octoboss')

const baseRare = parseBorderOcrPayload(
  block('50% increased number of Rare Monsters in adjacent Areas', 0),
)
const rarePerConnection = parseBorderOcrPayload(
  block(
    '50% increased number of Rare monsters in adjacent Areas per connection',
    1,
  ),
)
assert.equal(baseRare.matches[0]?.id, 'b-rare-1')
assert.equal(rarePerConnection.matches[0]?.id, 'b-rareconn-1')

const noisyRarePerConnection = parseBorderOcrPayload(
  block(
    '50% increased number of Rare monsters in adjacent Areas per connectlon',
    2,
  ),
)
assert.equal(noisyRarePerConnection.matches[0]?.id, 'b-rareconn-1')

// Windows installations often only have their display-language OCR pack.
// Keep the importer from regressing to a hard dependency on en-US.
const ahkImporter = fs.readFileSync(
  require.resolve('../public/voyage-import.ahk'),
  'utf8',
).replace(/\r\n?/g, '\n')
assert.match(ahkImporter, /TryCreateFromUserProfileLanguages/)
assert.match(ahkImporter, /AvailableRecognizerLanguages/)
assert.match(ahkImporter, /Invoke-OcrFile \$Path \$engine/)
assert.match(
  ahkImporter,
  /Windows OCR returned no text after filtered, unfiltered and contrast-stretched scans/,
)
assert.match(ahkImporter, /BorderOcrAttempts := 2/)
assert.match(ahkImporter, /Retrying empty OCR scan/)
assert.doesNotMatch(
  ahkImporter,
  /throw 'Windows OCR is unavailable for English \(United States\)\.'/,
)

// The official importer must collect Korean-client Charts without regressing
// English clients or collapsing separate physical Charts with identical text.
assert.match(
  ahkImporter,
  /IsChartText\(text\)\s*\{[\s\S]*?Item Class: Chart[\s\S]*?아이템 종류: 해도[\s\S]*?\}/,
)
assert.match(ahkImporter, /if !IsChartText\(clip\)/)
assert.doesNotMatch(ahkImporter, /seen\.Has\(clip\)/)

// Calibration sanity guard (issue #20): a sweep where EVERY cell copied the
// same chart text means the grid corners are wrong - it must warn and send
// nothing rather than import dozens of phantom duplicates.
assert.match(ahkImporter, /copied >= 5 && allIdentical/)
assert.match(ahkImporter, /Every grid cell copied the SAME chart/)

// zero-copy diagnostics: "no charts" must explain itself (admin mismatch,
// controller mode, fullscreen, wrong panel) instead of looking like a
// two-row mini sweep once the blank-row skip kicks in on dead cells
assert.match(ahkImporter, /Nothing was ever copied - Ctrl\+C isn't reaching the game/)
assert.match(ahkImporter, /aren't Charts - the grid corners/)

// HDR washout rescue (issue #33): a contrast-stretched pass must exist as
// the last OCR attempt in both the per-border and Alt-overview paths, and
// the give-up messages must mention the Win+Alt+B workaround
assert.match(ahkImporter, /VoyageOcrImage\]::Normalize/)
assert.match(ahkImporter, /contrast-stretched scans/)
assert.match(ahkImporter, /Win\+Alt\+B/)

// the status tooltip is topmost, so it gets baked into the Alt-scan
// screenshot and can cover a border tooltip: it must be hidden before the
// capture and only re-shown after the helper's shot-taken marker appears
assert.match(ahkImporter, /-shot-all\.txt/)
assert.match(ahkImporter, /ShotMarker/)

// diagnostic bundle: version stamp, tray entry, rolling log, artifact
// retention, and the zip step must all be present so issue reports can
// arrive with real data instead of "it didn't work"
assert.match(ahkImporter, /ScriptVersion := /)
assert.match(ahkImporter, /Save diagnostic bundle/)
assert.match(ahkImporter, /Compress-Archive/)
assert.match(ahkImporter, /voyage-diag-alt\.png/)
assert.match(ahkImporter, /voyage-diag-border-/)
assert.match(ahkImporter, /sweep start \| grid/)

// HDR-aware capture (issue #33 follow-up): the Windows.Graphics.Capture
// backend with float16 tone mapping must exist, be selectable via
// [sweep] Capture, and every screenshot must route through the
// Save-ScreenRegion dispatcher so the GDI fallback always applies
assert.match(ahkImporter, /class VoyageWgc/)
assert.match(ahkImporter, /CaptureRegion/)
assert.match(ahkImporter, /IsHdrEnabled/)
assert.match(ahkImporter, /SdrWhiteScale/)
assert.match(ahkImporter, /function Save-ScreenRegion/)
assert.match(ahkImporter, /"sweep", "Capture"/)
assert.strictEqual(
  (ahkImporter.match(/\$graphics\.CopyFromScreen/g) || []).length,
  1,
  'all captures except the Save-ScreenRegion fallback must route through the dispatcher',
)

// scan observability (from the first field diagnostic bundle, 2026-08-14):
// the ready handshake must carry the OCR engine language, scanall failures
// must surface instantly as parseable errors instead of silent 90s
// timeouts, and both scan paths must log why/where time went
assert.match(ahkImporter, /'READY\|' \+ \$engineTag/)
assert.match(ahkImporter, /=== VOYAGE SCANALL ERROR ===/)
assert.match(ahkImporter, /engine language/)
assert.match(ahkImporter, /alt scan \| helper died after/)
assert.match(ahkImporter, /hover border /)

// stale 8.3 short paths in %TEMP% break WinRT StorageFile on some machines
// (issues #27/#35, confirmed by field bundle): the helper must expand TEMP
// at startup, and the per-border dispatch must return errors instantly
assert.match(ahkImporter, /VoyageOcrImage\]::LongPath\(\$env:TEMP\)/)
assert.match(ahkImporter, /public static string LongPath/)

// 8.3 short-path guard (issue #27): %TEMP% like C:\Users\HARDPC~1 breaks
// PowerShell's path normalizer - the helper paths must be built from the
// expanded long path.
assert.match(ahkImporter, /GetLongPathNameW/)
assert.match(ahkImporter, /TempDir := LongPath\(A_Temp\)/)

// two-page chart panel: the sweep must visit both page tabs when calibrated
// (and stay single-page for old calibrations), and a run of empty cells must
// skip the rest of the page instead of paying the clipboard timeout each.
// The skip length is user-tunable in the wizard (0 disables it - people park
// charts past big gaps, see the Reddit feedback thread).
assert.match(ahkImporter, /PagesCalibrated\(\) \? 2 : 1/)
assert.match(ahkImporter, /"page-tab-1"/)
assert.match(ahkImporter, /"page-tab-2"/)
assert.match(ahkImporter, /EmptySkipRows := IniRead/)
assert.match(ahkImporter, /emptySkipCells > 0 && emptyStreak >= emptySkipCells/)
assert.match(ahkImporter, /"sweep-skip"/)

// held-Alt reveals every border tooltip at once: the one-scan path must exist
// with its geometry assignment, fall back to the hover scan, and never leave
// Alt (or Ctrl) logically held after a run.
assert.match(ahkImporter, /ScanBordersAlt/)
assert.match(ahkImporter, /scanall\|all\|/)
assert.match(ahkImporter, /Get-AllBorderBlocks/)
// assignment must be the global 2-opt matcher, not greedy nearest (greedy
// mis-placed half the borders on a real board - stacked same-side tooltips)
assert.match(ahkImporter, /Resolve-BorderAssignment/)

// resolution safety: suspect segments from the Alt overview (missing, error,
// or merged-looking blocks on cramped resolutions) get individually hover
// rescanned, and [sweep] AltScan=0 forces the old path entirely.
assert.match(ahkImporter, /"sweep", "AltScan"/)
assert.match(ahkImporter, /ParseBorderBlocks/)
assert.match(ahkImporter, /suspects\.Length <= 4/)
assert.match(ahkImporter, /ScanBordersHover\(suspects\)/)
assert.match(ahkImporter, /\{Alt down\}/)
assert.match(ahkImporter, /\{Alt up\}/)
assert.match(ahkImporter, /ReleaseModifiers\(\)/)
assert.match(ahkImporter, /ScanBordersHover/)

// The helper script is written to disk by AutoHotkey from a continuation
// string - backtick is AHK's escape character, so any backtick in the
// embedded PowerShell (e.g. a PS line continuation) is silently stripped at
// runtime and corrupts the helper. This has broken border import once.
const psStart = ahkImporter.indexOf('return "\n(\n')
const psEnd = ahkImporter.indexOf('\n)"', psStart)
assert.ok(psStart > -1 && psEnd > psStart, 'embedded PowerShell region not found')
assert.ok(
  !ahkImporter.slice(psStart, psEnd).includes('`'),
  'embedded PowerShell must not contain backticks (AutoHotkey strips them when writing the helper)',
)

// ---------------------------------------------------------------------------
// Linux importer (public/voyage-import.py)
// ---------------------------------------------------------------------------

// Verbatim Tesseract output captured off a live Linux/Proton client
// (KDE Wayland, 3440x1440, 2026-08-14). Tesseract wraps a tooltip at its
// rendered line breaks, so the payload arrives split across lines - the
// matcher's line-joining is what has to put it back together.
const linuxAltScan = parseBorderOcrPayload(
  '=== VOYAGE BORDER 4 ===\n' +
    'Adjacent Areas have 60% increased explicit modifier\nmagnitudes\n' +
    '=== END VOYAGE BORDER ===',
)
assert.equal(linuxAltScan.matches[0]?.id, 'b-mag-2')
assert.equal(linuxAltScan.matches[0]?.exact, true)

const linuxImporter = fs
  .readFileSync(require.resolve('../public/voyage-import.py'), 'utf8')
  .replace(/\r\n?/g, '\n')

// It must emit the same payload contract the solver parses, keep the same
// ini so a dual-boot player carries one calibration between platforms, and
// support the Korean client the same way.
assert.match(linuxImporter, /=== VOYAGE BORDER \{index\} ===/)
assert.match(linuxImporter, /voyage-import\.ini/)
assert.match(linuxImporter, /아이템 종류: 해도/)

// Three platform traps cost real debugging time and must not regress:
// the root window is not a capturable drawable under Xwayland, python-xlib's
// XTEST requests never reach the game while xdotool's do, and Wine publishes
// its clipboard to X only after noticing it lost the selection - and then on
// roughly every other Ctrl+C. So each cell parks a throwaway token and
// retries, and an empty read is NOT evidence of an empty cell.
assert.match(linuxImporter, /window\.get_image\(0, 0,/)
assert.doesNotMatch(linuxImporter, /self\.root\.get_image\(/)
assert.match(linuxImporter, /def _xdo\(/)
assert.match(linuxImporter, /"mousemove", "--sync"/)
assert.match(linuxImporter, /COPY_ATTEMPTS = 3/)
assert.match(linuxImporter, /for _ in range\(COPY_ATTEMPTS\)/)
assert.match(linuxImporter, /token = f"voyage-import-\{self\._token_seq\}"/)
assert.match(linuxImporter, /current and current != token/)

// Feature parity with the AutoHotkey build: the Alt one-scan path with the
// global 2-opt assignment, per-border hover fallback for suspect segments,
// the blank-row skip, the two page tabs, and never leaving Alt held.
assert.match(linuxImporter, /def scan_borders_alt/)
assert.match(linuxImporter, /def resolve_border_assignment/)
assert.match(linuxImporter, /len\(suspects\) <= 4/)

// A stray glyph must not be treated as a tooltip. The matcher pairs every
// point with some block, so one piece of noise claims a slot and displaces
// that slot's real tooltip onto its neighbour - reported from a live scan as
// a lone "#" taking TOP-left and pushing its modifier into LEFT-top.
assert.match(linuxImporter, /def plausible_block/)
assert.match(linuxImporter, /plausible_block\(block\["text"\]\)/)
// ...but the distance guard must stay loose: measured against a correct 12/12
// scan, a segment sat 0.5x-2.3x the segment spacing from its own tooltip, so
// a tight limit falsely condemns almost every border.
assert.match(linuxImporter, /3\.5 \* _border_spacing/)
// Proton acts on input late after regaining focus; at the AutoHotkey build's
// 60ms the held-Alt reveal photographed a bare board.
assert.match(linuxImporter, /ACTIVATE_DELAY = 0\.35/)
assert.match(linuxImporter, /too few tooltips revealed - one more try/)
assert.match(linuxImporter, /def scan_borders_hover/)
assert.match(linuxImporter, /empty_skip_cells and empty_streak >= empty_skip_cells/)
assert.match(linuxImporter, /page1_tab/)
assert.match(linuxImporter, /key_up\("alt"\)/)
assert.match(linuxImporter, /def release_modifiers/)

// Same calibration guards as the AHK build, plus the one it cannot do:
// a hand on the mouse beats the pointer warp, so the sweep verifies the
// cursor actually landed rather than silently importing half a library.
assert.match(linuxImporter, /Every grid cell copied the SAME chart/)
assert.match(linuxImporter, /Nothing was ever copied/)
assert.match(linuxImporter, /def pointer_settled/)
assert.match(linuxImporter, /The mouse was moved during the sweep/)

// A native-Wayland browser is invisible to X, which is normal rather than an
// error: the payload still has to reach the clipboard with an explanation.
assert.match(linuxImporter, /press Ctrl\+V yourself/)

// The UI has to live on the same display server as the game: a native-Wayland
// overlay cannot stack above a fullscreen Xwayland client, and Wayland refuses
// to map a parentless popup at all (which is what ToolTip made the status
// overlay - it logged "Failed to create popup" and never appeared).
assert.match(linuxImporter, /QT_QPA_PLATFORM", "xcb"/)
assert.doesNotMatch(linuxImporter, /WindowType\.ToolTip/)

// Missing packages must name the fix per distro instead of a stack trace,
// and a wrong-language engine must be caught before it scans blind.
for (const dependency of [/python-pillow/, /python-xlib/, /xdotool/, /tesseract-data-eng/]) {
  assert.match(linuxImporter, dependency)
}
assert.match(linuxImporter, /Tesseract has no .+ language data/)

console.log('Border OCR regression: 64/64 current tooltips and 12/12 aliases matched')
console.log('Linux importer: payload contract, Xwayland guards and parity checks passed')
