"""Is a value one Bambu Studio can use for a setting? Its command line slices some bad values without a warning
(wall_loops "banana", enable_support "true"), so they are refused, or corrected, when they are set.

The type, range and choices of each setting come from Bambu Studio's own definitions (data/setting_rules.json, made by
scripts/gen_setting_rules.py). Settings missing there (texts, G-code, points, or newer than the table) are only
checked to stay a number when they hold one now."""
import json
import re
from functools import lru_cache
from importlib import resources

_NUMBER = re.compile(r"-?(\d+\.?\d*|\.\d+)")
_WORDS = {"true": "1", "false": "0", "yes": "1", "no": "0", "on": "1", "off": "0"}


@lru_cache(maxsize=1)
def _data():
    with resources.files("unofficial_bambu_mcp").joinpath("data/setting_rules.json").open(encoding="utf-8") as f:
        return json.load(f)


def rule(key):
    return _data()["rules"].get(key)


def _range(r):
    lo, hi = r.get("min"), r.get("max")
    if lo is not None and hi is not None:
        return f" from {lo} to {hi}"
    return f", {lo} or more" if lo is not None else f", {hi} or less" if hi is not None else ""


def _number(key, v, s, r):
    kind = r["type"]
    percent = s.endswith("%")
    body = s[:-1].strip() if percent else s
    want = {"int": "a whole number", "float": "a number", "percent": "a percentage, e.g. '15%',",
            "float_or_percent": "a number or a percentage"}[kind] + _range(r)
    if not _NUMBER.fullmatch(body) or (percent and kind in ("int", "float")):
        raise ValueError(f"{key} must be {want}, not {v!r}")
    n = float(body)
    if kind == "int":
        if n != int(n):
            raise ValueError(f"{key} must be {want}, not {v!r}")
        body = str(int(n))
    if not (percent and kind == "float_or_percent"):      # there the range is for the plain number
        if n < r.get("min", n) or n > r.get("max", n):
            raise ValueError(f"{key} must be {want}, not {v!r}")
    return body + ("%" if percent else "")


def check(key, v, current=None):
    """v as Bambu Studio writes it (a string), or ValueError saying what the setting takes. current: what it holds
    now (a string, or a list of them); a value it already holds is always accepted."""
    s = str(v).strip()
    held = [str(x) for x in (current if isinstance(current, list) else [current]) if x is not None]
    if s in held:
        return s
    r = rule(key)
    if r is None:
        if held and _NUMBER.fullmatch(held[0].strip().rstrip("%")) and s != "nil" and \
                not _NUMBER.fullmatch(s.rstrip("%")):
            raise ValueError(f"{key} is a number (now {held[0]}), not {v!r}")
        return str(v)
    if s == "nil" and r.get("nil"):
        return s
    if r["type"] == "bool":
        s = _WORDS.get(s.lower(), s)
        if s not in ("0", "1"):
            raise ValueError(f"{key} is on or off: give '1' or '0', not {v!r}")
        return s
    if r["type"] == "enum":
        hit = next((x for x in r["values"] if x.lower() == s.lower()), None)
        if hit is None:
            raise ValueError(f"{key} must be one of {r['values']}, not {v!r} "
                             f"(choices of Bambu Studio {', '.join(_data()['bambu_studio'])})")
        return hit
    return _number(key, v, s, r)
