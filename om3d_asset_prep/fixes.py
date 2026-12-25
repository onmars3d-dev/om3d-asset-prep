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
from itertools import groupby

import bmesh
import bpy
import numpy as np
from mathutils import Matrix, Vector

from . import bake
from . import custom_normals
from . import mesh_checks
from . import naming
from . import turned_off
from .placing import FLAT, constrained, flat, group_empties, used_objects

STEPS = (
    ("hierarchy", "Hierarchy"),
    ("mesh", "Mesh cleanup"),
    ("transforms", "Transforms"),
    ("origins", "Origins"),
    ("materials", "Materials"),
    ("names", "Names"),
)


# Modifiers that give the same result in the world whatever the object's own axes, origin
# and scale are. Add one only together with a case in tests/blender/test_fix_shape.py.
SAFE_MODIFIERS = {"SUBSURF", "TRIANGULATE", "WEIGHTED_NORMAL", "EDGE_SPLIT", "ARMATURE"}
# These have a size in the object's own units, so they are safe while the scale stays.
SAFE_UNLESS_SCALED = {"BEVEL", "SOLIDIFY", "WELD", "MULTIRES"}
SMOOTH_BY_ANGLE = "Smooth by Angle"   # the node group of Shade Auto Smooth
# These read another object where it is in the world, so a new transform on that object should
# change nothing. Fix tries it on copies first, see _would_change().
TRIED_FIRST = {"BOOLEAN": ("object", "collection"), "SHRINKWRAP": ("target", "auxiliary_target")}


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


def _referenced_objects(leave_out=()):
    """Objects some modifier or constraint points at (mirror objects, array offsets,
    constraint targets...). Removing one of those would change other objects.
    leave_out: modifier types that don't count."""
    out, seen = set(), {}
    for o in bpy.data.objects:
        for owner in [m for m in o.modifiers if m.type not in leave_out] + list(o.constraints):
            out |= used_objects(owner, seen)
    return out


_ACROSS = np.array([(1, 0, 0), (0, 1, 0), (0, 0, 1), (.27, .53, .8), (.8, -.27, .53), (-.53, .8, .27)])


def _shape(obj, depsgraph):
    """The evaluated mesh in numbers that don't depend on the order of its verts: how many verts,
    corners and faces, the volume, and where the verts are along six directions."""
    ev = obj.evaluated_get(depsgraph)
    me = ev.to_mesh()

    def read(items, name, size):
        values = np.empty(len(items) * size)
        items.foreach_get(name, values)
        return values.reshape(-1, size)

    faces = me.polygons
    volume = (read(faces, "center", 3) * read(faces, "normal", 3) * read(faces, "area", 1)).sum() / 3
    along = np.sort(read(me.vertices, "co", 3) @ _ACROSS.T, axis=0)
    counts = len(me.vertices), len(me.loops), len(faces)
    ev.to_mesh_clear()
    return counts, volume, along


def _same_shape(a, b):
    (counts_a, volume_a, along_a), (counts_b, volume_b, along_b) = a, b
    if counts_a != counts_b:
        return False
    size = np.abs(along_a).max(initial=0.0)
    return bool(abs(volume_a - volume_b) <= size ** 3 * 1e-4
                and np.abs(along_a - along_b).max(initial=0.0) <= size * 1e-5)


def _apply_to_mesh(me, matrix, mirrored):
    custom_normals.hold(me, matrix)
    me.transform(matrix, shape_keys=True)
    if mirrored:
        me.flip_normals()
    custom_normals.put_back(me)


def _would_change(plans):
    """Which objects can't get a new transform, because another object's Boolean or Shrinkwrap
    modifier uses them and could then give another shape: {object: name of that other object}.
    plans: {object: (matrix for its mesh, mirrored, ...)}.

    Boolean gives another result when faces lie exactly on each other, and Shrinkwrap measures
    offsets and distances in the target's own units. That is hard to tell from the settings, so
    the modifiers get copies with the new transform for a moment, and the results are compared."""
    uses = []   # (user, modifier, property, its value, the objects in plans it reads)
    for user in bpy.data.objects:
        for m in user.modifiers:
            if m.type not in TRIED_FIRST or not (m.show_viewport or m.show_render):
                continue
            for prop in TRIED_FIRST[m.type]:
                value = getattr(m, prop)
                if value is None or (m.type == "BOOLEAN" and prop != m.operand_type.lower()):
                    continue
                read = [o for o in (value.all_objects if prop == "collection" else [value])
                        if o in plans]
                if read:
                    uses.append((user, m, prop, value, read))
    if not uses:
        return {}

    depsgraph = bpy.context.evaluated_depsgraph_get()
    on = turned_off.turned_on(bpy.context.view_layer)
    changed = {user for user, m, *_ in uses   # these can't be tried
               if (user.type != "MESH" or _linked(user) or not m.show_viewport
                   or user not in on and not turned_off.has_modifiers_applied(user, depsgraph))}
    tried = [use for use in uses if use[0] not in changed]
    before = {user: _shape(user, depsgraph) for user in {use[0] for use in tried}}
    copies, meshes, collections = {}, [], []
    try:
        for _user, m, prop, value, read in tried:
            for obj in read:
                if obj not in copies:
                    matrix, mirrored = plans[obj][:2]
                    meshes.append(obj.data.copy())
                    _apply_to_mesh(meshes[-1], matrix, mirrored)
                    copies[obj] = obj.copy()
                    copies[obj].data = meshes[-1]
                    copies[obj].matrix_world = obj.matrix_world @ matrix.inverted()
            if prop == "collection":
                collections.append(bpy.data.collections.new("om3d_try"))
                for obj in value.all_objects:
                    collections[-1].objects.link(copies.get(obj, obj))
            setattr(m, prop, collections[-1] if prop == "collection" else copies[value])
        depsgraph = bpy.context.evaluated_depsgraph_get()
        changed |= {user for user, shape in before.items()
                    if not _same_shape(shape, _shape(user, depsgraph))}
    finally:
        for _user, m, prop, value, _read in tried:
            setattr(m, prop, value)
        for col in collections:
            bpy.data.collections.remove(col)
        for me in meshes:
            bpy.data.meshes.remove(me)   # and the object that uses it
        turned_off.refresh(bpy.context)
    return {obj: user.name for user, *_, read in uses if user in changed for obj in read}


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


def _why_animated(obj, layout):
    """Why obj's transform must stay as it is, or '' when nothing on it or right under it
    is animated."""
    if _animated(obj):
        return "animated"
    child = next((c for c in layout.children(obj) if _animated(c)), None)
    return f"its child {child.name} is animated" if child is not None else ""


def _why_held(obj, layout):
    """Why something else than obj's own values and its parent's transform decides where obj
    or a child is, or ''. New values would then move it."""
    if obj in layout.lost:
        return turned_off.REASON
    if constrained(obj):
        return "has constraints"
    if layout.parent(obj) is not None and obj.parent_type.startswith("VERTEX"):
        return "parented to a vertex"
    child = next((c for c in layout.children(obj) if c.parent_type.startswith("VERTEX")), None)
    return f"its child {child.name} is parented to a vertex" if child is not None else ""


def _verts_in_use(obj, layout):
    """{number: who} for the verts of obj's mesh that something knows by their number: Hook
    modifiers and children parented to a vertex. Blender only keeps those numbers right when
    verts are removed in Edit Mode."""
    out = {}
    for m in obj.modifiers:
        if m.type == "HOOK":
            out.update(dict.fromkeys(m.vertex_indices, f"its {m.name} modifier is assigned to verts"))
    for c in layout.children(obj):
        if c.parent_type.startswith("VERTEX"):
            numbers = c.parent_vertices[:3 if c.parent_type == "VERTEX_3" else 1]
            out.update(dict.fromkeys(numbers, f"its child {c.name} is parented to a vertex"))
    return out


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


def _skewed(matrix):
    """True when location, rotation and scale can't express this matrix. That happens to a
    rotated object under a parent with uneven scale."""
    back = Matrix.LocRotScale(*matrix.decompose()).to_3x3()
    m = matrix.to_3x3()
    size = max(c.length for c in m.col)
    return any(abs(back[i][j] - m[i][j]) > size * 1e-4 for i in range(3) for j in range(3))


def _only_moves(matrix):
    """True for a matrix without rotation and scale."""
    m = matrix.to_3x3()
    return all(abs(m[i][j] - (i == j)) < 1e-4 for i in range(3) for j in range(3))


class _Layout:
    """Parents and transforms after the steps so far. Fix changes the scene and reads it back.
    A Preview must leave the scene alone, so what each step would have done is noted here, and
    the next step goes on from that."""

    def __init__(self, dry_run):
        self.dry_run = dry_run
        self.lost = turned_off.refresh(bpy.context)   # objects whose place can't be worked out
        self.removed = set()   # Preview: empties that would be gone
        self.noted = {}        # Preview: {object: (parent, parent inverse, basis, world matrix)}
        self.verts = {}        # Preview: {mesh: its verts after the cleanup}
        self.kids = {}         # {parent: its children, as the keys of a dict}
        for o in bpy.data.objects:
            self.kids.setdefault(o.parent, {})[o] = None

    def _values(self, obj):
        return self.noted.get(obj) or (obj.parent, obj.matrix_parent_inverse.copy(),
                                       obj.matrix_basis.copy(), obj.matrix_world.copy())

    def parent(self, obj):
        return self.noted[obj][0] if obj in self.noted else obj.parent

    def children(self, obj):
        return list(self.kids.get(obj, ()))

    def basis(self, obj):
        return self._values(obj)[2]

    def world(self, obj):
        return self._values(obj)[3]

    def parents(self, obj):
        """All parents above obj, the nearest one first."""
        out = []
        while (obj := self.parent(obj)) is not None:
            out.append(obj)
        return out

    def depth(self, obj):
        return len(self.parents(obj))

    def set_parent(self, obj, new_parent):
        """Give obj another parent, or None, without moving it."""
        del self.kids[self.parent(obj)][obj]
        self.kids.setdefault(new_parent, {})[obj] = None
        world = self.world(obj)
        inverse = self.world(new_parent).inverted_safe() if new_parent else Matrix()
        if self.dry_run:
            self.noted[obj] = new_parent, inverse, world, world
            return
        obj.parent = new_parent
        obj.matrix_parent_inverse = inverse
        obj.matrix_world = world

    def remove(self, obj):
        del self.kids[self.parent(obj)][obj]
        if self.dry_run:
            self.removed.add(obj)
        else:
            bpy.data.objects.remove(obj, do_unlink=True)

    def set_world(self, obj, new_world, applied=False):
        """Give obj a new world matrix without moving any of its children. applied: what it had
        before is in its mesh now."""
        parent, inverse, basis, old_world = self._values(obj)
        kids = [(c, *self._values(c)[1:]) for c in self.children(obj)]
        undo = new_world.inverted_safe()
        if self.dry_run:
            self.noted[obj] = parent, inverse, basis @ old_world.inverted_safe() @ new_world, new_world
        else:
            obj.matrix_world = new_world
        for c, inverse, basis, world in kids:
            new_basis = (new_world @ inverse).inverted_safe() @ world
            free = c.parent_type in {"OBJECT", "ARMATURE"}
            if applied and free and inverse != Matrix() and not c.constraints and not _skewed(world):
                # Parented with Ctrl+P: the parent inverse makes up for the rotation and scale obj had
                # then. c gets a new one, as from Blender's own Apply. With the old one, a clean child
                # of a mesh with scale 0.01 would really have a scale of 100 from now on.
                frame = old_world @ inverse   # what c's own values start from
                plain = _only_moves(frame)
                start = Matrix.Translation(frame.translation) if plain else frame
                inverse = undo @ frame @ start.inverted_safe()   # rounding stays in here
                basis = start @ basis
                if not self.dry_run:
                    c.matrix_parent_inverse = inverse
                    if plain:   # its rotation and scale keep the numbers they have
                        c.location += start.translation
                    else:
                        c.matrix_basis = basis
            elif free and (c.constraints or _skewed(new_basis)):
                # setting matrix_world would straighten a skewed child, and count a constraint
                # twice; the parent inverse leaves the child's own values alone
                inverse = undo @ old_world @ inverse
                if not self.dry_run:
                    c.matrix_parent_inverse = inverse
            else:
                basis = new_basis
                if not self.dry_run:
                    c.matrix_world = world
            if self.dry_run:
                self.noted[c] = obj, inverse, basis, world


def _left(objects, layout):
    """The objects that weren't removed as a group empty."""
    return [o for o in objects if o not in layout.removed and _alive(o)]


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

def _fix_hierarchy(objects, opt, rep, layout):
    if opt.remove_empty_parents:
        empties = group_empties(objects)
        scope = set(objects)
        referenced = _referenced_objects() if empties else set()
        for e in sorted(empties, key=layout.depth, reverse=True):
            kids = layout.children(e)
            if _linked(e):
                rep.skip("hierarchy", f"{e.name} (linked from a library)")
                continue
            if e not in scope and any(c not in scope for c in kids):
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
            why = _why_animated(e, layout)
            if why:
                rep.skip("hierarchy", f"{e.name} ({why})")
                continue
            if e.constraints:
                rep.skip("hierarchy", f"{e.name} (has constraints)")
                continue
            if e in layout.lost:
                rep.skip("hierarchy", f"{e.name} ({turned_off.REASON})")
                continue
            held = next((c for c in kids if constrained(c)), None)
            if held is not None:
                rep.skip("hierarchy", f"{e.name} (its child {held.name} has constraints)")
                continue
            skewed = next((c for c in kids if _skewed(c.matrix_world)), None)
            if skewed is not None:
                rep.skip("hierarchy", f"{e.name} (its uneven scale skews {skewed.name})")
                continue
            rep.change("hierarchy", f"removed empty {e.name}, kept its {len(kids)} child(ren) in place")
            for c in kids:
                layout.set_parent(c, layout.parent(e))
            layout.remove(e)
    if opt.flatten:
        for o in sorted(_left(objects, layout), key=layout.depth, reverse=True):
            parents = layout.parents(o)
            if parents and not _linked(o):
                if _animated(o):
                    rep.skip("hierarchy", f"{o.name} (animated)")
                    continue
                if any(_animated(p) for p in parents):
                    rep.skip("hierarchy", f"{o.name} (follows an animated parent)")
                    continue
                rig = next((layout.parent(p) for p in (o, *parents) if p.parent_type == "BONE"),
                           None)
                if rig is not None:
                    rep.skip("hierarchy", f"{o.name} (follows a bone of {rig.name})")
                    continue
                if o in layout.lost or constrained(o):
                    why = turned_off.REASON if o in layout.lost else "has constraints"
                    rep.skip("hierarchy", f"{o.name} ({why})")
                    continue
                if _skewed(o.matrix_world):
                    rep.skip("hierarchy", f"{o.name} (skewed by the uneven scale of a parent)")
                    continue
                rep.change("hierarchy", f"unparented {o.name} from {parents[0].name}")
                layout.set_parent(o, None)


def _fix_mesh(meshes, opt, rep, layout):
    if not (opt.merge_by_distance or opt.delete_loose or opt.recalc_normals
            or opt.dissolve_degenerate or opt.triangulate_ngons):
        return
    done = set()  # mesh datablocks already handled (instances share one)
    for obj in meshes:
        me = obj.data
        if me in done:
            continue
        done.add(me)
        # The work runs on a copy. When there is a reason why the mesh can't change, the copy is
        # thrown away, so the object is only listed as skipped when there was something to fix.
        others = _other_users(me)
        why = ("linked from a library" if _linked(obj)
               else f"mesh shared with {others} other object(s)" if others > 0 else "")
        in_use = _verts_in_use(obj, layout)
        notes = []

        def work(bm):
            nonlocal why
            changed = False
            bm.verts.ensure_lookup_table()
            held = {i: bm.verts[i] for i in in_use if i < len(bm.verts)}
            scale = mesh_checks.mesh_scale(obj)   # both thresholds are sizes in the scene
            tol = mesh_checks.scaled_tolerance(bm, opt.tolerance / scale)
            zero_area = opt.zero_area / scale ** 2
            if opt.dissolve_degenerate:
                bad = [f for f in bm.faces if f.calc_area() <= zero_area]
                if bad:
                    edges = list({e for f in bad for e in f.edges})
                    bmesh.ops.dissolve_degenerate(bm, dist=tol, edges=edges)
                    left = [f for f in bm.faces if f.calc_area() <= zero_area]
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
                # the ones in the same place first: what very short edges join after that stays
                bmesh.ops.remove_doubles(bm, verts=list(bm.verts), dist=tol * mesh_checks.SAME_PLACE)
                verts = mesh_checks.overlapping_verts(bm, tol).get("verts")
                if verts:
                    bmesh.ops.remove_doubles(bm, verts=verts, dist=tol)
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
            bm.verts.index_update()
            why = why or next((in_use[i] for i, v in held.items() if not v.is_valid or v.index != i), "")
            if rep.dry_run and changed and not why and opt.origin != "KEEP":
                layout.verts[me] = np.array([v.co for v in bm.verts]).reshape(-1, 3)
            return changed and not why and not rep.dry_run

        _edit_bmesh(me, work)
        if notes and why:
            rep.skip("mesh", f"{obj.name} ({why})")
        elif notes:
            rep.change("mesh", f"{obj.name}: " + ", ".join(notes))


def _fix_transforms(meshes, opt, rep, layout):
    if not opt.transforms:
        return
    referenced = _referenced_objects(TRIED_FIRST)
    # parents first: what is applied to a parent moves on to its children
    for _depth, objs in groupby(sorted(meshes, key=layout.depth), key=layout.depth):
        plans = _transforms_to_apply(objs, opt, rep, layout, referenced)
        bad = _would_change(plans)
        for obj, (matrix, mirrored, note) in plans.items():
            if obj in bad:
                rep.skip("transforms", f"{obj.name} (used by {bad[obj]}, whose shape could change)")
                continue
            rep.change("transforms", note)
            if not rep.dry_run:
                _apply_to_mesh(obj.data, matrix, mirrored)
            layout.set_world(obj, obj.matrix_world @ matrix.inverted(), applied=True)


def _transforms_to_apply(objs, opt, rep, layout, referenced):
    """{object: (the matrix to move into its mesh, mirrored, line for the report)}. Lists the
    objects it leaves out as skipped."""
    eps = 1e-6
    plans = {}
    for obj in objs:
        basis = layout.basis(obj)
        loc, rot, scale = basis.decompose()
        has_rot = rot.angle > eps
        has_scale = any(abs(s - 1.0) > eps for s in scale)
        has_loc = opt.apply_location and loc.length > eps
        if not (has_rot or has_scale or has_loc):
            continue
        if not _single_user_mesh(obj, rep, "transforms"):
            continue
        why = _why_animated(obj, layout) or _why_held(obj, layout)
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
        if flat(basis) or flat(obj.matrix_world):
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
        plans[obj] = applied, negative, note
    return plans


def _fix_origins(meshes, opt, rep, layout):
    if opt.origin == "KEEP":
        return
    referenced = _referenced_objects(TRIED_FIRST)
    plans = {}
    for obj in meshes:
        if not _single_user_mesh(obj, rep, "origins"):
            continue
        me = obj.data
        co = layout.verts.get(me)
        if co is None:
            co = np.empty(len(me.vertices) * 3, dtype=np.float64)
            me.vertices.foreach_get("co", co)
            co = co.reshape(-1, 3)
        if not len(co):
            continue
        mw = obj.matrix_world.copy()
        if flat(mw):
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
        now = layout.world(obj)   # where the steps before leave the origin
        local = now.inverted() @ target
        own = layout.basis(obj)
        step = own.to_3x3() @ local   # what would be added to its location
        if ((target - now.translation).length <= 1e-6 * max(np.abs(lo).max(), np.abs(hi).max())
                or step.length <= 1e-6 * own.translation.length):
            continue   # it is there already, apart from rounding
        why = _why_animated(obj, layout) or _why_held(obj, layout)
        if why:
            rep.skip("origins", f"{obj.name} ({why})")
            continue
        why = _why_shape_changes(obj, False, referenced)
        if why:
            rep.skip("origins", f"{obj.name} ({why})")
            continue
        plans[obj] = Matrix.Translation(-local), False
    bad = _would_change(plans)
    label = {"BOUNDS": "bounds center", "BOTTOM": "bottom center", "WORLD": "world origin"}[opt.origin]
    for obj, (matrix, _mirrored) in plans.items():
        if obj in bad:
            rep.skip("origins", f"{obj.name} (used by {bad[obj]}, whose shape could change)")
            continue
        rep.change("origins", f"{obj.name}: origin to {label}")
        if not rep.dry_run:
            obj.data.transform(matrix, shape_keys=True)
        layout.set_world(obj, layout.world(obj) @ matrix.inverted())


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
            gone = []
            for i in reversed(empty):
                if obj.material_slots[i].link != "DATA":
                    rep.skip("materials", f"{obj.name} slot {i + 1} (linked to the object, not the mesh)")
                elif i in used:
                    rep.skip("materials", f"{obj.name} slot {i + 1} (faces still assigned to it)")
                else:
                    gone.append(i)
            if not gone:
                continue
            rep.change("materials", f"{obj.name}: removed {len(gone)} empty slot(s)")
            if rep.dry_run:
                continue
            # pop() moves up what is set on the mesh, but not what is set on the object
            left = [(s.link, s.material) for i, s in enumerate(obj.material_slots) if i not in gone]
            for i in gone:
                me.materials.pop(index=i)
            for slot, (link, material) in zip(obj.material_slots, left):
                slot.link = link
                slot.material = material
    if opt.purge_materials:
        for m in [m for m in bpy.data.materials if m.users == 0 and not m.use_fake_user]:
            if m.library:
                continue
            rep.change("materials", f"deleted unused material {m.name}")
            if not rep.dry_run:
                bpy.data.materials.remove(m)


def _asset_for(obj, opt, conv, own):
    if opt.asset_name:
        return conv.asset_token(opt.asset_name) or "Asset"
    for col in own.get(obj, ()):
        if col.name not in ("Collection", "Scene Collection"):
            t = conv.asset_token(col.name)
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


def _fix_names(objects, opt, rep, layout):
    conv = opt.convention or naming.Convention()
    taken = set(bpy.data.objects.keys()).difference(o.name for o in layout.removed)
    planned = {}

    def free(name, current):
        return name == current or (name not in taken and name not in planned.values())

    meshes = [o for o in objects if o.type == "MESH" and not _linked(o)]
    if opt.rename:
        own = bake.own_collections(bpy.context.scene)
        counter = {}
        # lows first, so a high can see which parts have a low
        for obj in sorted(meshes, key=lambda o: naming.role_from_name(conv.plain_words(o.name)) == "high"):
            base, lod = naming.split_lod(naming.strip_dup_suffix(obj.name))
            if naming.is_collision_name(base) or conv.matches(base):
                continue
            base = conv.plain_words(base)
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
        by_name = {me.name: me for me in bpy.data.meshes if me.library is None}
        for obj in meshes:
            name = planned.get(obj.name, obj.name) if rep.dry_run else obj.name
            me = obj.data
            if _other_users(me) != 0 or me.name == name:
                continue
            other = by_name.get(name)
            spare = other is not None and other.users == 0       # left over from a deleted object
            if other is not None and other != me and not spare:
                rep.skip("names", f"mesh data of {name} (a mesh called {name} already exists)")
                continue
            rep.change("names", f"mesh data {me.name} -> {name}")
            del by_name[me.name]
            by_name[name] = me
            if not rep.dry_run:
                if spare:
                    other.name = f"{name}_unused"
                me.name = name


def run_fixes(objects, opt, dry_run=False):
    """Apply (or with dry_run, plan) the chosen fixes. Returns a Report."""
    rep = Report(dry_run)
    objects = [o for o in objects if o is not None]
    layout = _Layout(dry_run)
    _fix_hierarchy(objects, opt, rep, layout)
    left = _left(objects, layout)
    meshes = [o for o in left if o.type == "MESH"]
    _fix_mesh(meshes, opt, rep, layout)
    _fix_transforms(meshes, opt, rep, layout)
    _fix_origins(meshes, opt, rep, layout)
    _fix_materials(meshes, opt, rep)
    _fix_names(left, opt, rep, layout)
    return rep
