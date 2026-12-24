# SPDX-License-Identifier: GPL-3.0-or-later
"""Bake Prep core: pair _low and _high objects by name, check each pair,
explode pairs apart, and write bake-group collections.

Pairing keys off the naming convention Scene Prep enforces:
    SM_<Asset>_<Part>_low   pairs with   SM_<Asset>_<Part>_high[_<Tag>]
so one low can have several highs (_high, _high_bolts, _high_trim).
"""
import hashlib
import math
from dataclasses import dataclass, field

import bpy
import numpy as np
from mathutils import Vector

from . import mesh_checks
from . import naming
from . import scene_checks
from . import turned_off
from .placing import FLAT, constrained, cutters, dependents, depth, flat, shapers

STACKED_PROP = "om3d_stacked_uvs"     # on a low: its overlapping UVs are on purpose
EXPLODE_PROP = "om3d_explode_offset"  # world offset added by Explode, removed by Reset
PLACE_PROP = "om3d_explode_place"     # the location before and after Explode, six numbers
PARENT_PROP = "om3d_explode_parent"   # the parent it had then, if any
GROUP_PROP = "om3d_bake_group"        # marks collections Bake Groups created

AXES = {"X": 0, "Y": 1, "Z": 2}


@dataclass
class Pair:
    asset: str
    part: str
    base: str                                  # SM_<Asset>_<Part>, the bake group name
    lows: list = field(default_factory=list)   # objects
    highs: list = field(default_factory=list)
    problems: list = field(default_factory=list)


@dataclass
class PairResult:
    pairs: list = field(default_factory=list)          # complete pairs, sorted by base
    lone_lows: list = field(default_factory=list)      # Pair with no highs
    lone_highs: list = field(default_factory=list)     # Pair with no lows
    off_convention: list = field(default_factory=list)  # mesh objects whose name doesn't parse

    def assets(self):
        return sorted({p.asset for p in self.pairs})


def base_name(conv, asset, part):
    return conv.make(asset, part, role=None)


def find_pairs(objects, conv, check=True):
    """Group mesh objects into low/high pairs by name."""
    groups = {}
    res = PairResult()
    for obj in objects:
        if obj.type != "MESH" or naming.is_collision_name(obj.name):
            continue
        info = conv.parse(naming.strip_dup_suffix(obj.name))
        if info is None or info["role"] is None:
            res.off_convention.append(obj)
            continue
        key = (info["asset"], info["part"] or "")
        pair = groups.get(key)
        if pair is None:
            pair = groups[key] = Pair(info["asset"], info["part"] or "",
                                      base_name(conv, info["asset"], info["part"]))
        (pair.lows if info["role"] == "low" else pair.highs).append(obj)
    for key in sorted(groups):
        pair = groups[key]
        pair.lows.sort(key=lambda o: o.name)
        pair.highs.sort(key=lambda o: o.name)
        if pair.lows and pair.highs:
            if check:
                pair.problems = check_pair(pair)
            res.pairs.append(pair)
        elif pair.lows:
            res.lone_lows.append(pair)
        else:
            res.lone_highs.append(pair)
    res.off_convention.sort(key=lambda o: o.name)
    return res


# --------------------------------------------------------------------------
# Per-pair checks
# --------------------------------------------------------------------------

def world_bounds(objects):
    """(min, max) world-space corners of the objects' bounding boxes, or None."""
    lo = Vector((1e30, 1e30, 1e30))
    hi = Vector((-1e30, -1e30, -1e30))
    found = False
    for obj in objects:
        mw = obj.matrix_world
        for c in obj.bound_box:
            p = mw @ Vector(c)
            for i in range(3):
                lo[i] = min(lo[i], p[i])
                hi[i] = max(hi[i], p[i])
            found = True
    return (lo, hi) if found else None


def coverage(low_bounds, high_bounds):
    """Worst per-axis share of the low's bounding box that the highs' box covers (0..1).
    Flat axes (a plane's thickness) only need the high to reach that height."""
    (l0, l1), (h0, h1) = low_bounds, high_bounds
    diag = (l1 - l0).length or 1.0
    slack = diag * 0.02  # a high a hair smaller than the low still covers it
    worst = 1.0
    for i in range(3):
        ext = l1[i] - l0[i]
        if ext <= diag * 1e-3:
            mid = (l0[i] + l1[i]) * 0.5
            share = 1.0 if h0[i] - slack <= mid <= h1[i] + slack else 0.0
        else:
            share = max(0.0, min(l1[i], h1[i] + slack) - max(l0[i], h0[i] - slack)) / ext
        worst = min(worst, share)
    return worst


def _rot_scale(obj):
    _loc, rot, scale = obj.matrix_world.decompose()
    return rot, scale


# Overlapping UV faces by mesh content, from earlier checks. Counting takes about a second for
# a low with 25,000 faces. Seeing that the mesh is still the same takes a hundredth of that.
overlap_counts = {}


def _uv_content(me):
    """A fingerprint of all that the overlap count depends on: the active UV map, the faces and
    their materials. None when no UV map is active."""
    uv = me.uv_layers.active
    if uv is None:
        return None
    out = hashlib.blake2b(digest_size=16)
    for items, prop, size, kind in ((uv.uv, "vector", 2, np.float32),
                                    (me.vertices, "co", 3, np.float32),
                                    (me.loops, "vertex_index", 1, np.int32),
                                    (me.polygons, "loop_total", 1, np.int32),
                                    (me.polygons, "material_index", 1, np.int32)):
        values = np.empty(len(items) * size, kind)
        items.foreach_get(prop, values)
        out.update(values)
    return out.digest()


def _overlaps(low):
    """How many faces of a low have overlapping UVs."""
    # in Edit Mode the mesh data is older than what you see, so there it always counts
    content = None if low.mode == "EDIT" else _uv_content(low.data)
    if content in overlap_counts:
        return overlap_counts[content]
    bm, owned = scene_checks.read_bmesh(low)
    try:
        n = len(mesh_checks.uv_overlap(bm).get("faces", ()))
    finally:
        if owned:
            bm.free()
    if content is not None:
        overlap_counts[content] = n
    return n


def check_pair(pair):
    """Short problem strings for one pair (empty list = ready to bake)."""
    out = []
    for low in pair.lows:
        me = low.data
        if not me.uv_layers:
            out.append(f"{low.name}: no UV map")
        elif not low.get(STACKED_PROP):
            n = _overlaps(low)
            if n:
                out.append(f"{low.name}: {n} overlapping UV faces")
    lb = world_bounds(pair.lows)
    hb = world_bounds(pair.highs)
    if lb and hb:
        share = coverage(lb, hb)
        if share <= 0.0:
            out.append("High doesn't overlap the low (moved or exploded apart?)")
        elif share < 0.8:
            out.append(f"High only covers {round(share * 100)}% of the low")
    ref = pair.lows[0]
    r0, s0 = _rot_scale(ref)
    for obj in pair.lows[1:] + pair.highs:
        r, s = _rot_scale(obj)
        if r0.rotation_difference(r).angle > 1e-3 or (s - s0).length > 1e-3 * max(s0.length, 1e-6):
            out.append(f"{obj.name}: rotation/scale differs from {ref.name}")
    objs = pair.lows + pair.highs
    out += [f"{o.name}: left behind by Explode" for o in _not_moved_with(objs, objs)]
    return out


# --------------------------------------------------------------------------
# Explode / reset
# --------------------------------------------------------------------------

def _why_stays(obj, lost):
    """Why a new location wouldn't move obj, or why Reset couldn't bring it back from a saved
    file. '' when neither is the case."""
    if obj in lost:
        return turned_off.REASON
    if constrained(obj):
        return "has constraints"
    anim = obj.animation_data
    if anim is not None and (anim.action or anim.nla_tracks
                             or any(d.data_path == "location" for d in anim.drivers)):
        return "animated"
    if obj.override_library is not None:   # the file keeps its new location, not our marker
        return "library override"
    return FLAT if flat(obj.matrix_world) else ""


def _move_to(places):
    """Bring each object to a place in the world by changing its location, and nothing else.
    Parents go first, with a scene update after each level, so a child is placed against
    where its parent really ended up."""
    levels = {}
    for o, place in places.items():
        levels.setdefault(depth(o), []).append((o, place))
    for d in sorted(levels):
        for o, place in levels[d]:
            # undo what the parent (an object, bone, vertex or path) does to a location
            undo = o.matrix_basis.to_3x3() @ o.matrix_world.to_3x3().inverted_safe()
            o.location += undo @ (place - o.matrix_world.translation)
        turned_off.refresh(bpy.context)


def _follows(obj, moving):
    """True when one of obj's parents is in the moving set."""
    p = obj.parent
    while p is not None:
        if p in moving:
            return True
        p = p.parent
    return False


def _offset(obj):
    return Vector(obj.get(EXPLODE_PROP, (0.0, 0.0, 0.0)))


def _helpers(objs, shaped_by):
    """The objects that shape a pair from outside, like Boolean cutters and mirror objects, and
    the ones that shape those in turn."""
    out, todo = set(), list(objs)
    while todo:
        new = shaped_by[todo.pop()] - out - set(objs)
        out |= new
        todo += new
    return out


def _come_along(groups, lost, shaped_by):
    """A part keeps its shape only if its helpers move with it. That works for helpers that
    nothing else needs. Without a cutter that can't, the cut would be gone, so then the pair
    has to stay (mirror objects that all pairs share are common, and don't hold them).
    Returns ([the helpers that move with each group], {object that has to stay: why})."""
    paired = set().union(*groups)
    here = set(bpy.context.scene.objects)
    needed_by = dependents(shaped_by)
    along, held = [], {}
    for objs in groups:
        group = _helpers(objs, shaped_by).union(objs)

        def why_not(helper):
            others = needed_by[helper] - group
            if helper in paired:
                return "part of another pair"
            if others:
                return f"{min(o.name for o in others)} needs it too"
            if not cutters(helper) <= group:
                return "it has a cutter that stays"
            if helper not in here or helper.library is not None:
                return "linked, or not in this scene"
            return _why_stays(helper, lost)

        while stay := {h for h in group.difference(objs) if why_not(h)}:
            group -= stay
        for o in objs:
            for cutter in cutters(o) - group:
                held[o] = f"its cutter {cutter.name} can't move along: {why_not(cutter)}"
                if cutter in paired:
                    held.setdefault(cutter, f"cuts {o.name}")
        along.append(group.difference(objs))
    return along, held


def explode(pairs, axis="X", gap=None):
    """Line pairs up along an axis, each pair's box clear of the last, starting from the
    original layout. Only locations change, and every object remembers its old one for Reset.
    A pair with an object that can't be moved like that stays, and the rest line up beside it.
    Returns (number of pairs moved, {object that can't be moved: why})."""
    i = AXES[axis]
    mine = [o for p in pairs for o in p.lows + p.highs]
    shaped_by = shapers()
    reset_explode([*mine, *_helpers(mine, shaped_by)])
    lost = turned_off.refresh(bpy.context)  # fresh world matrices before reading them
    boxes = []
    for p in pairs:
        objs = p.lows + p.highs
        b = world_bounds(objs)
        if b:
            boxes.append((objs, b))
    paired = {o for objs, _b in boxes for o in objs}
    along, held = _come_along([objs for objs, _b in boxes], lost, shaped_by)
    held.update((o, why) for o in paired if (why := _why_stays(o, lost)))
    for o in list(held):
        p = o.parent
        while p is not None:
            if p in paired:
                held.setdefault(p, f"would take {o.name} along")
            p = p.parent
    go = [(objs, b, extra) for (objs, b), extra in zip(boxes, along)
          if held.keys().isdisjoint(objs)]
    if not go:
        return 0, held
    if gap is None or gap <= 0:
        gap = max((b1 - b0).length for _o, (b0, b1) in boxes) * 0.25
    ends = [b1[i] for objs, (_b0, b1) in boxes if not held.keys().isdisjoint(objs)]
    cursor = max(ends) + gap if ends else go[0][1][0][i]
    moved = 0
    places, offsets = {}, {}
    for objs, (b0, b1), extra in go:
        delta = Vector((0.0, 0.0, 0.0))
        delta[i] = cursor - b0[i]
        if abs(delta[i]) > 1e-9:
            for o in [*objs, *extra]:
                places[o] = o.matrix_world.translation + delta
                offsets[o] = delta
            moved += 1
        cursor += (b1[i] - b0[i]) + gap
    # objects that stay but hang under one that moves are held in place, with an offset of 0
    stay = paired | _helpers(paired - places.keys(), shaped_by)
    for o in [o for o in stay if o not in places and _follows(o, places)
              and not _why_stays(o, lost)]:
        places[o] = o.matrix_world.translation.copy()
        offsets[o] = Vector((0.0, 0.0, 0.0))
    before = {o: tuple(o.location) for o in places}
    _move_to(places)
    for o in places:
        o[EXPLODE_PROP] = tuple(offsets[o])
        o[PLACE_PROP] = before[o] + tuple(o.location)
        if o.parent is not None:
            o[PARENT_PROP] = o.parent
    return moved, held


def _not_moved_with(pair, objects):
    """The ones of these objects that Explode didn't move along with the objects of their pair."""
    at = max(map(_offset, pair), key=lambda offset: offset.length)
    return [o for o in objects if (_offset(o) - at).length > 1e-6 and not _follows(o, pair)]


def left_behind(objects, pairs, conv):
    """After explode(pairs): the objects that belong to one of these pairs by their name, but are
    out of scope, so they weren't in it and stayed where they were."""
    paired = {p.base: p.lows + p.highs for p in pairs}
    rest = find_pairs(set(objects).difference(*paired.values()), conv, check=False)
    return [o for p in rest.pairs + rest.lone_lows + rest.lone_highs if p.base in paired
            for o in _not_moved_with(paired[p.base], p.lows + p.highs)]


def reset_explode(objects):
    """Undo Explode on these objects. Returns how many moved back."""
    objects = [o for o in objects if EXPLODE_PROP in o]
    if not objects:
        return 0
    lost = turned_off.refresh(bpy.context)
    old, places = {}, {}
    for o in objects:
        saved = tuple(o.get(PLACE_PROP, ()))
        if saved[3:] == tuple(o.location) and o.get(PARENT_PROP) == o.parent:
            old[o] = saved[:3]
        elif o not in lost:
            # it was moved by hand, got another parent, or a fix changed its location, so take
            # the offset off again
            places[o] = o.matrix_world.translation - _offset(o)
    for o, location in old.items():
        o.location = location
    turned_off.refresh(bpy.context)
    _move_to(places)
    moved = 0
    for o in [*old, *places]:
        moved += _offset(o).length > 1e-9
        del o[EXPLODE_PROP]
        for prop in (PLACE_PROP, PARENT_PROP):
            if prop in o:
                del o[prop]
    return moved


def exploded(objects):
    return any(EXPLODE_PROP in o for o in objects)


# --------------------------------------------------------------------------
# Bake group collections
# --------------------------------------------------------------------------

ROOT_NAME = "Bake Groups"


def own_collections(scene):
    """{object: its collections in this scene, by name}. Leaves out the bake groups, which are
    named after a pair and not after an asset, and the ones Blender makes for physics."""
    out = {}
    for col in sorted(set(scene.collection.children_recursive), key=lambda c: c.name.lower()):
        if not col.get(GROUP_PROP):
            for obj in col.objects:
                out.setdefault(obj, []).append(col)
    return out


def _from_library(col):
    """Linked from another .blend or a library override: what is in it can't be changed."""
    return col.library is not None or col.override_library is not None


def _shown_elsewhere(scene):
    """The collections that another scene or a collection instance shows. An object that is
    taken out of one of these would disappear there."""
    tops = [s.collection for s in bpy.data.scenes if s != scene]
    tops += [o.instance_collection for o in bpy.data.objects if o.instance_collection]
    return set(tops).union(*(c.children_recursive for c in tops))


def write_bake_groups(scene, pairs, move=False):
    """One collection per pair (named for the Marmoset bake group) under this scene's
    'Bake Groups' collection. Objects are linked in, so your own collections stay as they are
    (move=True moves them instead). Rebuilds the collections it made last time.
    Returns (the 'Bake Groups' collection, how many groups are in it, names of the collections
    that objects could not be moved out of)."""
    root = next((c for c in scene.collection.children_recursive
                 if naming.strip_dup_suffix(c.name) == ROOT_NAME and not _from_library(c)), None)
    if root is None:
        root = bpy.data.collections.new(ROOT_NAME)   # a second scene gets Bake Groups.001
        root[GROUP_PROP] = True
        scene.collection.children.link(root)
    own = own_collections(scene)
    loose = set(scene.collection.objects)
    for group in [c for c in set(root.children_recursive)
                  if c.get(GROUP_PROP) and not _from_library(c)]:
        for o in group.objects:
            if o not in own and o not in loose:   # it was moved here: keep it in the scene
                scene.collection.objects.link(o)
                loose.add(o)
        for c in group.children:   # so are collections the artist put in it
            if c not in list(root.children):
                root.children.link(c)
        bpy.data.collections.remove(group)
    elsewhere = _shown_elsewhere(scene)
    stayed = set()
    made = 0
    for p in pairs:
        col = bpy.data.collections.new(p.base)
        col[GROUP_PROP] = True
        root.children.link(col)
        for o in p.lows + p.highs:
            col.objects.link(o)
            if move:
                for c in own.get(o, ()):
                    if c in elsewhere or _from_library(c):
                        stayed.add(c.name)
                    else:
                        c.objects.unlink(o)
                if o in loose:
                    scene.collection.objects.unlink(o)
        made += 1
    return root, made, sorted(stayed)


# --------------------------------------------------------------------------
# Name Pairs: match highs to lows by position, then name both to the convention
# --------------------------------------------------------------------------

SAMPLES = 256


def _eval_mesh_points(obj, depsgraph):
    """World-space verts and polygons of the evaluated mesh (modifiers applied)."""
    ev = obj.evaluated_get(depsgraph)
    me = ev.to_mesh()
    try:
        mw = obj.matrix_world
        verts = [mw @ v.co for v in me.vertices]
        polys = [tuple(p.vertices) for p in me.polygons]
    finally:
        ev.to_mesh_clear()
    return verts, polys


def _world_bvh(obj, depsgraph):
    from mathutils.bvhtree import BVHTree
    verts, polys = _eval_mesh_points(obj, depsgraph)
    if not polys:
        return None
    return BVHTree.FromPolygons(verts, polys)


def _samples(obj, depsgraph):
    """About SAMPLES world-space points spread over the evaluated mesh's verts. Reads the
    coordinates in one call and converts only the ones it keeps, so a million-vert high
    costs about the same as a small one."""
    ev = obj.evaluated_get(depsgraph)
    me = ev.to_mesh()
    try:
        n = len(me.vertices)
        co = np.empty(n * 3, np.float32)
        me.vertices.foreach_get("co", co)
    finally:
        ev.to_mesh_clear()
    step = max(1, n // SAMPLES)
    mw = obj.matrix_world
    return [mw @ Vector(c) for c in co.reshape(-1, 3)[::step].tolist()]


@dataclass(eq=False)
class Match:
    high: object
    low: object = None
    dist: float = 0.0
    runner_up: object = None
    close_call: bool = False
    reason: str = ""
    scores: dict = field(default_factory=dict)  # low -> median distance, for the best and what comes near it


NEAR = 3.0   # a low this many times as far away as the best one can still be of interest


def _scores(pts, info, boxes, diags, reach):
    """[(median distance from the points to its surface, diagonal, low)], the nearest low first.
    Leaves out lows that are further away than reach, or more than NEAR times as far as the nearest."""
    p, middle = np.array(pts), len(pts) // 2
    gap = np.maximum(np.maximum(boxes[:, 0] - p.max(axis=0), p.min(axis=0) - boxes[:, 1]), 0.0)
    near = np.flatnonzero(np.linalg.norm(gap, axis=1) <= np.maximum(reach, diags * 0.2))
    if not len(near):
        return []
    info, boxes, diags = [info[i] for i in near], boxes[near], diags[near]
    outside = np.maximum(np.maximum(boxes[:, :1] - p, p - boxes[:, 1:]), 0.0)     # low x point x axis
    least = np.partition(np.linalg.norm(outside, axis=2), middle, axis=1)[:, middle]    # no surface is nearer than its box
    holds = (outside.max(axis=2) <= diags[:, None] * 0.1).sum(axis=1) >= len(pts) * 0.5
    if holds.any():
        least[~holds] = np.inf
    scored = []
    for i in np.lexsort((diags, least)):
        if least[i] > reach:
            break
        lo, diag, tree = info[i]
        hits = [tree.find_nearest(q, reach) for q in pts]
        dist = sorted(math.inf if hit[0] is None else hit[3] for hit in hits)[middle]
        if dist < math.inf:
            scored.append((dist, diag, lo))
            best = min(scored, key=lambda s: s[:2])
            reach = min(reach, max(best[0] * NEAR, best[1] * 1e-4 + best[0] * 1.25, 1e-8))
    return sorted(scored, key=lambda s: s[:2])


def match_highs(lows, highs):
    """For each high, the low whose surface its verts sit closest to.
    Candidates are lows whose (padded) box holds at least half the high's sample verts;
    the score is the median distance from those verts to the low's surface."""
    dg = bpy.context.evaluated_depsgraph_get()
    info, boxes = [], []
    for lo in lows:
        b = world_bounds([lo])
        tree = _world_bvh(lo, dg) if b is not None else None
        if tree is None:
            continue
        info.append((lo, (b[1] - b[0]).length, tree))
        boxes.append((b[0][:], b[1][:]))
    boxes, diags = np.array(boxes), np.array([diag for _lo, diag, _tree in info])
    out = []
    for h in highs:
        m = Match(h)
        pts = _samples(h, dg)
        hb = world_bounds([h])
        if not pts or hb is None:
            m.reason = "no geometry"
            out.append(m)
            continue
        if not info:
            m.reason = "no lows to match"
            out.append(m)
            continue
        hdiag = (hb[1] - hb[0]).length
        scored = _scores(pts, info, boxes, diags, reach=max(hdiag, diags.max() * 0.05) * 0.5 * NEAR)
        m.scores = {lo: d for d, _ld, lo in scored}
        best = scored[0] if scored else None
        if best is None or best[0] > max(hdiag, best[1] * 0.05) * 0.5:
            m.reason = "no low close enough"
            out.append(m)
            continue
        m.low, m.dist = best[2], best[0]
        if len(scored) > 1:
            m.runner_up = scored[1][2]
            m.close_call = scored[1][0] <= best[0] * 1.25 + best[1] * 1e-4
        out.append(m)
    return out


@dataclass
class NameEntry:
    low: object
    new_low: str
    highs: list = field(default_factory=list)   # [(Match, new name)]


@dataclass
class NamePlan:
    entries: list = field(default_factory=list)
    unmatched: list = field(default_factory=list)  # Match with no low
    kept: list = field(default_factory=list)       # (object that keeps its name, why)
    asset: str = ""


def _why_kept(name):
    """Why Name Pairs leaves an object alone, or ''. LOD0 is the low itself."""
    lod = naming.split_lod(naming.strip_dup_suffix(name))[1]
    return "collision mesh" if naming.is_collision_name(name) else f"LOD{lod}" if lod else ""


def plan_names(lows, highs, conv, asset, keep_names=True):
    """Work out the new names. Nothing changes until apply_names(). Objects linked from
    another .blend can't be renamed: they are matched, and planned with the name they have.
    Collision meshes and LODs are not part of a bake, so they are left out."""
    plan = NamePlan(asset=asset)

    def to_name(objs):
        out = []
        for o in sorted([o for o in objs if o.type == "MESH"], key=lambda o: o.name):
            why = _why_kept(o.name)
            if why:
                plan.kept.append((o, why))
            else:
                out.append(o)
        return out

    lows, highs = to_name(lows), to_name(highs)
    matches = match_highs(lows, highs)
    by_low = {lo: [] for lo in lows}
    for m in matches:
        if m.low is None:
            plan.unmatched.append(m)
        else:
            by_low[m.low].append(m)
    _fill_empty_lows(lows, by_low, conv)
    moving = {o for o in lows + [m.high for m in matches if m.low is not None] if not o.library}
    taken = {o.name for o in bpy.data.objects if o not in moving}
    used = set()
    counter = [0]

    def free(name):
        return name not in taken and name not in used

    def free_pair(part):
        return free(conv.make(asset, part, "low")) and free(conv.make(asset, part, "high"))

    for lo in lows:
        part = ""
        name = naming.split_lod(naming.strip_dup_suffix(lo.name))[0]   # without _LOD0
        info = conv.parse(name)
        if lo.library and info and info["role"] == "low":   # name its highs so they pair with it
            entry = NameEntry(lo, lo.name)
            _name_highs(entry, by_low[lo], conv, info["asset"], info["part"], free, used)
            plan.entries.append(entry)
            continue
        if keep_names:
            part = ((info["part"] or info["asset"]) if info
                    else naming.part_from_name(conv.plain_words(name), conv.prefix or "", asset))
        if info and not info["part"] and part.lower() == asset.lower() and free_pair(None):
            part = None   # a one-piece prop that already fits the convention
        else:
            if not part:
                counter[0] += 1
                part = f"Part{counter[0]:02d}"
            part = naming.numbered(part, free_pair)
        entry = NameEntry(lo, lo.name if lo.library else conv.make(asset, part, "low"))
        used.add(entry.new_low)
        _name_highs(entry, by_low[lo], conv, asset, part, free, used)
        plan.entries.append(entry)
    return plan


def _tag(m, low, conv):
    """The words in the name of a high that its low doesn't have."""
    return naming.tag_from_name(conv.plain_words(m.high.name), conv.plain_words(low.name))


def _name_highs(entry, matches, conv, asset, part, free, used):
    """Give each high matched to this low its name. The main high is the untagged one with
    the biggest box; the rest get a tag."""
    def vol(m):
        b = world_bounds([m.high])
        d = b[1] - b[0]
        return d.x * d.y * d.z + d.length * 1e-6
    tags = {m: _tag(m, entry.low, conv) for m in matches}
    untagged = sorted([m for m in matches if not tags[m]], key=vol, reverse=True)
    tagged = sorted([m for m in matches if tags[m]], key=lambda m: m.high.name)
    extra = 1
    for i, m in enumerate(untagged + tagged):
        if m.high.library:
            entry.highs.append((m, m.high.name))
            continue
        if i == 0 and m in untagged:
            tag = None
        else:
            tag = tags[m]
            if not tag:
                extra += 1
                tag = f"{extra:02d}"
        name = conv.make(asset, part, "high", naming.numbered(
            tag or "", lambda t: free(conv.make(asset, part, "high", t))))
        used.add(name)
        entry.highs.append((m, name))


def _fill_empty_lows(lows, by_low, conv, ratio=NEAR):
    """A low left with no high takes an extra (untagged) high from a low that has two or
    more, when that high sits nearly as close to it. Marked as a close call to review."""
    for lo in lows:
        if by_low[lo]:
            continue
        best = None
        for other, ms in by_low.items():
            untagged = [m for m in ms if not _tag(m, other, conv)]
            if len(untagged) < 2:
                continue
            for m in untagged:
                d = m.scores.get(lo)
                if d is None or d > max(m.dist, 1e-9) * ratio:
                    continue
                r = d / max(m.dist, 1e-9)
                if best is None or r < best[0]:
                    best = (r, m, other)
        if best:
            _r, m, other = best
            by_low[other].remove(m)
            by_low[lo].append(m)
            m.runner_up, m.low, m.dist = other, lo, m.scores[lo]
            m.close_call = True


def apply_names(plan, data_names=True):
    """Rename in two passes so names inside the set can swap without clashing."""
    pairs = [(e.low, e.new_low) for e in plan.entries]
    pairs += [(m.high, n) for e in plan.entries for m, n in e.highs]
    pairs = [(o, n) for o, n in pairs if o.name != n and not o.library]
    for i, (o, _n) in enumerate(pairs):
        o.name = f"__om3d_rename_{i}"
    done = 0
    for o, n in pairs:
        o.name = n
        done += 1
        me = o.data
        if data_names and me is not None and not me.library and me.users == 1 and me.name != n:
            if bpy.data.meshes.get(n) in (None, me):
                me.name = n
    return done
