import { useCallback, useEffect, useState } from 'react'
import type { Dispatch, SetStateAction } from 'react'
import { ALL_GOOD_MODS_REGEX, RARE_IMPLICITS } from '../data/strategies'
import { generateDemoCharts } from '../logic/demo'
import { parseBorderOcrPayload } from '../logic/borderOcr'
import { isChartClipboardText, parseChartText } from '../logic/parser'
import type { AppState } from '../logic/storage'
import { defaultState } from '../logic/storage'
import type { ChartData } from '../types'

interface Props {
  onImport: (charts: ChartData[]) => void
  state: AppState
  onLoadState: Dispatch<SetStateAction<AppState>>
}

export function ImportPanel({ onImport, state, onLoadState }: Props) {
  const [text, setText] = useState('')
  const [msg, setMsg] = useState('')
  // celebratory alert when an import brings in rare-implicit (Divine fuel) charts
  const [rareAlert, setRareAlert] = useState('')

  const doParse = useCallback((raw?: string) => {
    const source = raw ?? text
    const borderOcr = parseBorderOcrPayload(source)
    const { charts, rejected } = parseChartText(borderOcr.chartText)
    const notCharted = rejected.filter((r) => r.reason.startsWith('not charted'))
    if (charts.length === 0 && rejected.length === 0 && borderOcr.blockCount === 0) {
      setMsg('No items recognised. Is this Ctrl+C item text?')
      return
    }

    if (borderOcr.blockCount > 0) {
      // A complete importer sweep is a snapshot of all 12 current rolls.
      // Start clean so an OCR miss cannot leave a stale modifier from an
      // earlier run and masquerade as a wrongly recognized border - but an
      // ALL-miss sweep (bad aim, tooltips not visible) must never wipe
      // borders the user already entered.
      onLoadState((current) => {
        const fullSweep = borderOcr.blockCount >= 12 && borderOcr.matches.length > 0
        const borders = fullSweep ? [...borderOcr.borders] : [...current.borders]
        for (const match of borderOcr.matches) borders[match.index] = match.id
        return {
          ...current,
          pool: charts.length > 0 ? [...current.pool, ...charts] : current.pool,
          borders,
        }
      })
    } else if (charts.length > 0) {
      onImport(charts)
    }
    if (charts.length > 0 || borderOcr.blockCount > 0) {
      setText('')
    }

    const parts: string[] = []
    if (charts.length) parts.push(`Imported ${charts.length} chart${charts.length === 1 ? '' : 's'}`)
    // distinct physical charts always differ in their rolled values, so a big
    // batch of byte-identical imports means the bulk importer's mouse hovered
    // one item the whole sweep - bad grid calibration (issue #20)
    if (charts.length >= 5) {
      const key = (c: ChartData) =>
        JSON.stringify([c.name, c.level, c.modIds, c.implicitText, c.rewards, c.shape, c.rawText])
      const first = key(charts[0])
      if (charts.every((c) => key(c) === first))
        parts.push(
          `⚠ all ${charts.length} are IDENTICAL - if this came from the bulk importer, its grid calibration is off (re-run the setup wizard, then Clear all charts and re-import)`,
        )
    }
    if (borderOcr.blockCount > 0) {
      parts.push(
        `matched ${borderOcr.matches.length}/${borderOcr.blockCount} border modifier${
          borderOcr.blockCount === 1 ? '' : 's'
        }`,
      )
    }
    if (notCharted.length)
      parts.push(
        `skipped ${notCharted.length} uncharted (run them first to reveal their modifier)`,
      )
    const otherRejects = rejected.length - notCharted.length
    if (otherRejects > 0) parts.push(`skipped ${otherRejects} unrecognised`)
    if (borderOcr.blockCount > 0 && borderOcr.matches.length === 0) {
      parts.push(
        'no border tooltips recognised - kept your existing borders (recheck the border calibration in the script wizard)',
      )
    } else if (borderOcr.misses.length > 0) {
      parts.push(`OCR unmatched at border${borderOcr.misses.length === 1 ? '' : 's'} ${borderOcr.misses
        .map((miss) => miss.index + 1)
        .join(', ')}`)
    }
    setMsg(parts.join('; ') || 'Nothing imported')

    // rare-implicit charts are the Divine strategies' fuel - flag them loudly
    // so a jackpot piece never slips into the library unnoticed
    const rares = charts.filter((c) =>
      c.modIds.some((id) => (RARE_IMPLICITS as readonly string[]).includes(id)),
    ).length
    setRareAlert(
      rares > 0
        ? `${rares} Rare Monsters chart${rares === 1 ? '' : 's'} imported - Divine-strategy fuel! Locked 🔒 in the library until you run a Divine border board.`
        : '',
    )
  }, [onImport, onLoadState, text])

  // Ctrl+V anywhere on the page: if the clipboard holds chart item text, import
  // it straight away (no need to focus the box). Normal pastes into fields are
  // untouched because only chart-shaped text is intercepted.
  useEffect(() => {
    const onPaste = (e: ClipboardEvent) => {
      const clip = e.clipboardData?.getData('text') ?? ''
      if (!isChartClipboardText(clip) && !/===\s*VOYAGE BORDER/i.test(clip)) return
      e.preventDefault()
      doParse(clip)
    }
    document.addEventListener('paste', onPaste)
    return () => document.removeEventListener('paste', onPaste)
  }, [doParse])

  const exportJson = () => {
    const blob = new Blob([JSON.stringify(state, null, 2)], { type: 'application/json' })
    const a = document.createElement('a')
    a.href = URL.createObjectURL(blob)
    a.download = 'voyage-solver-state.json'
    a.click()
    URL.revokeObjectURL(a.href)
  }

  const importJson = (file: File) => {
    file.text().then((t) => {
      try {
        onLoadState({ ...defaultState(), ...JSON.parse(t) })
        setMsg('State loaded from JSON')
      } catch {
        setMsg('Invalid JSON file')
      }
    })
  }

  const clearAll = () => {
    if (window.confirm('Clear all charts, board and borders?')) onLoadState(defaultState())
  }

  return (
    <div className="import-panel">
      <div className="panel-title">Import</div>
      <textarea
        rows={5}
        placeholder={
          'Copy a chart in game (Ctrl+C), then press Ctrl+V anywhere on this page to import it. The bulk importers (Windows and Linux) also fill all 12 border modifiers with local OCR.'
        }
        value={text}
        onChange={(e) => setText(e.target.value)}
      />
      <div className="import-actions">
        <button onClick={() => doParse()} disabled={!text.trim()}>
          Parse & Add
        </button>
        <button
          title="Generate random charts to try out the tool"
          onClick={() => {
            onImport(generateDemoCharts(25))
            setMsg('Added 25 random demo charts')
          }}
        >
          🎲 Demo ×25
        </button>
        <button onClick={exportJson} title="Save your charts to a JSON file">
          Export
        </button>
        <label className="file-btn" title="Load charts from a JSON file">
          Load
          <input
            type="file"
            accept=".json"
            onChange={(e) => e.target.files?.[0] && importJson(e.target.files[0])}
          />
        </label>
        <button onClick={clearAll} title="Clear all charts, board and borders">
          Reset
        </button>
      </div>
      {msg && <div className="muted pad">{msg}</div>}
      {rareAlert && (
        <div className="import-rare-alert">
          <span>🎰 {rareAlert}</span>
          <button className="announce-close" title="Dismiss" onClick={() => setRareAlert('')}>
            ✕
          </button>
        </div>
      )}

      <details className="ahk-help">
        <summary>🎲 Rolling & keeping charts (Milky's regexes)</summary>
        <p className="muted">
          Charts can't be rolled after running, so roll first (quantity scales strongboxes). Paste
          these into the in-game chart search - from Milky's sheet.
        </p>
        <div className="roll-regex-row">
          <span className="roll-regex-label">All good mods (keepers)</span>
          <input readOnly value={ALL_GOOD_MODS_REGEX} onFocus={(e) => e.target.select()} />
        </div>
        <div className="roll-regex-row">
          <span className="roll-regex-label">120%+ quantity roll</span>
          <input readOnly value={'"m q.*(1[2-9].|[2-9]..)%"'} onFocus={(e) => e.target.select()} />
        </div>
        <div className="roll-regex-row">
          <span className="roll-regex-label">75%+ sulphur (save for Filthscrabble)</span>
          <input readOnly value={'"sul.*(7[5-9]|[89].|\\d..)%"'} onFocus={(e) => e.target.select()} />
        </div>
      </details>

      <details className="ahk-help">
        <summary>🖱️ Bulk-import charts + board borders from PoE (Windows, AutoHotkey)</summary>
        <p className="muted">
          A self-contained AutoHotkey script copies every chart, reads all 12 board-border
          tooltips with Windows OCR, and pastes everything here in one go. OCR stays on your PC;
          no screenshots are uploaded.
        </p>
        <a className="ahk-dl" href={`${import.meta.env.BASE_URL}voyage-import.ahk`} download>
          ⬇ Download voyage-import.ahk
        </a>
        <ol className="ahk-steps">
          <li>
            Install{' '}
            <a href="https://www.autohotkey.com/" target="_blank" rel="noopener noreferrer">
              AutoHotkey v2
            </a>{' '}
            (Windows only).
          </li>
          <li>
            In PoE (Windowed or Windowed Fullscreen), open the Voyage board so your chart panel is
            fully visible and not scrolled.
          </li>
          <li>
            Keep this tab open - the script finds it by its title, <em>Allflame Voyage Solver</em>.
            Click once on this page first so it has focus.
          </li>
          <li>
            Double-click the script - a <strong>setup wizard</strong> opens on first run and walks
            you through calibrating the chart grid, the two chart-page tabs and all 12 border
            positions, step by step, with live progress. (Rerun it any time: tray icon →{' '}
            <em>Setup wizard…</em> - existing users: rerun it once to add the page tabs, then the
            sweep scans both pages automatically.)
          </li>
          <li>
            Daily use: <kbd>F9</kbd> copies the charts, scans the 12 borders with OCR, and imports
            both · <kbd>Shift+F9</kbd> imports just the borders · <kbd>F10</kbd> aborts. Border OCR
            can take around 15–30 seconds on a 4K screen.
          </li>
          <li>
            Don't like the keys? Tray icon → <em>Keybinds…</em> - every hotkey is rebindable and
            saved between sessions. Calibration keys only work while the wizard is open, so they
            can't collide with your PoE binds mid-map.
          </li>
        </ol>
        <p className="muted small">
          If PoE runs as administrator, run the script as administrator too, or its keypresses
          won't reach the game. Don't touch the mouse or keyboard while it's running.
        </p>
        <p className="muted small">
          Problems or ideas?{' '}
          <a
            href="https://github.com/one-more-map/one-more-map.github.io/issues"
            target="_blank"
            rel="noopener noreferrer"
          >
            Open a GitHub issue
          </a>{' '}
          - actively monitored, and pull requests are welcome.
        </p>
      </details>

      <details className="ahk-help">
        <summary>🐧 Bulk-import on Linux (Proton/Wine, X11 or Wayland)</summary>
        <p className="muted">
          The same three-phase importer as a single Python script: it copies every chart, reads
          all 12 board-border tooltips with local Tesseract OCR, and pastes everything here.
          PoE runs under Proton as an X11 client, so this works on an X11 session and on a
          Wayland desktop alike. OCR stays on your PC; no screenshots are uploaded.
        </p>
        <a className="ahk-dl" href={`${import.meta.env.BASE_URL}voyage-import.py`} download>
          ⬇ Download voyage-import.py
        </a>
        <ol className="ahk-steps">
          <li>
            Install the dependencies:
            <br />
            <code className="small">
              Arch: sudo pacman -S python-pillow python-xlib xdotool tesseract tesseract-data-eng
            </code>
            <br />
            <code className="small">
              Debian: sudo apt install python3-pil python3-xlib xdotool tesseract-ocr
              tesseract-ocr-eng
            </code>
            <br />
            Add <code>python-pyqt6</code> for the tray icon, setup wizard and keybind editor -
            without Qt the script still runs, just from a terminal.
          </li>
          <li>
            In PoE (Windowed or Windowed Fullscreen), open the Voyage board so your chart panel
            is fully visible and not scrolled.
          </li>
          <li>
            Keep this tab open - the script finds it by its title. If your browser is a
            native-Wayland app it can't be found on X, which is fine: the script says so and
            leaves the whole payload on your clipboard for you to paste with Ctrl+V.
          </li>
          <li>
            Run <code>chmod +x voyage-import.py &amp;&amp; ./voyage-import.py</code> - the{' '}
            <strong>setup wizard</strong> opens on first run and walks you through calibrating the
            chart grid, the two page tabs and all 12 border positions. Hover what it asks for and
            press <kbd>F7</kbd>. (Rerun any time: tray icon → <em>Setup wizard…</em>, or{' '}
            <code>--wizard</code>.)
          </li>
          <li>
            Daily use: <kbd>F9</kbd> copies the charts, scans the 12 borders with OCR, and imports
            both · <kbd>Shift+F9</kbd> imports just the borders · <kbd>F10</kbd> aborts. Rebindable
            from the tray, or the <code>[keys]</code> section of <code>voyage-import.ini</code> -
            which is the same file the Windows script uses, so a dual-boot setup calibrates once.
          </li>
        </ol>
        <p className="muted small">
          Don't touch the mouse while it's sweeping - it checks whether the cursor actually landed
          on each cell and will tell you if something moved it. Trouble? Run{' '}
          <code>--diagnostics</code> for a zip to attach to an issue.
        </p>
        <p className="muted small">
          Problems or ideas?{' '}
          <a
            href="https://github.com/one-more-map/one-more-map.github.io/issues"
            target="_blank"
            rel="noopener noreferrer"
          >
            Open a GitHub issue
          </a>{' '}
          - actively monitored, and pull requests are welcome.
        </p>
      </details>
    </div>
  )
}
