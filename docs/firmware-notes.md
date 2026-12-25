# Ampero One firmware notes (V3.1)

Findings from 2026-12-25, from the official firmware `Ampero One_firmware_V3.1.bin`
(SHA-256 `75b8d197…aea3`, from Hotone's support page), analysed with Ghidra 12.2 using
[ZakVander/ampero-one-custom-effects](https://github.com/ZakVander/ampero-one-custom-effects)
for the memory map and names. Function addresses below refer to that image. The firmware
and its decompile are not in this repository; `tools/DecompAll.java` is the Ghidra script
that decompiles every function into one file. Nothing was flashed to the pedal: all
device tests used the normal USB editing commands.

## USB protocol differences from the original Ampero

- SysEx header ends in `MP-P` (`4D 50 2D 50`), not `MP-d`.
- Save: `12 00 02 06 07 01 SS` + name frame. Bank byte 1 = user bank. The pedal also
  saved into bank 1 when bank byte 0 was sent. Bank 0 (factory) is not writable.
- Editor 1.6.0 changes an effect with `12 20 SS 00 01 AH AL`. The One ignores it, so the
  editor then shows a model the pedal does not have.
- Quick-knob assign: `12 00 02 0K 00 BB AH AL PP`, where K = 2..4 is knob 1..3 and
  BB = block + 3 (FX1 = 03 … RVB = 0B). The firmware always takes the block's *current*
  effect and ignores AH AL (`FUN_000222f4`).

## The effect-change crash

Symptom: after `12 10 SS 00 01 AH AL` (change effect) the pedal shows
"Record the error and restart", `ParaNum <= GetPareNum(Paratype, Effect)`,
`audio.c` line 2944.

- Line 2944 is in `FUN_0002aeec(type, effect, para, value)`, "set a parameter of the
  loaded effect", at `0x2af2a`.
- The USB path: dispatcher `FUN_0002c18c`, key `(SS<<16)|(sub-1)`, `0x?0000` goes to
  `0x2ca94`, then `FUN_00022188` (decode code with `FUN_000049e8`), then
  `FUN_00029234(type, effect, on)`. That is the same function the pedal's own menu calls.
  It resets the parameters, sends the effect to the DSP, then re-points quick knobs and
  expression entries to (new effect, para 0).
- Proven on the device: the crash happens only when a **quick knob points at the block**
  being changed. On presets with no knob on that block, USB effect changes work. With the
  knobs first moved to another block, the change works too.
- Exactly which caller runs with the stale knob entry is not pinned down. Candidates are
  the quick-knob handlers `FUN_00047da0` and `FUN_0004a850`, and the MIDI CC 16-21 handler
  in `FUN_000064ac`, which calls `aeec` with the stored knob entry without checking that
  the effect is loaded.

Workaround in `ampero algo` (and the MCP tool `set_algorithm`): move the affected knobs to
DLY (RVB when changing DLY), change the effect, then point them back at the block with
para 0, as the pedal does. It refuses if an expression-pedal entry points at the block,
because that case is untested.
