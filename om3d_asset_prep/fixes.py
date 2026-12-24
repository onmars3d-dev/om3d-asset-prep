# SPDX-License-Identifier: GPL-3.0-or-later
"""Scene Prep fixes.

run_fixes(objects, opt, dry_run) applies the chosen fixes in a safe order and
returns a report of what changed (or, with dry_run, what would change). No UI
code here. The operator wraps it in one undo step.

Order: hierarchy, mesh cleanup, transforms, origins, materials, names.
World positions never move: every parent change restores its children's
world matrices, and origin changes move the mesh the opposite way.
Linked (library) data, library overrides and meshes shared by several objects
are skipped and listed, so nothing outside the chosen objects changes.
"""
from dataclasses import dataclass, fields

import bmesh
import bpy
from mathutils import Matrix, Vector

from . import bake
from . import custom_normals
from . import mesh_checks
from . import naming
from . import turned_off

STEPS = (
    ("hierarchy", "Hierarchy"),
    ("mesh", "Mesh cleanup"),
    ("transforms", "Transforms"),
    ("origins", "Origins"),
    ("materials", "Materials"),
    ("names", "Names"),
)


# Why an object was skipped, as the fix log words it
FLAT = "scale is 0 on one axis, here or on a parent"

# Modifiers that give the same result in the world whatever the object's own axes, origin
# and scale are. Add one only together with a case in tests/blender/test_fix_shape.py.
SAFE_MODIFIERS = {"SUBSURF", "TRIANGULATE", "WEIGHTED_NORMAL", "EDGE_SPLIT", "ARMATURE"}
# These have a size in the object's own units, so they are safe while the scale stays.
SAFE_UNLESS_SCALED = {"BEVEL", "SOLIDIFY", "WELD", "MULTIRES"}
SMOOTH_BY_ANGLE = "Smooth by Angle"   # the node group of Shade Auto Smooth


@dataclass
class FixOptions:
    remove_empty_parents: bool = False
    flatten: bool = False
    merge_by_distance: bool = False
    delete_loose: bool = False
    recalc_normals: bool = False
    transforms: bool = True
    negative_scale: bool = False
    apply_location: bool = False
    origin: str = "KEEP"          # KEEP, BOUNDS, BOTTOM, WORLD
    remove_empty_slots: bool = True
    purge_materials: bool = True
    rename: bool = False
    asset_name: str = ""
    strip_duplicates: bool = True
    match_data_names: bool = True
    tolerance: float = 1e-4
    zero_area: float = 1e-10      # same threshold the Collapsed faces check uses
    convention: naming.Convention = None
    dissolve_degenerate: bool = False
    triangulate_ngons: bool = False


def only(**kw):
    """FixOptions with every fix off except the ones passed in."""
    base = {f.name: False for f in fields(FixOptions) if f.type is bool}
    base.update(kw)
    return FixOptions(**base)


class Report:
    def __init__(self, dry_run):
        self.dry_run = dry_run
        self.changes = {k: [] for k, _ in STEPS}
        self.skipped = {k: [] for k, _ in STEPS}

    def change(self, step, text):
        self.changes[step].append(text)

    def skip(self, step, text):
        self.skipped[step].append(text)

    def count(self):
        return sum(len(v) for v in self.changes.values())

    def as_dict(self):
        return {"dry_run": self.dry_run, "changes": self.changes, "skipped": self.skipped}

    def lines(self):
        out = []
        for key, label in STEPS:
            for t in self.changes[key]:
                out.append(f"{label}: {t}")
        for key, label in STEPS:
            for t in self.skipped[key]:
                out.append(f"Skipped, {label.lower()}: {t}")
        return out

    def summary(self):
        n = self.count()
        skipped = sum(len(v) for v in self.skipped.values())
        if n:
            verb = "Would change" if self.dry_run else "Changed"
            text = f"{verb} {n} item{'s' if n != 1 else ''}"
        else:
            text = "Nothing to change" if self.dry_run else "Nothing changed"
        if skipped:
            text += f", {skipped} skipped"
        return text


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------

def _linked(obj):
    """Linked from a library, or a library override (edits to those don't survive a reload)."""
    data = obj.data
    return bool(obj.library is not None or obj.override_library is not None
                or (data is not None and (getattr(data, "library", None) is not None
                                          or getattr(data, "override_library", None) is not None)))


def _other_users(me):
    """How many other objects share this mesh (a fake user doesn't count)."""
    return me.users - (1 if me.use_fake_user else 0) - 1


def _node_inputs(modifier):
    """The values set on a Geometry Nodes modifier's own inputs."""
    if modifier.type != "NODES" or modifier.node_group is None:
        return []
    ids = [i.identifier for i in modifier.node_group.interface.items_tree
           if i.item_type == "SOCKET" and i.in_out == "INPUT"]
    if hasattr(modifier, "properties"):   # as in Blender 5.2; 4.5 has custom properties instead
        inputs = modifier.properties.inputs
        return [getattr(getattr(inputs, i, None), "value", None) for i in ids]
    return [modifier.get(i) for i in ids]


def _referenced_objects():
    """Objects some modifier or constraint points at (mirror objects, array offsets,
    constraint targets...). Removing one of those would change other objects."""
    out = set()
    for o in bpy.data.objects:
        for owner in list(o.modifiers) + list(o.constraints):
            for p in owner.bl_rna.properties:
                if p.type == "POINTER" and p.identifier != "rna_type":
                    v = getattr(owner, p.identifier, None)
                    if isinstance(v, bpy.types.Object):
                        out.add(v)
            if isinstance(owner, bpy.types.Modifier):
                out |= {v for v in _node_inputs(owner) if isinstance(v, bpy.types.Object)}
            for t in getattr(owner, "targets", ()):  # Armature constraint and friends
                v = getattr(t, "target", None)
                if isinstance(v, bpy.types.Object):
                    out.add(v)
    return out


def _alive(obj):
    """False once the object has been deleted (its Python handle goes stale)."""
    try:
        return bpy.data.objects.get(obj.name) == obj
    except ReferenceError:
        return False


def _animated(obj):
    """Keyframes, NLA strips or drivers on the object. They write its values back, so a
    transform that was applied or moved to a child would count twice."""
    ad = obj.animation_data
    return ad is not None and bool(ad.action or ad.nla_tracks or ad.drivers)


def _why_animated(obj):
    """Why obj's transform must stay as it is, or '' when nothing on it or right under it
    is animated."""
    if _animated(obj):
        return "animated"
    child = next((c for c in obj.children if _animated(c)), None)
    return f"its child {child.name} is animated" if child is not None else ""


def _constrained(obj):
    return any(not c.mute and c.influence > 0 for c in obj.constraints)


def _why_held(obj, lost):
    """Why something else than obj's own values and its parent's transform decides where obj
    or a child is, or ''. New values would then move it."""
    if obj in lost:
        return turned_off.REASON
    if _constrained(obj):
        return "has constraints"
    if obj.parent is not None and obj.parent_type.startswith("VERTEX"):
        return "parented to a vertex"
    child = next((c for c in obj.children if c.parent_type.startswith("VERTEX")), None)
    return f"its child {child.name} is parented to a vertex" if child is not None else ""


def _follows_animation(obj):
    p = obj.parent
    while p is not None:
        if _animated(p):
            return True
        p = p.parent
    return False


def _why_shape_changes(obj, scaled, referenced):
    """Why a new transform or origin would change the shape of this object or another one,
    or '' when it wouldn't. scaled: the object's scale is about to be applied."""
    for m in obj.modifiers:
        if not (m.show_viewport or m.show_render) or m.type in SAFE_MODIFIERS:
            continue
        if m.type in SAFE_UNLESS_SCALED and not scaled:
            continue
        if m.type == "NODES" and (m.node_group is None
                                  or m.node_group.name.startswith(SMOOTH_BY_ANGLE)):
            continue
        return f"its {m.name} modifier would change the shape; apply the modifier first"
    return "used by a modifier or constraint" if obj in referenced else ""


def _depth(obj):
    d, p = 0, obj.parent
    while p is not None:
        d += 1
        p = p.parent
    return d


def _flat(matrix):
    """True when a matrix squashes everything onto a plane, line or point (a scale of 0),
    so it can't be undone or applied without destroying the mesh."""
    m = matrix.to_3x3()
    x, y, z = (c.length for c in m.col)
    return min(x, y, z) < 1e-8 or abs(m.determinant()) < x * y * z * 1e-6


def _skewed(matrix):
    """True when location, rotation and scale can't express this matrix. That happens to a
    rotated object under a parent with uneven scale."""
    back = Matrix.LocRotScale(*matrix.decompose()).to_3x3()
    m = matrix.to_3x3()
    size = max(c.length for c in m.col)
    return any(abs(back[i][j] - m[i][j]) > size * 1e-4 for i in range(3) for j in range(3))


def _set_world_keep_children(obj, new_world):
    """Give obj a new world matrix without moving any of its children."""
    old_world = obj.matrix_world.copy()
    kids = [(c, c.matrix_world.copy()) for c in obj.children]
    obj.matrix_world = new_world
    undo = new_world.inverted_safe()
    for c, mw in kids:
        inverse = c.matrix_parent_inverse.copy()
        if (c.parent_type in {"OBJECT", "ARMATURE"}
                and (c.constraints or _skewed((new_world @ inverse).inverted_safe() @ mw))):
            # setting matrix_world would straighten a skewed child, and count a constraint
            # twice; the parent inverse leaves the child's own values alone
            c.matrix_parent_inverse = undo @ old_world @ inverse
        else:
            c.matrix_world = mw


def _reparent_keep_world(obj, new_parent):
    mw = obj.matrix_world.copy()
    obj.parent = new_parent
    obj.matrix_parent_inverse = new_parent.matrix_world.inverted_safe() if new_parent else Matrix()
    obj.matrix_world = mw


def _single_user_mesh(obj, rep, step):
    if obj.type != "MESH":
        return False
    if _linked(obj):
        rep.skip(step, f"{obj.name} (linked from a library)")
        return False
    others = _other_users(obj.data)
    if others > 0:
        rep.skip(step, f"{obj.name} (mesh shared with {others} other object(s))")
        return False
    return True


def _edit_bmesh(me, fn):
    """Run fn(bm) on a copy of the mesh; write back only if fn returns True."""
    bm = bmesh.new()
    try:
        bm.from_mesh(me)
        if fn(bm):
            bm.to_mesh(me)
            me.update()
    finally:
        bm.free()


# --------------------------------------------------------------------------
# steps
# --------------------------------------------------------------------------

def _fix_hierarchy(objects, opt, rep, lost):
    if opt.remove_empty_parents:
        empties = {o for o in objects if o.type == "EMPTY" and o.children}
        empties |= {o.parent for o in objects if o.parent is not None and o.parent.type == "EMPTY"}
        scope = set(objects)
        referenced = _referenced_objects() if empties else set()
        for e in sorted(empties, key=_depth, reverse=True):
            if _linked(e):
                rep.skip("hierarchy", f"{e.name} (linked from a library)")
                continue
            if e not in scope and any(c not in scope for c in e.children):
                rep.skip("hierarchy", f"{e.name} (has children outside the scope)")
                continue
            if e in referenced:
                rep.skip("hierarchy", f"{e.name} (used by a modifier or constraint)")
                continue
            if e.animation_data and e.animation_data.drivers:
                rep.skip("hierarchy", f"{e.name} (has drivers)")
                continue
            if e.instance_type == "COLLECTION":
                rep.skip("hierarchy", f"{e.name} (collection instance)")
                continue
            why = _why_animated(e)
            if why:
                rep.skip("hierarchy", f"{e.name} ({why})")
                continue
            if e.constraints:
                rep.skip("hierarchy", f"{e.name} (has constraints)")
                continue
            if e in lost:
                rep.skip("hierarchy", f"{e.name} ({turned_off.REASON})")
                continue
            held = next((c for c in e.children if _constrained(c)), None)
            if held is not None:
                rep.skip("hierarchy", f"{e.name} (its child {held.name} has constraints)")
                continue
            skewed = next((c for c in e.children if _skewed(c.matrix_world)), None)
            if skewed is not None:
                rep.skip("hierarchy", f"{e.name} (its uneven scale skews {skewed.name})")
                continue
            n = len(e.children)
            rep.change("hierarchy", f"removed empty {e.name}, kept its {n} child(ren) in place")
            if not rep.dry_run:
                for c in list(e.children):
                    _reparent_keep_world(c, e.parent)
                bpy.data.objects.remove(e, do_unlink=True)
    if opt.flatten:
        for o in sorted([o for o in objects if _alive(o)], key=_depth, reverse=True):
            if o.parent is not None and not _linked(o):
                if _animated(o):
                    rep.skip("hierarchy", f"{o.name} (animated)")
                    continue
                if _follows_animation(o):
                    rep.skip("hierarchy", f"{o.name} (follows an animated parent)")
                    continue
                if o in lost or _constrained(o):
                    why = turned_off.REASON if o in lost else "has constraints"
                    rep.skip("hierarchy", f"{o.name} ({why})")
                    continue
                if _skewed(o.matrix_world):
                    rep.skip("hierarchy", f"{o.name} (skewed by the uneven scale of a parent)")
                    continue
                rep.change("hierarchy", f"unparented {o.name} from {o.parent.name}")
                if not rep.dry_run:
                    _reparent_keep_world(o, None)


def _fix_mesh(meshes, opt, rep):
    if not (opt.merge_by_distance or opt.delete_loose or opt.recalc_normals
            or opt.dissolve_degenerate or opt.triangulate_ngons):
        return
    done = set()  # mesh datablocks already handled (instances share one)
    for obj in meshes:
        me = obj.data
        if me in done:
            continue
        done.add(me)
        # Shared and linked meshes are only inspected: the work runs on a copy and is
        # thrown away, so they are listed as skipped only when there was something to fix.
        linked = _linked(obj)
        others = _other_users(me)
        notes = []

        def work(bm):
            changed = False
            tol = mesh_checks.scaled_tolerance(bm, opt.tolerance)
            if opt.dissolve_degenerate:
                bad = [f for f in bm.faces if f.calc_area() <= opt.zero_area]
                if bad:
                    edges = list({e for f in bad for e in f.edges})
                    bmesh.ops.dissolve_degenerate(bm, dist=tol, edges=edges)
                    left = [f for f in bm.faces if f.calc_area() <= opt.zero_area]
                    if left:
                        bmesh.ops.delete(bm, geom=left, context="FACES_ONLY")
                    notes.append(f"removed {len(bad)} collapsed faces")
                    changed = True
            if opt.delete_loose:
                lv = [v for v in bm.verts if not v.link_faces and not v.link_edges]
                le = [e for e in bm.edges if not e.link_faces]
                if lv or le:
                    notes.append(f"deleted {len(lv) + len(le)} loose verts/edges")
                    bmesh.ops.delete(bm, geom=le, context="EDGES")
                    lv = [v for v in bm.verts if not v.link_faces and not v.link_edges]
                    bmesh.ops.delete(bm, geom=lv, context="VERTS")
                    changed = True
            if opt.merge_by_distance:
                before = len(bm.verts)
                bmesh.ops.remove_doubles(bm, verts=list(bm.verts), dist=tol)
                merged = before - len(bm.verts)
                if merged:
                    notes.append(f"merged {merged} overlapping verts")
                    changed = True
            if opt.triangulate_ngons:
                ngons = [f for f in bm.faces if len(f.verts) > 4]
                if ngons:
                    bmesh.ops.triangulate(bm, faces=ngons, quad_method="BEAUTY", ngon_method="BEAUTY")
                    notes.append(f"triangulated {len(ngons)} n-gons")
                    changed = True
            if opt.recalc_normals:
                bad = mesh_checks.flipped_normals(bm)
                seeds = set(bad["faces"])
                for e in bad["edges"]:
                    seeds.update(e.link_faces)
                if seeds:
                    island_faces = set()
                    for island in mesh_checks._islands(bm):
                        if any(f in seeds for f in island):
                            island_faces.update(island)
                    before = {f: f.normal.copy() for f in island_faces}
                    bmesh.ops.recalc_face_normals(bm, faces=list(island_faces))
                    flipped = sum(1 for f, n in before.items() if f.normal.dot(n) < 0)
                    if flipped:
                        notes.append(f"flipped {flipped} faces to face outward")
                        changed = True
            return changed and not rep.dry_run

        if linked or others > 0:
            _edit_bmesh(me, lambda bm: work(bm) and False)
            if notes and linked:
                rep.skip("mesh", f"{obj.name} (linked from a library)")
            elif notes:
                rep.skip("mesh", f"{obj.name} (mesh shared with {others} other object(s))")
            continue
        _edit_bmesh(me, work)
        if notes:
            rep.change("mesh", f"{obj.name}: " + ", ".join(notes))


def _fix_transforms(meshes, opt, rep, lost):
    if not opt.transforms:
        return
    eps = 1e-6
    referenced = _referenced_objects()
    for obj in sorted(meshes, key=_depth):
        basis = obj.matrix_basis.copy()
        loc, rot, scale = basis.decompose()
        has_rot = rot.angle > eps
        has_scale = any(abs(s - 1.0) > eps for s in scale)
        has_loc = opt.apply_location and loc.length > eps
        if not (has_rot or has_scale or has_loc):
            continue
        if not _single_user_mesh(obj, rep, "transforms"):
            continue
        why = _why_animated(obj) or _why_held(obj, lost)
        if why:
            rep.skip("transforms", f"{obj.name} ({why})")
            continue
        if (has_scale or has_rot) and any(m.type == "MULTIRES" for m in obj.modifiers):
            # Mesh.transform doesn't rescale Multires displacement; Blender's own Apply does
            rep.skip("transforms", f"{obj.name} (has a Multires modifier; use Object > Apply instead)")
            continue
        why = _why_shape_changes(obj, has_scale, referenced)
        if why:
            rep.skip("transforms", f"{obj.name} ({why})")
            continue
        if _flat(basis) or _flat(obj.matrix_world):
            rep.skip("transforms", f"{obj.name} ({FLAT})")
            continue
        negative = basis.to_3x3().determinant() < 0
        if negative and not opt.negative_scale:
            rep.skip("transforms", f"{obj.name} (negative scale; tick Include Negative Scale)")
            continue
        applied = basis.copy() if opt.apply_location else Matrix.Translation(-loc) @ basis
        if negative:
            has_rot, has_scale = False, True  # decompose() is unreliable on mirrored matrices
        what = [w for w, on in (("rotation", has_rot), ("scale", has_scale), ("location", has_loc)) if on]
        note = f"{obj.name}: applied {' and '.join(what)}"
        if negative:
            note += ", flipped normals back (was mirrored)"
        rep.change("transforms", note)
        if rep.dry_run:
            continue
        new_world = obj.matrix_world @ applied.inverted()
        custom_normals.hold(obj.data, applied)
        obj.data.transform(applied, shape_keys=True)
        if negative:
            obj.data.flip_normals()
        custom_normals.put_back(obj.data)
        _set_world_keep_children(obj, new_world)


def _fix_origins(meshes, opt, rep, lost):
    if opt.origin == "KEEP":
        return
    import numpy as np
    referenced = _referenced_objects()
    for obj in meshes:
        if not _single_user_mesh(obj, rep, "origins"):
            continue
        me = obj.data
        n = len(me.vertices)
        if n == 0:
            continue
        co = np.empty(n * 3, dtype=np.float64)
        me.vertices.foreach_get("co", co)
        co = co.reshape(n, 3)
        mw = obj.matrix_world.copy()
        if _flat(mw):
            rep.skip("origins", f"{obj.name} ({FLAT})")
            continue
        m = np.array(mw)
        world = co @ m[:3, :3].T + m[:3, 3]
        lo, hi = world.min(axis=0), world.max(axis=0)
        if opt.origin == "WORLD":
            target = Vector((0.0, 0.0, 0.0))
        else:
            c = (lo + hi) / 2.0
            target = Vector((c[0], c[1], lo[2] if opt.origin == "BOTTOM" else c[2]))
        local = mw.inverted() @ target
        if local.length < 1e-6:
            continue
        why = _why_animated(obj) or _why_held(obj, lost)
        if why:
            rep.skip("origins", f"{obj.name} ({why})")
            continue
        why = _why_shape_changes(obj, False, referenced)
        if why:
            rep.skip("origins", f"{obj.name} ({why})")
            continue
        label = {"BOUNDS": "bounds center", "BOTTOM": "bottom center", "WORLD": "world origin"}[opt.origin]
        rep.change("origins", f"{obj.name}: origin to {label}")
        if rep.dry_run:
            continue
        me.transform(Matrix.Translation(-local), shape_keys=True)
        _set_world_keep_children(obj, mw @ Matrix.Translation(local))


def _fix_materials(meshes, opt, rep):
    if opt.remove_empty_slots:
        done = set()
        for obj in meshes:
            me = obj.data
            if me in done or _linked(obj):
                continue
            done.add(me)
            empty = [i for i, s in enumerate(obj.material_slots) if s.material is None]
            if not empty:
                continue
            if _other_users(me) > 0:
                rep.skip("materials", f"{obj.name} (mesh shared with {_other_users(me)} other object(s))")
                continue
            used = {p.material_index for p in me.polygons}
            removed = 0
            for i in reversed(empty):
                slot = obj.material_slots[i]
                if slot.link != "DATA":
                    rep.skip("materials", f"{obj.name} slot {i + 1} (linked to the object, not the mesh)")
                    continue
                if i in used:
                    rep.skip("materials", f"{obj.name} slot {i + 1} (faces still assigned to it)")
                    continue
                removed += 1
                if not rep.dry_run:
                    me.materials.pop(index=i)
            if removed:
                rep.change("materials", f"{obj.name}: removed {removed} empty slot(s)")
    if opt.purge_materials:
        for m in [m for m in bpy.data.materials if m.users == 0 and not m.use_fake_user]:
            if m.library:
                continue
            rep.change("materials", f"deleted unused material {m.name}")
            if not rep.dry_run:
                bpy.data.materials.remove(m)


def _asset_for(obj, opt, conv, own):
    if opt.asset_name:
        return naming.token(opt.asset_name) or "Asset"
    for col in own.get(obj, ()):
        if col.name not in ("Collection", "Scene Collection"):
            t = naming.token(col.name)
            if t:
                return t
    for col in obj.users_collection:   # only in a bake group: SM_Gun_Grip is asset Gun
        if col.get(bake.GROUP_PROP):
            base = naming.strip_dup_suffix(col.name)
            info = conv.parse(f"{base}{conv.sep or '_'}{conv.low or 'low'}")
            if info:
                return info["asset"]
    return "Asset"


def _part(conv, name, asset):
    """(<Part> for an old name, whole). whole is True when the object is named just like
    its asset, so it needs no part: 'Crate_low' in Crate -> SM_Crate_low."""
    part = naming.part_from_name(name, conv.prefix or "", asset, keep_numbers=True,
                                 repeat_asset=False)
    whole = not part and bool(naming.part_from_name(name, conv.prefix or "", asset,
                                                    keep_numbers=True))
    return part, whole


def _fix_names(objects, opt, rep):
    conv = opt.convention or naming.Convention()
    taken = set(bpy.data.objects.keys())
    planned = {}

    def free(name, current):
        return name == current or (name not in taken and name not in planned.values())

    meshes = [o for o in objects if o.type == "MESH" and not _linked(o)]
    if opt.rename:
        own = bake.own_collections(bpy.context.scene)
        counter = {}
        # lows first, so a high can see which parts have a low
        for obj in sorted(meshes, key=lambda o: naming.role_from_name(o.name) == "high"):
            base, lod = naming.split_lod(naming.strip_dup_suffix(obj.name))
            if naming.is_collision_name(base) or conv.matches(base):
                continue
            tail = f"{conv.sep or '_'}LOD{lod}" if lod else ""
            asset = _asset_for(obj, opt, conv, own)
            role = naming.role_from_name(base)
            part, whole = _part(conv, base, asset)
            tag = ""
            low = conv.make(asset, part, "low")
            if role == "high" and low not in taken and low not in planned.values():
                # no low has all these words: the ones after 'high' may be a tag
                head, tag = naming.split_high(base)
                if tag:
                    head_part, head_whole = _part(conv, head, asset)
                    if head_part or head_whole:
                        part, whole = head_part, head_whole
                    else:
                        tag = ""
            if tag:
                tag = naming.numbered(
                    tag, lambda t: free(conv.make(asset, part, role, t) + tail, obj.name))
            elif not (whole and free(conv.make(asset, None, role) + tail, obj.name)):
                if not part:
                    counter[asset] = counter.get(asset, 0) + 1
                    part = f"Part{counter[asset]:02d}"
                part = naming.numbered(
                    part, lambda p: free(conv.make(asset, p, role) + tail, obj.name))
            planned[obj.name] = conv.make(asset, part, role, tag) + tail
    if opt.strip_duplicates:
        for obj in meshes:
            cur = planned.get(obj.name, obj.name)
            if naming.has_dup_suffix(cur):
                base = naming.strip_dup_suffix(cur)
                if free(base, obj.name):
                    planned[obj.name] = base
                else:
                    rep.skip("names", f"{obj.name} (another object is already called {base})")
    for old, new in planned.items():
        if new != old:
            rep.change("names", f"{old} -> {new}")
            if not rep.dry_run:
                bpy.data.objects[old].name = new
    if opt.match_data_names:
        for obj in meshes:
            name = planned.get(obj.name, obj.name) if rep.dry_run else obj.name
            me = obj.data
            if _other_users(me) != 0 or me.name == name:
                continue
            other = bpy.data.meshes.get(name)
            if other is not None and other != me:
                rep.skip("names", f"mesh data of {name} (a mesh called {name} already exists)")
                continue
            rep.change("names", f"mesh data {me.name} -> {name}")
            if not rep.dry_run:
                me.name = name


def run_fixes(objects, opt, dry_run=False):
    """Apply (or with dry_run, plan) the chosen fixes. Returns a Report."""
    rep = Report(dry_run)
    objects = [o for o in objects if o is not None]
    lost = turned_off.refresh(bpy.context)
    _fix_hierarchy(objects, opt, rep, lost)
    alive = objects if dry_run else [o for o in objects if _alive(o)]
    meshes = [o for o in alive if o.type == "MESH"]
    _fix_mesh(meshes, opt, rep)
    _fix_transforms(meshes, opt, rep, lost)
    _fix_origins(meshes, opt, rep, lost)
    _fix_materials(meshes, opt, rep)
    _fix_names(alive, opt, rep)
    return rep
