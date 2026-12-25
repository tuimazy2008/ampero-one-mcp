#!/usr/bin/env python3
"""MCP server (stdio) for the Hotone Ampero One.

Wraps the `ampero` CLI from the tuimazy2008/ampero-re fork. No dependencies.
Edits go to the pedal's edit buffer (live, unsaved); only save_preset writes to memory,
and it first stores the old contents of the target slot in backups/.
"""
import datetime
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
CLI = os.path.join(HERE, "ampero-re", "client", "target", "release", "ampero")
BACKUPS = os.path.join(HERE, "backups")
PORT = os.environ.get("AMPERO_PORT", "MP80")
MODULES = ["FX1", "FX2", "AMP", "NR", "CAB", "EQ", "FX3", "DLY", "RVB"]


class ToolError(Exception):
    pass


def cli(*args, timeout=60):
    try:
        r = subprocess.run([CLI, "--port", PORT, *map(str, args)],
                           capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise ToolError("the pedal did not answer in time (is it connected?)")
    if r.returncode != 0:
        raise ToolError((r.stderr or r.stdout).strip() or f"ampero exited with {r.returncode}")
    return r.stdout


def cli_json(*args, timeout=60):
    """Run a CLI command that supports --json FILE and return the parsed JSON."""
    fd, path = tempfile.mkstemp(suffix=".json")
    os.close(fd)
    try:
        cli(*args, "--json", path, timeout=timeout)
        with open(path) as f:
            return json.load(f)
    finally:
        os.unlink(path)


def module(m):
    m = str(m).upper()
    if m not in MODULES:
        raise ToolError(f"unknown module {m}; use one of {', '.join(MODULES)}")
    return m


def preset_view(p):
    """A compact preset, with parameter names for each block."""
    out = {k: p[k] for k in ("bank", "label", "name", "volume", "tempo", "chain") if k in p}
    out["ctrl_targets"] = p.get("ctrl_targets")
    out["ctrl_functions"] = p.get("ctrl_functions")
    out["exp"] = p.get("exp")
    blocks = []
    for b in p["blocks"]:
        names = []
        try:
            meta = json.loads(cli("params", b["module"], b["algorithm"]))
            names = [q["name"] for q in meta["params"]]
        except ToolError:
            pass
        params = {f"{i}:{n}": v for i, (n, v) in enumerate(zip(names, b["params"]))} \
            if names else b["params"]
        blocks.append({"module": b["module"], "on": b["on"], "algorithm": b["algorithm"],
                       "algorithm_name": b["algorithm_name"], "params": params})
    out["blocks"] = blocks
    return out


def t_read_current_preset(a):
    return preset_view(cli_json("current"))


def t_read_saved_preset(a):
    return preset_view(cli_json("--bank", int(a["bank"]), "show", a["label"]))


def t_list_presets(a):
    data = cli_json("sync", timeout=120)
    return [f'bank {p["bank"]} {p["label"]} {p["name"]}' for p in data["presets"]]


def t_list_algorithms(a):
    return json.loads(cli("algos", module(a["module"])))


def t_algorithm_params(a):
    args = ["params", module(a["module"])]
    if a.get("code") is not None:
        args.append(int(a["code"]))
    return json.loads(cli(*args))


def t_set_param(a):
    m, i, v = module(a["module"]), int(a["param"]), int(a["value"])
    meta = json.loads(cli("params", m))  # the block's current algorithm
    ps = {q["index"]: q for q in meta["params"]}
    if i not in ps:
        raise ToolError(f"{meta['name']} has no parameter {i}; valid: {sorted(ps)}")
    q = ps[i]
    if not q["min"] <= v <= q["max"]:
        raise ToolError(f"{q['name']} takes {q['min']:g}..{q['max']:g}, got {v}")
    return cli("set", m, i, v).strip()


def t_switch_module(a):
    return cli("switch", module(a["module"]), "on" if a["on"] else "off").strip()


def t_set_algorithm(a):
    # The CLI parks quick knobs that point at this block, changes the effect and points them back
    # (a USB effect change with a quick knob on that block crashes the Ampero One, audio.c:2944).
    return cli("algo", module(a["module"]), a["algorithm"]).strip() + \
        " (its parameters are now the defaults)"


def t_set_volume(a):
    return cli("volume", int(a["volume"])).strip()


def t_set_tempo(a):
    return cli("tempo", int(a["bpm"])).strip()


def t_select_preset(a):
    cli("--bank", int(a["bank"]), "select", a["label"])
    p = cli_json("current")
    return f'now on bank {p["bank"]} {p["label"]} "{p["name"]}" (unsaved edits on the old preset are lost)'


def t_diff_with_saved(a):
    return cli("diff").strip()


def t_save_preset(a):
    if a.get("confirm") is not True:
        raise ToolError("save_preset needs confirm=true, set only after the user agreed to overwrite this slot")
    bank, label = 1, a["label"]  # the One saves only into the user bank (bank 1)
    old = cli_json("--bank", bank, "show", label)
    os.makedirs(BACKUPS, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    path = os.path.join(BACKUPS, f"before-save-bank{bank}-{label}-{stamp}.json")
    with open(path, "w") as f:
        json.dump(old, f, indent=2)
    args = ["--bank", 1, "save", label]  # the official editor saves with bank byte 1
    if a.get("name"):
        args.append(a["name"])
    cli(*args)
    new = cli_json("--bank", 1, "show", label)
    msg = f'saved into bank 1 {label} "{new["name"]}"'
    return f'{msg}. Old contents ("{old["name"]}") backed up to {path}'


MOD = {"type": "string", "enum": MODULES,
       "description": "Block: FX1, FX2, AMP, NR (noise gate), CAB, EQ, FX3, DLY, RVB"}
LABEL = {"type": "string", "description": "Preset label like P02-2 (P01-1 … P33-3)"}
BANK = {"type": "integer", "enum": [0, 1], "description": "Bank 0 or 1 (see list_presets)"}

TOOLS = {
    "read_current_preset": (t_read_current_preset,
        "Read the pedal's current preset (edit buffer, including unsaved changes): blocks, algorithms, named parameter values, volume, tempo, chain, CTRL and EXP assignments.",
        {}, []),
    "read_saved_preset": (t_read_saved_preset, "Read a preset as stored in the pedal's memory.",
        {"bank": BANK, "label": LABEL}, ["bank", "label"]),
    "list_presets": (t_list_presets, "List all 198 presets (bank, label, name). Takes ~2 s.", {}, []),
    "list_algorithms": (t_list_algorithms, "List the algorithms (amp models, effects…) available for a block, with codes.",
        {"module": MOD}, ["module"]),
    "algorithm_params": (t_algorithm_params,
        "Parameter names, ranges and options of an algorithm. Without code: the block's current algorithm, with current values.",
        {"module": MOD, "code": {"type": "integer"}}, ["module"]),
    "set_param": (t_set_param,
        "Change one parameter of a block in the current preset (live, not saved). param is the index from algorithm_params; value is the raw value within min..max.",
        {"module": MOD, "param": {"type": "integer"}, "value": {"type": "integer"}}, ["module", "param", "value"]),
    "switch_module": (t_switch_module, "Turn a block on or off in the current preset (live, not saved).",
        {"module": MOD, "on": {"type": "boolean"}}, ["module", "on"]),
    "set_algorithm": (t_set_algorithm,
        "Change a block's algorithm (e.g. another amp or cab model) in the current preset, by name or code (live, not saved). Its parameters reset to defaults, and quick knobs that pointed at the block now point at its setting 0, as when changed on the pedal. Refused if an expression-pedal assignment points at the block.",
        {"module": MOD, "algorithm": {"type": "string", "description": "Name (e.g. 'Spring') or numeric code"}},
        ["module", "algorithm"]),
    "set_volume": (t_set_volume, "Set the current preset's patch volume, 0-99 (live, not saved).",
        {"volume": {"type": "integer", "minimum": 0, "maximum": 99}}, ["volume"]),
    "set_tempo": (t_set_tempo, "Set the current preset's tempo, 40-250 BPM (live, not saved).",
        {"bpm": {"type": "integer", "minimum": 40, "maximum": 250}}, ["bpm"]),
    "select_preset": (t_select_preset, "Switch the pedal to another preset. Unsaved edits on the current one are lost.",
        {"bank": BANK, "label": LABEL}, ["bank", "label"]),
    "diff_with_saved": (t_diff_with_saved, "Show which bytes of the current preset differ from its saved copy (empty list = no unsaved changes).", {}, []),
    "save_preset": (t_save_preset,
        "Write the current preset (edit buffer) into a slot of the user bank (bank 1), overwriting it. Only call after the user explicitly agreed to overwrite that slot; pass confirm=true. The old contents are backed up to a JSON file first.",
        {"label": LABEL, "name": {"type": "string", "description": "Up to 16 ASCII characters; default keeps the current name"},
         "confirm": {"type": "boolean"}}, ["label", "confirm"]),
}


def handle(req):
    method, rid = req.get("method"), req.get("id")
    if method == "initialize":
        return {"protocolVersion": req.get("params", {}).get("protocolVersion", "2025-06-18"),
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "ampero-one", "version": "0.1.0"}}
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": [{"name": n, "description": d,
                           "inputSchema": {"type": "object", "properties": props, "required": req_}}
                          for n, (_, d, props, req_) in TOOLS.items()]}
    if method == "tools/call":
        p = req.get("params", {})
        tool = TOOLS.get(p.get("name"))
        if not tool:
            return {"content": [{"type": "text", "text": f"unknown tool {p.get('name')}"}], "isError": True}
        try:
            res = tool[0](p.get("arguments") or {})
            text = res if isinstance(res, str) else json.dumps(res, ensure_ascii=False)
            return {"content": [{"type": "text", "text": text or "ok"}]}
        except (ToolError, KeyError, ValueError) as e:
            return {"content": [{"type": "text", "text": f"error: {e}"}], "isError": True}
    if rid is None:
        return None  # notification
    raise LookupError(method)


def main():
    for line in sys.stdin:
        if not line.strip():
            continue
        req = json.loads(line)
        try:
            result = handle(req)
            if req.get("id") is None:
                continue
            resp = {"jsonrpc": "2.0", "id": req["id"], "result": result}
        except LookupError as e:
            resp = {"jsonrpc": "2.0", "id": req.get("id"), "error": {"code": -32601, "message": f"method not found: {e}"}}
        sys.stdout.write(json.dumps(resp) + "\n")
        sys.stdout.flush()


if __name__ == "__main__":
    main()
