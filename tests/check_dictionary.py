#!/usr/bin/env python3
"""Check tone_dictionary.json against the pedal's parameter data: every model exists in its
block, every parameter exists for that model, every value is within its display range."""
import json, os, sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PARAMS = json.load(open(os.path.join(HERE, "ampero-re", "client", "assets", "params.json")))
D = json.load(open(os.path.join(HERE, "tone_dictionary.json")))
BLOCKS = ["FX1", "FX2", "AMP", "NR", "CAB", "EQ", "FX3", "DLY", "RVB"]


def model(block, name):
    for key, alg in PARAMS.items():
        if key.split(":")[0] == block and alg["name"] == name:
            return alg
    return None


problems = []
for t, e in D["effect_types"].items():
    for b in [e["block"], *e.get("also", [])]:
        for m in e["models"]:
            if not model(b, m):
                problems.append(f"effect_types/{t}: {m!r} not in {b}")
for g, e in D["gear_aliases"].items():
    if g.startswith("_"):
        continue
    for m in e["models"]:
        if not model(e["block"], m):
            problems.append(f"gear_aliases/{g}: {m!r} not in {e['block']}")
    if "cab" in e and not model("CAB", e["cab"]):
        problems.append(f"gear_aliases/{g}: cab {e['cab']!r} not in CAB")
for a, e in D["archetypes"].items():
    for b, spec in e["blocks"].items():
        if b not in BLOCKS:
            problems.append(f"archetypes/{a}: unknown block {b}")
            continue
        if "model" not in spec:
            continue
        alg = model(b, spec["model"])
        if not alg:
            problems.append(f"archetypes/{a}/{b}: {spec['model']!r} not in {b}")
            continue
        by_name = {p["name"]: p for p in alg["params"]}
        for pname, v in spec.get("params", {}).items():
            p = by_name.get(pname)
            if not p:
                problems.append(f"archetypes/{a}/{b}: {spec['model']} has no {pname!r} "
                                f"(has {', '.join(by_name)})")
            elif not p["display_min"] <= v <= p["display_max"]:
                problems.append(f"archetypes/{a}/{b}: {pname}={v} outside "
                                f"{p['display_min']}..{p['display_max']}")

n = (sum(len(e["models"]) for e in D["effect_types"].values())
     + sum(len(e["models"]) for k, e in D["gear_aliases"].items() if not k.startswith("_")))
print(f"{len(D['effect_types'])} effect types, {len(D['gear_aliases']) - 1} gear aliases, "
      f"{len(D['archetypes'])} archetypes, {n} model references")
print("\n".join(problems) or "all names, parameters and ranges OK")
sys.exit(1 if problems else 0)
