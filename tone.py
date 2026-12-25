"""Model catalog, name resolution, unit conversion and the tone dictionary for the Ampero One.

All data is local: the pedal's parameter table (ampero-re/client/assets/params.json) and
tone_dictionary.json. Nothing here talks to the pedal.
"""
import difflib
import json
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
MODULES = ["FX1", "FX2", "AMP", "NR", "CAB", "EQ", "FX3", "DLY", "RVB"]
_PARAMS = json.load(open(os.path.join(HERE, "ampero-re", "client", "assets", "params.json")))
DICT = json.load(open(os.path.join(HERE, "tone_dictionary.json")))


class ToneError(Exception):
    pass


def _norm(s):
    return re.sub(r"[^a-z0-9+]", "", str(s).lower())


def algorithms(block):
    """[(code, name)] of a block, named ones only."""
    out = []
    for key, alg in _PARAMS.items():
        b, code = key.split(":")
        if b == block and alg["name"]:
            out.append((int(code), alg["name"]))
    return sorted(out)


def algorithm(block, code):
    return _PARAMS.get(f"{block}:{code}")


def resolve_model(block, text):
    """Model code for `text` in `block`: a code, an exact or near name, a real-gear alias from
    the dictionary or an effect type. Raises ToneError with suggestions."""
    algs = algorithms(block)
    by_norm = {_norm(n): (c, n) for c, n in algs}
    t = str(text).strip()
    if t.isdigit() and algorithm(block, int(t)):
        return int(t), algorithm(block, int(t))["name"]
    if _norm(t) in by_norm:
        return by_norm[_norm(t)]
    low = t.lower()
    for key, e in DICT["gear_aliases"].items():
        if not key.startswith("_") and key in low and e["block"] == block:
            return by_norm[_norm(e["models"][0])]
    for key, e in DICT["effect_types"].items():
        names = [key, *e.get("aliases", [])]
        if any(n in low for n in names) and block in [e["block"], *e.get("also", [])]:
            return by_norm[_norm(e["models"][0])]
    near = difflib.get_close_matches(_norm(t), list(by_norm), n=1, cutoff=0.75)
    if near:
        return by_norm[near[0]]
    contains = [n for c, n in algs if _norm(t) and _norm(t) in _norm(n)]
    if len(contains) == 1:
        return by_norm[_norm(contains[0])]
    hint = contains or [by_norm[n][1] for n in
                        difflib.get_close_matches(_norm(t), list(by_norm), n=5, cutoff=0.3)]
    types = [k for k, e in DICT["effect_types"].items()
             if block in [e["block"], *e.get("also", [])]]
    raise ToneError(f"no model {t!r} in {block}. Closest: {', '.join(hint) or 'none'}. "
                    f"{block} holds: {', '.join(types) or 'see list_algorithms'}.")


def find_param(alg, key):
    """A parameter of `alg` by index or (near) name."""
    ps = alg["params"]
    if isinstance(key, int) or str(key).isdigit():
        i = int(key)
        for p in ps:
            if p["index"] == i:
                return p
    else:
        by = {_norm(p["name"]): p for p in ps}
        if _norm(key) in by:
            return by[_norm(key)]
        near = difflib.get_close_matches(_norm(key), list(by), n=1, cutoff=0.7)
        if near:
            return by[near[0]]
    raise ToneError(f"{alg['name']} has no parameter {key!r}; it has: "
                    + ", ".join(f"{p['name']} ({fmt_range(p)})" for p in ps))


def fmt_range(p):
    if p["options"]:
        return "/".join(p["options"])
    return f"{p['display_min']:g}..{p['display_max']:g}"


def to_raw(p, v):
    """Display value (number, or option text) -> raw value sent to the pedal."""
    if p["options"]:
        if isinstance(v, str) and not v.strip().lstrip("-").isdigit():
            opts = {_norm(o): i for i, o in enumerate(p["options"])}
            if _norm(v) not in opts:
                raise ToneError(f"{p['name']} takes {fmt_range(p)}, got {v!r}")
            return opts[_norm(v)] + int(p["min"])
        v = float(v)
    elif isinstance(v, str):
        v = {"on": 1, "off": 0, "true": 1, "false": 0}.get(v.lower(), v)
        v = float(v)
    dmin, dmax = p["display_min"], p["display_max"]
    if not dmin <= v <= dmax:
        raise ToneError(f"{p['name']} takes {fmt_range(p)}, got {v:g}")
    if dmax == dmin:
        return int(p["min"])
    return int(round(p["min"] + (v - dmin) * (p["max"] - p["min"]) / (dmax - dmin)))


def to_display(p, raw):
    dmin, dmax = p["display_min"], p["display_max"]
    if p["max"] == p["min"]:
        v = dmin
    else:
        v = dmin + (raw - p["min"]) * (dmax - dmin) / (p["max"] - p["min"])
    if p["options"]:
        i = int(round(raw - p["min"]))
        return p["options"][i] if 0 <= i < len(p["options"]) else raw
    return int(round(v)) if float(v).is_integer() or abs(v) >= 10 else round(v, 1)


def named_params(block, code, raw_values):
    alg = algorithm(block, code)
    if not alg:
        return raw_values
    return {p["name"]: to_display(p, raw_values[p["index"]])
            for p in alg["params"] if p["index"] < len(raw_values)}


def find_tone(query, limit=3):
    """Archetypes, gear aliases, effect types and word hints that match a free-text request."""
    q = query.lower()
    words = set(re.findall(r"[\w+/']+", q))
    scored = []
    for name, a in DICT["archetypes"].items():
        score = 0
        for s in a["styles"]:
            if s in q:
                score += 3 + len(s.split())
            else:
                score += len(set(s.split()) & words)
        score += len(set(re.findall(r"[a-z]{4,}", a["description"])) & words) * 0.5
        score += 2 * (name.replace("_", " ") in q)
        if score:
            scored.append((score, name))
    scored.sort(reverse=True)
    out = {"archetypes": {n: DICT["archetypes"][n] for _, n in scored[:limit]}}
    out["gear"] = {k: e for k, e in DICT["gear_aliases"].items()
                   if not k.startswith("_") and k in q}
    out["effect_types"] = {k: e for k, e in DICT["effect_types"].items()
                           if any(n in q for n in [k, *e.get("aliases", [])])}
    out["hints"] = {k: v for k, v in DICT["words"].items()
                    if not k.startswith("_") and any(w in q for w in re.split(r" / | ", k) if len(w) > 3)}
    if not scored:
        out["all_archetypes"] = {n: a["description"] for n, a in DICT["archetypes"].items()}
    return {k: v for k, v in out.items() if v}
