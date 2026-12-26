# The launcher for coding assistants

An assistant such as Claude Code or Codex can look at BUNT on this PC, change its settings and start the game, if you
allow it. The launcher is then a server for the [Model Context Protocol](https://modelcontextprotocol.io) (MCP): the
assistant's program starts `BUNT.exe -Mcp <level>` and talks to it over standard input and output. There is no
window, no open port and no connection of the server's own to the internet. The launcher's window need not be open. An
open one shows what an assistant changed.

The assistant entry is now named <code>bunt</code>. An existing <code>jaxe</code> entry stays separate. If you have both, check which launcher each entry starts.

## Play layouts

Launch the same binary with `-Mcp Layout` for a separate, layout-only server. It works in the Mac preview without
a game install. The Read, Settings and Play connections keep their existing permissions. This profile exposes no
game, account, log, shell, or general file operations.

Open the launcher once to make its layout library available locally. On Windows, use the full path to BUNT.exe followed by the two arguments <code>-Mcp Layout</code>. In Codex, add the executable under a separate name.
For example, for an app in Applications on a Mac, run the following command and reopen the client.

```sh
codex mcp add bunt-layout -- "/Applications/BUNT.app/Contents/MacOS/BUNT" -Mcp Layout
```

Ask for a layout by name. For example, “Create Session Focus with detailed stats, benchmarks underneath and
diagnostics only on warnings.” Then choose **Play → Review draft**. Adjust the proposal, save it, save a copy,
or cancel. Only saving applies a draft. Dismiss removes it from the review queue. Another proposal replaces
the one pending suggestion. If the original changed after the proposal was written, the UI offers a copy.

* `get_play_layout` reads the last saved selection, available keys, one layout, field options and the pending
  suggestion. Pass `layout` with a key such as `saved:Session Focus` to read another one.
* `propose_play_layout` takes `mode` (create or edit), `name` and the complete ordered `tiles` array. Read the
  target first. Only named layouts can be edited. A section needs `id`, `size`, `density` and `when`. Optional
  `fields` specify visible metrics or rows. Optional `position` stores horizontal travel in thousandths (0 to
  1000) and the desired top offset in CSS pixels (0 to 6000). Omit position to use automatic rows.

Use a separate ID from `widget1` through `widget8` for each custom card and include its `component`.
The example below is one tile for `propose_play_layout`. For an edit, keep all other tiles the player wants.

```json
{
  "id": "widget1", "size": "full", "density": "standard", "when": "always",
  "width": 667, "height": 160,
  "component": {"kind":"info","title":"Run snapshot","fields":["profile","viseLatest","peak"]}
}
```

* `width` ranges from 250 to 1000 thousandths of the row. `height` ranges from 80 to 1200 CSS pixels and
  sets the minimum height. Both are optional. The minimum readable width also applies.
* An `info` card lists fields from `components.info.fields`. The peak is the highest five-second reading.
  A `graph` needs only `kind` and `title`. It plots frame rate from the last run.
* A `toggle` needs `kind`, `title` and `mod`, an exact DLL or ASI basename such as `night-traffic.asi`.
  The player can change the target in review. Saving, importing or viewing the switch leaves mods untouched.
  No tool here can toggle a mod or run supplied code.
* Try “Make a copy of Widget Lab called My run. Show average FPS next to peak FPS and move benchmarks below
  the graph.” When switching builds, update the executable path and reconnect the client to load the schema.

The local mirror contains layout names, section choices, card titles, mod basenames and positions. Those are visible to the client and may
be sent to its AI provider. The mirror contains no session measurements or game settings. Files live under
`BUNT/preview-layouts` for the Mac preview or `BUNT/play-layouts` for a game install, inside Application Support on
Mac or Local AppData on Windows. The launcher checks for proposals on focus and while visible. Run
`codex mcp remove bunt-layout` to disconnect the test server.

## Add and remove it

*System*, *AI assistants* has Claude Code and Codex. Pick what an assistant may do and choose *Add*, then restart the
assistant if it is running. *Remove* takes it out again. The launcher writes one entry named `bunt` into the assistant's
own file, `.claude.json` or `.codex/config.toml`, and leaves the rest of it as it is. If somebody else's server has that
name, it asks first. After you moved the BUNT folder, choose *Update*.

## Add it by hand

*Add it by hand* on the same card has what to type or paste, with this install's path and the level you picked, and a
button to copy each. In the examples below, replace `BUNT.exe` with the full path to the executable from that card.
Use **Update** for an existing entry that still names the previous executable.

In a terminal, Command Prompt or PowerShell:

```
claude mcp add --scope user bunt "--" "BUNT.exe" -Mcp Read
codex mcp add bunt "--" "BUNT.exe" -Mcp Read
```

The quotes around `--` are for PowerShell, which takes a bare one away from commands that npm installed. The card leaves
the command out when the folder's name has characters that a terminal would read as something else. Or put it into the
file yourself: `.claude.json` in your user folder takes the entry under [Other clients](#other-clients), and
`.codex\config.toml` this one:

```toml
[mcp_servers.bunt]
command = 'BUNT.exe'
args = ["-Mcp", "Read"]
```

The card shows an entry made by hand like one of its own, and *Remove* takes it out. Claude Code's command refuses a name
that is there already, so remove it first to change the level that way.

## Levels

You choose what an assistant may do. Each level includes the one before it.

| Level | Tools | |
|---|---|---|
| `Read` | `status`, `list_settings`, `get_setting`, `preview_launch`, `hardware`, `fixes`, `mods`, `read_log` | Only looks |
| `Settings` | `change_settings`, `reset_settings` | Changes settings by the same rules as the window, all of them or none, and tells the old and the new values |
| `Play` | `start_game`, `stop_game` | Starts the game with the saved settings, as Play does. Stopping ends it at once, without saving |

No tool takes a file, a folder, an address or a command. Advanced switches that name one, or that belong to co-op, can
only be saved in the window, where you are asked first about files, folders and addresses. The game keeps running when
the assistant's program ends. If Windows does not allow that, because that program holds on to everything it started,
the answer to `start_game` says so.

## Privacy

What an assistant reads goes to the company that runs its model. So logs and the start preview go through the same
redaction as reports: the names of you, your PC and your folders, keys and network addresses are taken out. The tester
login never comes out, and while `jaxe.ini` cannot be read, nothing does. Values of Advanced switches that could be
private are shown as `<redacted>`: words and names the launcher does not know. An assistant can keep those that are
there, but not see, remove or add any. The rest is what a report has too: settings, the hardware, the log's text.

## Other clients

Any client that starts servers over stdio works. Most take an entry like this. Some have another name for the list, such
as `servers`, or ask for the command and the arguments one by one:

```json
{
  "mcpServers": {
    "bunt": {
      "type": "stdio",
      "command": "BUNT.exe",
      "args": ["-Mcp", "Read"]
    }
  }
}
```

The launcher has to be in the BUNT folder. Protocol versions 2026-07-28, 2025-11-25, 2025-06-18, 2025-03-26 and
2024-11-05 work.

To look at it yourself: `npx @modelcontextprotocol/inspector --cli BUNT.exe -Mcp Read --method
tools/list`. A missing or unknown level ends the program with exit code 2 and a line on standard error.

## For developers

`src-tauri/src/mcp/`: `protocol.rs` has the messages, `serve.rs` reads, answers and cancels, `tools/` has the tools.
`tools/rules.rs` repeats the window's rules (`src/state/values.ts`, `src/areas/*/rules.ts`); a test compares them. Tests
of the real program with pipes: `src-tauri/tests/mcp.rs`.
