# ampero-one-mcp

Control a **[Hotone Ampero One](https://www.hotone.com/products/multi-effects/ampero-one)**
guitar multi-effects pedal from an AI assistant (Claude, or any
[MCP](https://modelcontextprotocol.io) client) over USB. You can ask it to *"make this
patch darker and add a spring reverb"*, and the pedal changes while you play.

![Hotone Ampero One](docs/img/ampero-one-pedal.jpg)

It has two parts:

- **`mcp_server.py`**: an MCP server (stdio, Python 3 standard library only) with 13 tools.
- **[`ampero-re`](https://github.com/tuimazy2008/ampero-re/tree/ampero-one)** (git submodule):
  the `ampero` command-line tool from [macedo/ampero-re](https://github.com/macedo/ampero-re),
  made to work with the Ampero One. That project was written for the original Ampero. The
  MCP server calls this CLI.

Not affiliated with or endorsed by Hotone. This repository contains no Hotone firmware,
software or presets.

## What it can do

Tested on one Ampero One with firmware V3.1, on Linux (ALSA). See [Validation](#validation).

| MCP tool | What it does |
|---|---|
| `read_current_preset` | Current preset including unsaved edits: blocks, models, named parameter values, chain, CTRL/EXP assignments |
| `read_saved_preset` | A preset as stored on the pedal |
| `list_presets` | All 198 presets (factory + user bank), ~2 s |
| `list_algorithms` | Models available for a block (amps, cabs, drives, delays…) |
| `algorithm_params` | Parameter names, ranges and options of a model, with current values |
| `set_param` | Change one parameter live (range-checked) |
| `switch_module` | Turn a block (FX1, FX2, AMP, NR, CAB, EQ, FX3, DLY, RVB) on or off |
| `set_algorithm` | Change a block's model: amp, cab, drive, reverb… (see the crash workaround below) |
| `set_volume`, `set_tempo` | Patch volume 0-99, tempo 40-250 BPM |
| `select_preset` | Switch presets |
| `diff_with_saved` | Show unsaved changes |
| `save_preset` | Write to a **user-bank** slot. It needs `confirm=true` and backs up the old slot to `backups/` first |

All edits are live and unsaved until `save_preset`. Selecting the preset again discards them.

![The pedal's edit screen with the signal chain](docs/img/ampero-one.jpg)

## Limitations and known issues

- **Effect-change crash (firmware).** On firmware V3.1, changing a block's model over USB
  makes the pedal show *"Record the error and restart"* (`audio.c` line 2944) if a
  **quick knob** is assigned to that block. A power cycle recovers it; nothing is lost.
  The tool works around it: it moves those knobs to another block, changes the model,
  then points them back at the block (setting 0, as the pedal's own menu does). Details:
  [docs/firmware-notes.md](docs/firmware-notes.md).
- **Blocks driven by the expression pedal are refused.** If an EXP assignment points
  at the block, `set_algorithm` refuses to change it, because that case is untested.
- **Patch volume readback** in `read_current_preset` can be 256 too high (a decoding bug).
  Setting the volume works.
- **Parameter values ≥ 128** sent with `set_param` may land on the wrong value on some
  parameters. Values below 128 are fine.
- **Factory bank is read-only.** `save_preset` only writes to bank 1 (user presets).
- Not supported: global settings, IR loading, firmware updates, the looper, drum machine
  and audio interface settings.
- Hotone Ampero Editor 1.6.0's own model change does not reach the One (it sends a
  command the One ignores). That is an editor bug, not this tool's.
- Linux only so far. The CLI is cross-platform Rust (midir), but this fork has only been
  tested on Linux.

## Safety notes

- Close the official Ampero Editor while using this, or at least don't edit from both at once.
- `save_preset` overwrites a slot. Every save keeps a JSON backup of the old contents in
  `backups/` and reads the slot back to check it.
- Before your first save, back up everything: `ampero-re/client/target/release/ampero --port MP80 sync --json backups/all-presets.json`.

## Install

You need Linux, Python 3.8+, Rust (`cargo`) and the ALSA development files.

```sh
sudo apt install libasound2-dev pkg-config      # Fedora: alsa-lib-devel pkgconf
git clone --recursive https://github.com/tuimazy2008/ampero-one-mcp.git
cd ampero-one-mcp
./build.sh                                      # builds ampero-re/client/target/release/ampero
```

Plug the pedal in by USB. It appears as a MIDI port named `HOTONE MP80 PRODUCT`:

```sh
ampero-re/client/target/release/ampero ports
ampero-re/client/target/release/ampero --port MP80 current
```

### Add it to Claude Code

```sh
claude mcp add ampero-one -- python3 /path/to/ampero-one-mcp/mcp_server.py
```

Claude Desktop or another MCP client:

```json
{
  "mcpServers": {
    "ampero-one": {
      "command": "python3",
      "args": ["/path/to/ampero-one-mcp/mcp_server.py"]
    }
  }
}
```

`AMPERO_PORT` (default `MP80`) selects the MIDI port by part of its name.

## CLI

The `ampero` CLI also works on its own (help text in Portuguese, from upstream). Commands
added for the One: `switch`, `algo`, `volume`, `tempo`, `save`, `algos`, `params`, `raw`.

```sh
A="ampero-re/client/target/release/ampero --port MP80"
$A current                 # current preset
$A algos AMP               # amp models
$A algo CAB 'Black Vint 1x12'     # change the cab model (with the quick-knob workaround)
$A set AMP 0 60            # AMP parameter 0 = 60
$A switch DLY off
```

## Validation

`tests/validate_mcp.py` runs the MCP server over stdio against a real pedal and checks
every tool: reads, live edits with readback, model changes on AMP, CAB and RVB with quick knobs
assigned, the EXP refusal, a save with readback, and that reselecting the preset leaves
no edits behind.

```sh
python3 tests/validate_mcp.py --bank 1 --label P02-2 --exp-label P03-1   # add --no-save to skip the save test
```

The `--label` slot is edited and (unless `--no-save`) overwritten with its own contents.
`--exp-label` should be a user preset with an EXP assignment on AMP. Last run: 24/24 checks
passed (firmware V3.1).

## How the Ampero One differs from the original Ampero

- The SysEx header ends in `MP-P` (`F0 21 25 7F 4D 50 2D 50`), not `MP-d`.
- USB MIDI device `84ef:001f`, model name MP-80.
- Quick-knob assign: `12 00 02 0K 00 BB AH AL PP`.

More in [docs/firmware-notes.md](docs/firmware-notes.md).

## Credits

- [macedo/ampero-re](https://github.com/macedo/ampero-re) by Rafael Macedo: the protocol
  reverse engineering and the Rust client this is built on.
- [ZakVander/ampero-one-custom-effects](https://github.com/ZakVander/ampero-one-custom-effects):
  the firmware memory map and names that made the crash analysis possible.
- Built with [Claude Code](https://claude.com/claude-code).

## License

MIT for the files in this repository (see [LICENSE](LICENSE)). The `ampero-re` submodule
is a fork of macedo/ampero-re and keeps that project's terms.

---

## По-русски

Управление гитарным процессором **Hotone Ampero One** из ИИ-ассистента (Claude или любой
MCP-клиент) по USB. Можно читать и менять пресеты, включать и выключать блоки, менять
модели усилителей, кабинетов и эффектов, крутить параметры и сохранять в пользовательский
банк. Проверено на одном аппарате с прошивкой V3.1 под Linux (24 из 24 проверок).

Главное ограничение: в прошивке V3.1 смена модели блока по USB роняет педаль, если на
этот блок назначена быстрая ручка (quick knob). Инструмент обходит это сам: временно
переносит ручки на другой блок, меняет модель и возвращает их. Блоки, которыми управляет
педаль экспрессии, он менять отказывается. Подробности в разделах выше. Проект не связан
с Hotone.
