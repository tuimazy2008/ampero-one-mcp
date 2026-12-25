#!/usr/bin/env python3
"""End-to-end check of every MCP tool against a connected Ampero One.

Drives mcp_server.py over stdio exactly like an MCP client. Works on user-bank presets
and discards every live edit at the end by reselecting the preset. The only write to
memory is save_preset of an unchanged preset onto its own slot, checked to be identical.

    python3 tests/validate_mcp.py [--bank 1 --label P02-2] [--no-save]
"""
import argparse
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SERVER = os.path.join(HERE, "..", "mcp_server.py")


class Client:
    def __init__(self):
        self.p = subprocess.Popen([sys.executable, SERVER], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, text=True)
        self.n = 0

    def rpc(self, method, params=None):
        self.n += 1
        self.p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": self.n, "method": method,
                                       "params": params or {}}) + "\n")
        self.p.stdin.flush()
        return json.loads(self.p.stdout.readline())

    def call(self, name, **args):
        r = self.rpc("tools/call", {"name": name, "arguments": args})["result"]
        return r.get("isError", False), r["content"][0]["text"]


results = []


def check(name, ok, detail=""):
    results.append((name, ok))
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"  — {detail}" if detail else ""))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bank", type=int, default=1)
    ap.add_argument("--label", default="P02-2")
    ap.add_argument("--exp-label", default="P03-1", help="user preset with an EXP assignment on AMP")
    ap.add_argument("--no-save", action="store_true")
    a = ap.parse_args()
    c = Client()

    init = c.rpc("initialize", {"protocolVersion": "2025-06-18"})["result"]
    check("initialize", init["serverInfo"]["name"] == "ampero-one")
    tools = {t["name"] for t in c.rpc("tools/list")["result"]["tools"]}
    check("tools/list", len(tools) == 13, f"{len(tools)} tools")

    err, txt = c.call("select_preset", bank=a.bank, label=a.label)
    check("select_preset", not err and a.label in txt, txt)
    err, txt = c.call("read_current_preset")
    p0 = json.loads(txt) if not err else {}
    check("read_current_preset", not err and p0.get("label") == a.label, p0.get("name", txt))
    err, txt = c.call("read_saved_preset", bank=a.bank, label=a.label)
    check("read_saved_preset", not err and json.loads(txt)["name"] == p0["name"])
    err, txt = c.call("list_presets")
    check("list_presets", not err and len(json.loads(txt)) == 198)
    err, txt = c.call("list_algorithms", module="AMP")
    check("list_algorithms", not err and len(json.loads(txt)) > 50, f"{len(json.loads(txt))} amps")
    err, txt = c.call("algorithm_params", module="AMP")
    amp = json.loads(txt)
    check("algorithm_params (current)", not err and all(q["current"] is not None for q in amp["params"]),
          amp["name"])

    # live edits, each read back
    def amp_block():
        return next(b for b in json.loads(c.call("read_current_preset")[1])["blocks"] if b["module"] == "AMP")

    old = amp["params"][0]["current"]
    new = 40 if old != 40 else 41
    err, txt = c.call("set_param", module="AMP", param=0, value=new)
    check("set_param", not err and list(amp_block()["params"].values())[0] == new, txt)
    err, txt = c.call("set_param", module="AMP", param=99, value=1)
    check("set_param refuses unknown parameter", err, txt)
    err, txt = c.call("set_param", module="AMP", param=0, value=100000)
    check("set_param refuses out-of-range value", err, txt)

    dly_on = next(b for b in p0["blocks"] if b["module"] == "DLY")["on"]
    err, txt = c.call("switch_module", module="DLY", on=not dly_on)
    now = next(b for b in json.loads(c.call("read_current_preset")[1])["blocks"] if b["module"] == "DLY")["on"]
    check("switch_module", not err and now == (not dly_on), txt)

    err, txt = c.call("set_volume", volume=33)
    check("set_volume", not err and json.loads(c.call("read_current_preset")[1])["volume"] == 33, txt)
    err, txt = c.call("set_tempo", bpm=140)
    check("set_tempo", not err and json.loads(c.call("read_current_preset")[1])["tempo"] == 140, txt)

    for mod, alg in (("AMP", "Voxy 30HW Norm"), ("AMP", "Black Twin"), ("CAB", "0"), ("RVB", "Room")):
        err, txt = c.call("set_algorithm", module=mod, algorithm=alg)
        blk = next(b for b in json.loads(c.call("read_current_preset")[1])["blocks"] if b["module"] == mod)
        want = alg if not alg.isdigit() else None
        ok = not err and (blk["algorithm_name"] == want if want else blk["algorithm"] == int(alg))
        check(f"set_algorithm {mod} -> {alg}", ok, txt)
    knobs = json.loads(c.call("read_current_preset")[1])
    err, txt = c.call("diff_with_saved")
    check("diff_with_saved shows the edits", not err and "0x" in txt)

    # discard everything
    c.call("select_preset", bank=a.bank, label=a.label)
    err, txt = c.call("diff_with_saved")
    check("reselect discards all edits", not err and "0x" not in txt)

    # refusals
    err, txt = c.call("save_preset", label=a.label)
    check("save_preset refuses without confirm", err, txt)
    c.call("select_preset", bank=a.bank, label=a.exp_label)
    # the expression pedal drives its target live, so compare against the state just before
    before = c.call("diff_with_saved")[1]
    err, txt = c.call("set_algorithm", module="AMP", algorithm="Black Twin")
    check("set_algorithm refuses AMP with EXP assignment", err and "expression" in txt, txt[:90])
    err, txt = c.call("diff_with_saved")
    check("refusal sent nothing", not err and txt == before)

    if not a.no_save:
        c.call("select_preset", bank=a.bank, label=a.label)
        before = json.loads(c.call("read_saved_preset", bank=a.bank, label=a.label)[1])
        err, txt = c.call("save_preset", label=a.label, confirm=True)
        after = json.loads(c.call("read_saved_preset", bank=a.bank, label=a.label)[1])
        check("save_preset (unchanged preset onto itself)", not err and before == after, txt[:100])
    else:
        c.call("select_preset", bank=a.bank, label=a.label)

    failed = [n for n, ok in results if not ok]
    print(f"\n{len(results) - len(failed)}/{len(results)} passed" + (f"; failed: {failed}" if failed else ""))
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
