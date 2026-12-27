"""Rebuild src/unofficial_bambu_mcp/data/setting_rules.json from Bambu Studio's PrintConfig.cpp: the type, range and
choices of every setting, which the server checks values against. Run it after a new Bambu Studio version, with the
file of every version to support, oldest first. A value that one of them takes is accepted (the widest range, all the
choices), so nobody is refused a valid value because of the version they have:

    uv run python scripts/gen_setting_rules.py 02.08.02.61=old/PrintConfig.cpp 02.09.02.65=new/PrintConfig.cpp
(src/libslic3r/PrintConfig.cpp of https://github.com/bambulab/BambuStudio, at the tag of each version)
"""
import json
import os
import re
import sys

OUT = os.path.join(os.path.dirname(__file__), "..", "src", "unofficial_bambu_mcp", "data", "setting_rules.json")
TYPES = {"coInt": "int", "coInts": "int", "coBool": "bool", "coBools": "bool", "coFloat": "float", "coFloats": "float",
         "coPercent": "percent", "coPercents": "percent", "coFloatOrPercent": "float_or_percent",
         "coFloatsOrPercents": "float_or_percent", "coEnum": "enum", "coEnums": "enum"}


def number(text, consts):
    text = text.strip().rstrip("f")
    sign = -1 if text.startswith("-") else 1
    text = text.lstrip("-")
    try:
        return sign * float(consts.get(text, text))
    except ValueError:
        return None


def parse(src):
    src = re.sub(r"/\*.*?\*/", "", src, flags=re.S)
    src = "\n".join(ln for ln in src.splitlines() if not ln.lstrip().startswith("//"))
    consts = dict(re.findall(r"const int (\w+)\s*=\s*(\d+);", src))
    rules, by_var = {}, {}
    chunks = re.split(r"(?=\n[^\n]*\badd(?:_nullable)?\(\s*(?:\"|opt_key))", src)
    for c in chunks[1:]:
        m = re.search(r"\badd(?:_nullable)?\(\s*\"(\w+)\"\s*,\s*(co\w+)", c)
        if not m or TYPES.get(m.group(2)) is None:
            continue
        r = {"type": TYPES[m.group(2)]}
        for side in ("min", "max"):
            v = re.search(rf"def->{side}\s*=\s*([^;]+);", c)
            n = number(v.group(1), consts) if v else None
            if n is not None:
                r[side] = int(n) if n == int(n) else n
        if "add_nullable(" in c[:c.find(m.group(1))] or re.search(r"def->nullable\s*=\s*true", c):
            r["nil"] = True
        if r["type"] == "enum":
            r["values"] = re.findall(r"def->enum_values\.(?:push|emplace)_back\(\s*\"([^\"]*)\"\s*\)", c)
            same = re.search(r"def->enum_values\s*=\s*(\w+)->enum_values", c)
            if same:
                r["values"] = list(by_var.get(same.group(1), [])) + r["values"]
            if not r["values"]:
                continue                                     # choices built in code: nothing to check against
        var = re.search(r"(?:auto|ConfigOptionDef)\s*\*?\s*(def_\w+)\s*=\s*def\s*=", c)
        if var:
            by_var[var.group(1)] = r.get("values", [])
        rules[m.group(1)] = r
    # filament_<key> overrides of printer and process settings are declared in loops, with the rule of <key>
    for name in ("filament_extruder_override_keys", "filament_overhang_override_keys"):
        block = re.search(rf"{name}\s*=\s*\{{(.*?)\}};", src, re.S)
        for key in re.findall(r"\"(filament_\w+)\"", block.group(1) if block else ""):
            base = rules.get(key.removeprefix("filament_"))
            if base:
                rules[key] = {**base, "nil": True}
    return rules


def widest(a, b):
    """One rule that takes what either takes. None (no rule) if the setting is not of the same type in both."""
    if a["type"] != b["type"]:
        return None
    out = {"type": a["type"]}
    for side, pick in (("min", min), ("max", max)):
        if side in a and side in b:
            out[side] = pick(a[side], b[side])
    if a.get("nil") or b.get("nil"):
        out["nil"] = True
    if "values" in a:
        out["values"] = a["values"] + [v for v in b["values"] if v not in a["values"]]
    return out


if __name__ == "__main__":
    versions, rules = [], {}
    for arg in sys.argv[1:]:
        version, path = arg.split("=", 1)
        versions.append(version)
        with open(path, encoding="utf-8") as f:
            for k, r in parse(f.read()).items():
                rules[k] = widest(rules[k], r) if rules.get(k) else r if k not in rules else None
    rules = {k: r for k, r in rules.items() if r}
    with open(OUT, "w", encoding="utf-8", newline="\n") as f:
        f.write('{\n"bambu_studio": ' + json.dumps(versions) + ',\n"rules": {\n')
        f.write(",\n".join(f"{json.dumps(k)}: {json.dumps(v)}" for k, v in sorted(rules.items())))
        f.write("\n}\n}\n")
    print(len(rules), "settings")
