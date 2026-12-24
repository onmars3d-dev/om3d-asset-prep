# SPDX-License-Identifier: GPL-3.0-or-later
"""Naming convention helpers.

Pure Python (no bpy), so this module can be tested anywhere (tests/test_naming.py).
Default convention: SM_<Asset>_<Part>_low / SM_<Asset>_<Part>_high[_<Tag>]
<Part> is optional so single-piece props (SM_Crate_low) still pass.

Everything about names lives here: what the convention looks like (Convention),
how an old name is turned into convention pieces (token, part_from_name,
tag_from_name, role_from_name), how a free name is found (numbered), and how
a name is made safe for disk (safe_name). The callers (Fix > Rename, Name Pairs,
Batch Export) decide which objects to rename; this module decides the text.
"""
import re
import unicodedata
from dataclasses import dataclass

TOKEN = r"[A-Za-z0-9]+"

DUP_SUFFIX = re.compile(r"\.\d{3,}$")

# Unreal collision prefixes. These follow Unreal's own rule, not ours.
COLLISION = re.compile(r"^U(CX|BX|SP|CP)_")

# Names other DCCs and importers hand out. Checked after stripping .001.
JUNK_PATTERNS = (
    # Maya
    re.compile(r"^(polySurface|pCube|pSphere|pCylinder|pPlane|pTorus|pCone|pPipe|"
               r"pHelix|pPyramid|pPrism|pDisc|pSolid|transform|group|null)\d*$"),
    # 3ds Max (Box001, Sphere012)
    re.compile(r"^(Box|Sphere|Cylinder|Plane|Teapot|Object|Line|Shape|Group|Torus|Cone)\d{2,}$"),
    # Generic importer names
    re.compile(r"^(Mesh|mesh|Geometry|geometry|Default|default|Node|node|Object|object|"
               r"Model|model|Untitled|untitled)([_.]?\d*)$"),
)

BLENDER_DEFAULTS = re.compile(
    r"^(Cube|Sphere|UVSphere|Cylinder|Plane|Icosphere|Torus|Cone|Circle|Suzanne|Grid|Monkey)$")

# Words artists use for low and high poly, whatever the convention's own suffixes are.
_ROLE_WORD = re.compile(r"(?i)^(low|lo|lp|lowpoly|high|hi|hp|highpoly)$")
_HIGH_WORD = re.compile(r"(?i)(?<![a-z])(highpoly|high|hi|hp)(?![a-z])")
_LOW_OR_HIGH = re.compile(r"(?i)(?<![a-z])(?:lowpoly|low|lo|lp|(highpoly|high|hi|hp))(?![a-z])")
_NUMBER = re.compile(r"^\d+$")
_LOD = re.compile(r"^(?P<base>.+?)[\W_]+LOD(?P<n>\d+)$", re.IGNORECASE)   # any separator
_UNSAFE_ON_DISK = re.compile(r'[<>:"/\\|?*\x00-\x1f]')

# Latin letters that Unicode doesn't split into a plain letter and an accent.
_PLAIN = str.maketrans({
    "ß": "ss", "ẞ": "SS", "æ": "ae", "Æ": "Ae", "œ": "oe", "Œ": "Oe", "ø": "o", "Ø": "O",
    "ł": "l", "Ł": "L", "đ": "d", "Đ": "D", "ð": "d", "Ð": "D", "þ": "th", "Þ": "Th",
    "ħ": "h", "Ħ": "H", "ı": "i", "ə": "e", "Ə": "E"})


def without_accents(text):
    """'Kühlschrank' -> 'Kuhlschrank', 'Größe' -> 'Grosse'. Letters that aren't Latin stay."""
    text = unicodedata.normalize("NFKD", text.translate(_PLAIN))
    return "".join(c for c in text if not unicodedata.combining(c))


def strip_dup_suffix(name):
    return DUP_SUFFIX.sub("", name)


def has_dup_suffix(name):
    return bool(DUP_SUFFIX.search(name))


def is_collision_name(name):
    return bool(COLLISION.match(name))


def is_junk_name(name, include_blender_defaults=True):
    base = strip_dup_suffix(name)
    if any(p.match(base) for p in JUNK_PATTERNS):
        return True
    return include_blender_defaults and bool(BLENDER_DEFAULTS.match(base))


def without_prefix(name, prefix):
    """'SM_Crate' -> 'Crate' with the prefix SM_. A prefix without a separator at its end doesn't
    cut a word that only starts with the same letters: with SM, 'Smoke' stays 'Smoke'."""
    rest = name[len(prefix):]
    if not name.lower().startswith(prefix.lower()) or prefix[-1:].isalnum() and rest[:1].islower():
        return name
    return rest


def _words(text):
    return [w for w in re.split(r"[^A-Za-z0-9]+", without_accents(text)) if w]


def _camel(words):
    return "".join(w[:1].upper() + w[1:] for w in words)


def token(text):
    """Free text as one CamelCase word, low/high words dropped: 'crate_lid-01' -> 'CrateLid01'."""
    return _camel(w for w in _words(text) if not _ROLE_WORD.match(w))


def role_from_name(name):
    """'high' when the last low or high word in an old name is a high one (high, hi, hp, highpoly),
    else 'low': 'lid_hp' is a high, 'high_chair_low' and 'lid' are lows."""
    found = _LOW_OR_HIGH.findall(without_accents(name))   # '' for each low word
    return "high" if found and found[-1] else "low"


def split_high(name):
    """(name up to its last high-poly word, the words after it as a tag):
    'lid_high_bolts' -> ('lid_high', 'Bolts'). A number alone is not a tag: 'lid_high_01'."""
    name = without_accents(name)
    ends = [m.end() for m in _HIGH_WORD.finditer(name)]
    tag = token(name[ends[-1]:]) if ends else ""
    return (name, "") if not tag or _NUMBER.match(tag) else (name[:ends[-1]], tag)


def part_from_name(name, prefix="", asset="", keep_numbers=False, repeat_asset=True):
    """<Part> from an old object name, or '' when the name says nothing useful.

    'Cylinder.015' -> '' (junk), 'Scale_Viewfinder.014' -> 'ScaleViewfinder'.
    A leading convention prefix and asset word are dropped, so 'SM_Crate_Lid'
    with asset Crate gives 'Lid', not 'SMCrateLid'.

    The two renamers differ on purpose, so the differences are options:
      keep_numbers  'crate_lid_01' -> 'Lid01' when True (Fix > Rename), 'Lid' when
                    False (Name Pairs, which numbers duplicates itself).
      repeat_asset  an object named just like its asset ('Crate') gives 'Crate' when
                    True (Name Pairs) and '' when False (Fix > Rename, which then uses
                    the asset name without a part: SM_Crate_low).
    """
    if is_junk_name(name):
        return ""
    base = without_prefix(strip_dup_suffix(name), prefix)
    words = [w for w in _words(base) if not _ROLE_WORD.match(w)
             and (keep_numbers or not _NUMBER.match(w))]
    if asset and len(words) > 1 and words[0].lower() == asset.lower():
        words = words[1:]
    part = _camel(words)
    if not repeat_asset and part.lower() == asset.lower():
        return ""
    return part


def tag_from_name(name, low_name=None):
    """Extra words on a high beyond its base ('Cube.001_screw_01' -> 'Screw01').
    The base is a generic first word (Cube, pCube...) or the words of its low's name;
    the numbers right after it (.001, 015) belong to the base too."""
    words = [w for w in _words(strip_dup_suffix(name)) if not _ROLE_WORD.match(w)]
    low_words = [w.lower() for w in _words(strip_dup_suffix(low_name or ""))
                 if not _ROLE_WORD.match(w) and not _NUMBER.match(w)]
    if words and (BLENDER_DEFAULTS.match(words[0])
                  or any(p.match(words[0]) for p in JUNK_PATTERNS)):
        words = words[1:]
    else:
        k = 0
        while words and k < len(low_words):
            if _NUMBER.match(words[0]):
                words = words[1:]
            elif words[0].lower() == low_words[k]:
                words = words[1:]
                k += 1
            else:
                break
    while words and _NUMBER.match(words[0]):
        words = words[1:]
    return _camel(words)


def numbered(base, is_free):
    """base if is_free(base), else the first free of base02, base03, ..."""
    text, n = base, 2
    while not is_free(text):
        text = f"{base}{n:02d}"
        n += 1
    return text


def safe_name(name):
    """A free-text name made safe as a folder or file name ('Props/Old' -> 'Props_Old')."""
    out = _UNSAFE_ON_DISK.sub("_", name).strip(" .")
    return out or "Asset"


def split_lod(name):
    """(name without its LOD suffix, LOD level): 'SM_Crate_low_LOD1' -> ('SM_Crate_low', 1)."""
    m = _LOD.match(name)
    return (m.group("base"), int(m.group("n"))) if m else (name, 0)


@dataclass(frozen=True)
class Convention:
    prefix: str = "SM_"
    sep: str = "_"
    low: str = "low"
    high: str = "high"
    require_suffix: bool = True

    def _parts(self):
        sep = self.sep or "_"
        low = self.low or "low"
        high = self.high or "high"
        return sep, low, high

    def regex(self):
        sep, low, high = self._parts()
        s, lo, hi = re.escape(sep), re.escape(low), re.escape(high)
        # A token that isn't the low/high keyword sitting on its own.
        word = rf"(?!(?:{lo}|{hi})(?:{s}|$)){TOKEN}"
        body = rf"(?P<asset>{word})(?:{s}(?P<part>{word}))?"
        suffix = rf"(?:(?P<low>{lo})|(?P<high>{hi})(?:{s}(?P<tag>{TOKEN}))?)"
        tail = rf"{s}{suffix}" if self.require_suffix else rf"(?:{s}{suffix})?"
        return re.compile(rf"^{re.escape(self.prefix)}{body}{tail}$")

    def parse(self, name):
        """Return {asset, part, role, tag} or None if the name doesn't fit."""
        m = self.regex().match(name)
        if not m:
            return None
        role = "low" if m.group("low") else ("high" if m.group("high") else None)
        return {"asset": m.group("asset"), "part": m.group("part"),
                "role": role, "tag": m.group("tag")}

    def matches(self, name):
        return self.parse(name) is not None

    def make(self, asset, part=None, role="low", tag=None):
        sep, low, high = self._parts()
        bits = [asset] + ([part] if part else [])
        if role:
            bits.append(low if role == "low" else high)
            if role == "high" and tag:
                bits.append(tag)
        return self.prefix + sep.join(bits)

    def plain_words(self, name):
        """An old name with your own low or high suffix as the plain word, which the functions
        above know: 'lid_HighRes_bolts' -> 'lid_high_bolts' when High Suffix is 'highres'.
        Only the last one in the name counts."""
        _sep, low, high = self._parts()
        letter = r"[^\W\d_]"
        found = [*re.finditer(rf"(?<!{letter})(?:{re.escape(low)}|{re.escape(high)})(?!{letter})",
                              name, re.IGNORECASE)]
        if not found:
            return name
        start, end = found[-1].span()
        word = name[start:end]
        is_low = word == low or word != high and word.lower() == low.lower()   # can be lo and LO
        return name[:start] + ("low" if is_low else "high") + name[end:]

    def asset_token(self, text):
        """<Asset> from the name of a collection or from what was typed: 'SM_crate_low' -> 'Crate'."""
        return token(self.plain_words(without_prefix(text, self.prefix)))

    def strip_low(self, name):
        """'SM_Crate_low' -> 'SM_Crate'. Other names come back unchanged."""
        sep, low, _high = self._parts()
        tail = sep + low
        return name[:-len(tail)] if name.endswith(tail) else name

    def collision_asset(self, name):
        """Asset a collision mesh belongs to, from UCX_SM_<Asset>_..., or None."""
        rest = name[4:]
        if not rest.startswith(self.prefix):
            return None
        asset = re.match(TOKEN, rest[len(self.prefix):])
        return asset.group() if asset else None

    def describe(self):
        sep, low, high = self._parts()
        return f"{self.prefix}<Asset>{sep}<Part>{sep}{low} / {high}"
