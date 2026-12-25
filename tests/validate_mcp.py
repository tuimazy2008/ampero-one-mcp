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
    check("tools/list", len(tools) == 15, f"{len(tools)} tools")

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

    def block(m):
        return json.loads(c.call("read_current_preset")[1])["blocks"][m]

    # live edits by parameter name, in display units, each read back
    first = amp["params"][0]["name"]
    new = 40 if block("AMP")["params"][first] != 40 else 41
    err, txt = c.call("set_param", module="AMP", param=first, value=new)
    check("set_param by name", not err and block("AMP")["params"][first] == new, txt)
    err, txt = c.call("set_param", module="AMP", param="NoSuchKnob", value=1)
    check("set_param refuses unknown parameter", err, txt[:80])
    err, txt = c.call("set_param", module="AMP", param=first, value=100000)
    check("set_param refuses out-of-range value", err, txt[:80])

    dly_on = p0["blocks"]["DLY"]["on"]
    err, txt = c.call("switch_module", module="DLY", on=not dly_on)
    check("switch_module", not err and block("DLY")["on"] == (not dly_on), txt)

    err, txt = c.call("set_volume", volume=33)
    check("set_volume", not err and "33" in txt, txt)
    err, txt = c.call("set_tempo", bpm=140)
    check("set_tempo", not err and json.loads(c.call("read_current_preset")[1])["tempo"] == 140, txt)

    for mod, alg, want in (("AMP", "Voxy 30HW Norm", "Voxy 30HW Norm"), ("AMP", "Black Twin", "Black Twin"),
                           ("CAB", "0", "Super Zep 1x6"), ("RVB", "Room", "Room"),
                           ("AMP", "Marshall", "Marshell 800"), ("FX3", "chorus", "Aozora Chorus")):
        err, txt = c.call("set_algorithm", module=mod, algorithm=alg)
        check(f"set_algorithm {mod} -> {alg}", not err and block(mod)["model"] == want, txt)
    err, txt = c.call("set_algorithm", module="AMP", algorithm="Nonexistent Amp 9000")
    check("set_algorithm suggests on unknown name", err and "Closest" in txt, txt[:80])

    # a value above 127 (stored as two 7-bit halves on the One) reads back exactly
    c.call("set_algorithm", module="DLY", algorithm="Analog Eko")
    err, txt = c.call("set_param", module="DLY", param="Time", value=1500)
    check("set_param value above 127 reads back", not err and block("DLY")["params"]["Time"] == 1500, txt)

    # the tone dictionary
    err, txt = c.call("find_tone", query="Comfortably Numb solo")
    check("find_tone finds an archetype", not err and "gilmour_lead" in txt)
    err, txt = c.call("apply_tone", archetype="clean_funk", blocks={"DLY": {"on": False}})
    now = json.loads(c.call("read_current_preset")[1])["blocks"]
    check("apply_tone", not err and "NOT changed" not in txt and now["AMP"]["model"] == "Black Twin"
          and "Comprosso" in (now["FX1"]["model"], now["FX2"]["model"])
          and now["AMP"]["params"]["Treble"] == 65 and now["DLY"]["on"] is False, txt.replace("\n", " | ")[:160])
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
    check("set_algorithm refuses AMP with EXP assignment", err and "expressão" in txt, txt[:90])
    err, txt = c.call("apply_tone", blocks={"AMP": {"model": "Black Twin"}})
    check("apply_tone reports the refused block", not err and "AMP: NOT changed" in txt, txt[:90])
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
