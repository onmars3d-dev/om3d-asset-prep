# SPDX-License-Identifier: GPL-3.0-or-later
"""Name Pairs result rows: what the panel lists after Preview Names or Rename Pairs.

The rows are kept on the scene as one text property, so they survive undo and saving.
Writing that text (encode) and reading it back (decode) both live here, so the format
is defined once. Pure Python (no bpy): tests/test_name_rows.py.
"""
from collections import namedtuple

# In both, new is '' for an object linked from another .blend: it can't be renamed.
# A low and the name it gets. highs: how many highs were matched to it.
Low = namedtuple("Low", "old new highs")
# A high and the name it gets. close_to: name of another low it sits almost as close to
# ('' when the match is clear).
High = namedtuple("High", "old new close_to")
# A high with no low nearby; it is left as it is.
Unmatched = namedtuple("Unmatched", "name reason")
# A collision mesh or an LOD. Those are not part of a bake, so they keep their names.
Kept = namedtuple("Kept", "name reason")

_LINE = "\n"
_FIELD = "\x1f"   # object names can hold "|" and most other characters, but not this one


def encode(rows):
    lines = []
    for r in rows:
        if isinstance(r, Low):
            lines.append(_FIELD.join(("L", r.old, r.new, str(r.highs))))
        elif isinstance(r, High):
            lines.append(_FIELD.join(("H", r.old, r.new, r.close_to)))
        else:
            lines.append(_FIELD.join(("K" if isinstance(r, Kept) else "U", r.name, r.reason)))
    return _LINE.join(lines)


def decode(text):
    """Rows from encode() output. A line that isn't a complete row is skipped."""
    rows = []
    for line in text.split(_LINE) if text else []:
        bits = line.split(_FIELD)
        if bits[0] == "L" and len(bits) == 4 and bits[3].isdigit():
            rows.append(Low(bits[1], bits[2], int(bits[3])))
        elif bits[0] == "H" and len(bits) == 4:
            rows.append(High(bits[1], bits[2], bits[3]))
        elif bits[0] == "U" and len(bits) == 3:
            rows.append(Unmatched(bits[1], bits[2]))
        elif bits[0] == "K" and len(bits) == 3:
            rows.append(Kept(bits[1], bits[2]))
    return rows


def counts(rows):
    """Totals for the panel's summary line. close: highs whose match is worth a look."""
    highs = [r for r in rows if isinstance(r, High)]
    return {"lows": sum(1 for r in rows if isinstance(r, Low)),
            "highs": len(highs),
            "unmatched": sum(1 for r in rows if isinstance(r, Unmatched)),
            "close": sum(1 for r in highs if r.close_to)}
