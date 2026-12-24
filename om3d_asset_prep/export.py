# SPDX-License-Identifier: GPL-3.0-or-later
"""Batch Export core: one FBX per asset with a preset (Unreal, Substance, Marmoset).

Your objects are never changed. Each export builds temporary copies from the
evaluated meshes (modifiers applied), bakes the world transform in, moves the
asset to the origin, exports the copies, and deletes them again. Originals whose
names the copies need are renamed for the moment of export and put back.
"""
import os
import re
import time
from dataclasses import dataclass, field

import bmesh
import bpy
import numpy as np
from mathutils import Matrix, Vector

from . import bake
from . import custom_normals
from . import naming
from . import turned_off

TMP_SUFFIX = "__om3d_export_tmp"
TMP_COLLECTION = "__OM3D_Export_Tmp"

PRESET_KEYS = ("UNREAL", "SUBSTANCE", "MARMOSET")

# Defaults from the spec table. Editable copies live in add-on preferences.
PRESET_DEFAULTS = {
    "UNREAL": dict(axis_forward="-Y", axis_up="Z", global_scale=1.0, apply_unit_scale=True,
                   smoothing="FACE", triangulate=False, include_high=False, collision=True,
                   lods=True, strip_low=True),
    "SUBSTANCE": dict(axis_forward="Y", axis_up="Z", global_scale=1.0, apply_unit_scale=True,
                      smoothing="FACE", triangulate=True, include_high=True, collision=False,
                      lods=False, strip_low=False),
    "MARMOSET": dict(axis_forward="Y", axis_up="Z", global_scale=1.0, apply_unit_scale=True,
                     smoothing="FACE", triangulate=True, include_high=True, collision=False,
                     lods=False, strip_low=False),
}


@dataclass
class Settings:
    preset: str = "UNREAL"
    axis_forward: str = "-Y"
    axis_up: str = "Z"
    global_scale: float = 1.0
    apply_unit_scale: bool = True
    smoothing: str = "FACE"
    triangulate: bool = False
    include_high: bool = False
    collision: bool = True
    lods: bool = True
    strip_low: bool = True
    merge_highs: bool = True     # several highs per low become one <base>_high mesh
    group_by: str = "ASSET"      # ASSET (name) or COLLECTION
    pivot: str = "BOTTOM"        # BOTTOM, CENTER, KEEP
    root: str = ""               # absolute export folder


@dataclass
class Item:
    obj: object
    name: str                    # name in the FBX


@dataclass
class FileJob:
    asset: str
    kind: str                    # "low", "high", "game", "lod1"...
    path: str
    items: list = field(default_factory=list)   # Item
    merge: list = field(default_factory=list)   # [(name, [objs])] meshes joined into one
    tris: int = 0


@dataclass
class AssetJob:
    asset: str
    objects: list = field(default_factory=list)   # all that goes into the files
    files: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    pivot: Vector = None


@dataclass
class Plan:
    assets: list = field(default_factory=list)
    skipped: list = field(default_factory=list)   # (object name, reason)
    errors: list = field(default_factory=list)


# --------------------------------------------------------------------------
# Planning
# --------------------------------------------------------------------------

def _parse(conv, name):
    """(info dict, lod level). Strips .001 and a _LODn suffix before parsing."""
    base = naming.strip_dup_suffix(name)
    base, lod = naming.split_lod(base)
    return conv.parse(base), lod, base


def tri_count(obj, depsgraph):
    ev = obj.evaluated_get(depsgraph)
    try:
        me = ev.to_mesh()
    except RuntimeError:
        return 0
    try:
        return sum(len(p.vertices) - 2 for p in me.polygons)
    finally:
        ev.to_mesh_clear()


OFF_REASON = turned_off.REASON + ", so its modifiers, shape keys and constraints can't be applied"


def _turned_off(obj, depsgraph, on, lost):
    """True when Blender can't give us this mesh in its place with its modifiers and shape
    keys applied, because the object is disabled in viewports or in an excluded collection."""
    needs = (obj in lost or any(m.show_viewport for m in obj.modifiers)
             or obj.data.shape_keys is not None)
    return needs and obj not in on and (
        obj in lost or not turned_off.has_modifiers_applied(obj, depsgraph))


NOT_A_MESH = {"CURVE": "curve", "SURFACE": "surface", "FONT": "text", "META": "metaball"}


def _not_a_mesh(obj, depsgraph):
    """Why an object that shows a surface but isn't a mesh is left out. None for the rest:
    cameras, empties, or a curve that is only a path for a modifier."""
    if obj.type in NOT_A_MESH and (any(m.type == "NODES" for m in obj.modifiers)
                                   or tri_count(obj, depsgraph)):
        return f"{NOT_A_MESH[obj.type]}, not a mesh: convert it to a mesh first"
    if obj.type == "EMPTY" and obj.instance_type == "COLLECTION" and obj.instance_collection:
        return "collection instance: use Make Instances Real first"
    return None


def _shows_instances(obj, depsgraph):
    """True when there is more to see than the object's own mesh: instances from Geometry
    Nodes, particles or its Instancing settings. Older Blender versions can't tell."""
    ev = obj.evaluated_get(depsgraph)
    if not hasattr(ev, "evaluated_geometry"):
        return False
    try:
        return ev.evaluated_geometry().instances_pointcloud() is not None
    except TypeError:   # Blender didn't work it out, because the object is turned off
        return False


def plan(context, objects, conv, s, scene_report=None):
    """Work out every file to write. Nothing is touched."""
    p = Plan()
    if not s.root:
        p.errors.append("Set an export folder first")
    lost = turned_off.refresh(context)
    on = turned_off.turned_on(context.view_layer)
    dg = context.evaluated_depsgraph_get()
    groups = {}   # asset -> {"low": [(obj, lod)], "high": [], "col": []}
    collision = []
    own = bake.own_collections(context.scene) if s.group_by == "COLLECTION" else {}
    # a collection can be named with the prefix: SM_Gun holds the asset Gun
    asset_in = {cols[0].name: naming.without_prefix(cols[0].name, conv.prefix) for cols in own.values()}
    home = {asset: col for col, asset in asset_in.items()}
    loose = set(context.scene.collection.objects)

    def bucket(asset):
        return groups.setdefault(asset, {"low": [], "high": [], "col": []})

    for obj in objects:
        info, lod, base = _parse(conv, obj.name)
        named = info is not None and info["role"] is not None
        role = info["role"] if named else naming.role_from_name(conv.plain_words(base))
        left_out = role == "high" and not s.include_high
        if obj.type != "MESH":
            why = None if left_out and named else _not_a_mesh(obj, dg)
            if why:
                p.skipped.append((obj.name, why))
            continue
        if naming.is_collision_name(obj.name):
            if s.collision:
                collision.append(obj)
            continue
        if obj in own:
            asset = own[obj][0].name
        elif s.group_by == "COLLECTION" and obj in loose:
            p.skipped.append((obj.name, "not in a collection"))
            continue
        elif info is None:
            p.skipped.append((obj.name, "name doesn't match the convention"))
            continue
        else:   # by name, also for an object that is only in a bake group
            asset = home.get(info["asset"], info["asset"])
        if lod and not s.lods:
            p.skipped.append((obj.name, f"LOD{lod} (LODs off in this preset)"))
            continue
        if left_out and not named:
            p.skipped.append((obj.name, "high poly by its name (highs off in this preset)"))
            continue
        if not left_out and _turned_off(obj, dg, on, lost):
            p.skipped.append((obj.name, OFF_REASON))
            continue
        bucket(asset)[role].append((obj, lod) if role == "low" else obj)

    for obj in collision:
        asset = own[obj][0].name if obj in own else None
        if asset not in groups:   # no other mesh in its collection: go by its name
            asset = conv.collision_asset(obj.name)
            asset = home.get(asset, asset)
        if not asset:
            p.skipped.append((obj.name, "collision name doesn't say which asset"))
        elif _turned_off(obj, dg, on, lost):
            p.skipped.append((obj.name, OFF_REASON))
        else:
            bucket(asset)["col"].append(obj)

    sep = conv.sep or "_"
    for asset in sorted(groups):
        g = groups[asset]
        job = AssetJob(asset)
        lows = g["low"]
        if not lows:
            job.warnings.append("No low objects, only highs: nothing to export"
                                if g["high"] else "Nothing to export")
            p.assets.append(job)
            continue
        safe = naming.safe_name(asset_in.get(asset, asset))
        folder = os.path.join(s.root, safe)
        stem = conv.prefix + safe
        lod_levels = sorted({lod for _o, lod in lows})
        game = s.preset == "UNREAL"
        for lod in lod_levels:
            objs = [o for o, l in lows if l == lod]
            if game:
                name = stem + (f"{sep}LOD{lod}" if lod else "") + ".fbx"
                kind = f"lod{lod}" if lod else "game"
            else:
                if lod:
                    continue
                name = f"{stem}{sep}{conv.low or 'low'}.fbx"
                kind = "low"
            f = FileJob(asset, kind, os.path.join(folder, name))
            for o in objs:
                n = naming.strip_dup_suffix(o.name)
                if lod:
                    n = naming.split_lod(n)[0]
                    n = (conv.strip_low(n) if s.strip_low else n) + f"{sep}LOD{lod}"
                elif s.strip_low:
                    n = conv.strip_low(n)
                f.items.append(Item(o, n))
            if lod == 0 and s.collision:
                for c in g["col"]:
                    n = naming.strip_dup_suffix(c.name)
                    if s.strip_low:   # UCX_SM_Crate_low_01 goes with the mesh SM_Crate
                        n = re.sub(rf"{re.escape(sep + (conv.low or 'low'))}(?=[\W_]|$)", "", n)
                    f.items.append(Item(c, n))
            f.tris = sum(tri_count(i.obj, dg) for i in f.items)
            job.files.append(f)
        if s.include_high and g["high"]:
            f = FileJob(asset, "high", os.path.join(folder, f"{stem}{sep}{conv.high or 'high'}.fbx"))
            by_name = {}   # name in the file -> highs
            for h in g["high"]:
                info, _lod, _b = _parse(conv, h.name)
                name = (conv.make(info["asset"], info["part"], "high") if info and info["role"]
                        else naming.strip_dup_suffix(h.name))
                by_name.setdefault(name, []).append(h)
            for name, hs in sorted(by_name.items()):
                hs.sort(key=lambda o: o.name)
                if s.merge_highs and len(hs) > 1:
                    f.merge.append((name, hs))
                elif s.merge_highs:
                    f.items.append(Item(hs[0], name))
                else:
                    for h in hs:
                        f.items.append(Item(h, naming.strip_dup_suffix(h.name)))
            f.tris = sum(tri_count(o, dg) for o in g["high"])
            job.files.append(f)
        elif s.include_high and s.preset != "UNREAL":
            job.warnings.append("No highs found for the bake file")
        job.objects = [i.obj for f in job.files for i in f.items]
        job.objects += [o for f in job.files for _name, highs in f.merge for o in highs]
        job.pivot = _pivot([o for o, _l in lows], s.pivot, dg)
        if game and bake.exploded(job.objects):
            job.warnings.append("Pairs are still exploded. Press Reset in Bake Prep first")
        _name_clashes(job)
        job.warnings += [f"{o.name}: its instances are not in the file. Add a Realize Instances "
                         "node, or use Make Instances Real"
                         for o in job.objects if _shows_instances(o, dg)]
        if scene_report:
            job.warnings += scene_warnings(scene_report, job.objects)
        p.assets.append(job)
    _same_files(p)
    return p


def _same_files(p):
    """An error for every two files that would land on the same path. Upper and lower case
    are the same name on Windows and Mac disks, so SM_Crate.fbx and SM_crate.fbx clash."""
    taken = {}
    for job in p.assets:
        for f in job.files:
            asset, kind = taken.setdefault(f.path.lower(), (job.asset, f.kind))
            name = os.path.basename(f.path)
            if asset != job.asset:
                p.errors.append(f"{asset} and {job.asset} would write the same file ({name}). "
                                "Rename one of them")
            elif kind != f.kind:
                p.errors.append(f"{asset}: the {kind} and {f.kind} would write the same file "
                                f"({name}). Change a suffix in the add-on preferences")


def _name_clashes(job):
    for f in job.files:
        seen = {}
        names = [i.name for i in f.items] + [m[0] for m in f.merge]
        for n in names:
            seen[n] = seen.get(n, 0) + 1
        for n, c in seen.items():
            if c > 1:
                job.warnings.append(f"{os.path.basename(f.path)}: {c} meshes would be named {n}")


def _exact_bounds(objs, depsgraph):
    """(min, max) world-space corners of the verts themselves, or None. The box Blender keeps
    per object turns with the object, so on a rotated one it reaches past the mesh."""
    lows, highs = [], []
    for o in objs:
        ev = o.evaluated_get(depsgraph)
        me = ev.to_mesh()
        co = np.empty(len(me.vertices) * 3, np.float32)
        me.vertices.foreach_get("co", co)
        ev.to_mesh_clear()
        if len(co):
            m = np.array(o.matrix_world)
            world = co.reshape(-1, 3) @ m[:3, :3].T + m[:3, 3]
            lows.append(world.min(axis=0))
            highs.append(world.max(axis=0))
    if not lows:
        return None
    return Vector(np.min(lows, axis=0)), Vector(np.max(highs, axis=0))


def _pivot(objs, mode, depsgraph):
    if mode == "KEEP" or not objs:
        return Vector((0.0, 0.0, 0.0))
    b = _exact_bounds(objs, depsgraph)
    if b is None:
        return Vector((0.0, 0.0, 0.0))
    lo, hi = b
    c = (lo + hi) * 0.5
    if mode == "BOTTOM":
        c.z = lo.z
    return c


def scene_warnings(report, objects):
    """Scene Prep errors and warnings that touch these objects."""
    names = {o.name for o in objects}
    out = []
    for _key, data in report.get("issues", {}).items():
        if data.get("severity") not in ("ERROR", "WARNING") or data.get("level") == "FILE":
            continue
        hit = names & set(data.get("objects", {}))
        if hit:
            tag = "Error" if data["severity"] == "ERROR" else "Warning"
            out.append(f"Scene Prep {tag}: {data['label']} on {len(hit)} object"
                       f"{'s' if len(hit) > 1 else ''}")
    return out


# --------------------------------------------------------------------------
# Writing
# --------------------------------------------------------------------------

def _mesh_copy(obj, depsgraph, offset, triangulate=False):
    """New mesh datablock: evaluated mesh with world transform baked, moved by -offset, and
    the normals the viewport shows. A bake only fits the game mesh when both files have the
    same ones. Triangulates here because the FBX exporter's own option changes them."""
    ev = obj.evaluated_get(depsgraph)
    me = bpy.data.meshes.new_from_object(ev, preserve_all_data_layers=True, depsgraph=depsgraph)
    m = Matrix.Translation(-offset) @ obj.matrix_world
    custom_normals.hold(me, m, for_file=True)
    me.transform(m)
    if m.determinant() < 0:
        me.flip_normals()
    if triangulate:
        bm = bmesh.new()
        bm.from_mesh(me)
        bmesh.ops.triangulate(bm, faces=bm.faces)
        bm.to_mesh(me)
        bm.free()
    custom_normals.put_back(me, for_file=True)
    bare = not me.materials
    for i, slot in enumerate(obj.material_slots):
        if slot.link == "OBJECT" or bare:   # the object's own material wins over the mesh's
            while len(me.materials) <= i:
                me.materials.append(None)
            me.materials[i] = slot.material
    return me


def _join(meshes, name, blank):
    """One mesh from several, keeping each face's material. Faces without one get blank when
    others do have a material: the FBX exporter would give them the first one it finds."""
    mats = []
    bm = bmesh.new()
    for me in meshes:
        before = len(bm.faces)
        remap = []
        for m in list(me.materials) or [None]:
            if m not in mats:
                mats.append(m)
            remap.append(mats.index(m))
        bm.from_mesh(me)
        bm.faces.ensure_lookup_table()
        for f in bm.faces[before:]:
            f.material_index = remap[min(f.material_index, len(remap) - 1)]
    used = {f.material_index for f in bm.faces}
    out = bpy.data.meshes.new(name)
    bm.to_mesh(out)
    bm.free()
    for i, m in enumerate(mats):
        out.materials.append(blank if m is None and i in used and any(mats) else m)
    return out


def _fbx_kwargs(s, path):
    return dict(
        filepath=path, use_selection=True, use_visible=False, use_active_collection=False,
        object_types={"MESH"}, use_mesh_modifiers=False, mesh_smooth_type=s.smoothing,
        use_triangles=False, use_tspace=False, use_custom_props=False,
        add_leaf_bones=False, bake_anim=False, axis_forward=s.axis_forward, axis_up=s.axis_up,
        global_scale=s.global_scale, apply_unit_scale=s.apply_unit_scale,
        apply_scale_options="FBX_SCALE_NONE", path_mode="AUTO", batch_mode="OFF")


def run(context, p, s):
    """Write every file in the plan. Returns [(path, ok, message)]."""
    results = []
    scene = context.scene
    vl = context.view_layer
    dg = context.evaluated_depsgraph_get()
    all_objs = list(vl.objects)  # taken now: the view layer's own list goes stale while copies come and go
    old_sel = {o for o in all_objs if o.select_get()}
    old_active = vl.objects.active
    old_mode = old_active.mode if old_active is not None else "OBJECT"  # EDIT, SCULPT, WEIGHT_PAINT...
    if context.mode != "OBJECT" and context.active_object is not None:
        bpy.ops.object.mode_set(mode="OBJECT")
    tmp_col = bpy.data.collections.new(TMP_COLLECTION)
    scene.collection.children.link(tmp_col)
    blank = bpy.data.materials.new("NoMaterial")
    try:
        for job in p.assets:
            for f in job.files:
                results.append(_write(context, dg, tmp_col, job, f, s, blank))
    finally:
        for o in list(tmp_col.objects):
            me = o.data
            bpy.data.objects.remove(o)
            if me and me.users == 0:
                bpy.data.meshes.remove(me)
        bpy.data.collections.remove(tmp_col)
        bpy.data.materials.remove(blank)
        vl.update()
        for o in all_objs:
            try:
                o.select_set(o in old_sel)
            except (ReferenceError, RuntimeError):
                pass  # removed or no longer in the view layer
        vl.objects.active = old_active
        if old_mode != "OBJECT" and old_active is not None:
            try:
                bpy.ops.object.mode_set(mode=old_mode)
            except (RuntimeError, TypeError):
                pass  # the mode can't be re-entered; stay in Object Mode
    return results


def _blocked(path):
    """True when the file is there and can't be replaced."""
    if not os.path.isfile(path):
        return False
    try:
        with open(path, "r+b"):
            return False
    except OSError:
        return True


def _one_line(exc):
    """What went wrong. An error in the FBX exporter comes with its whole Python traceback."""
    lines = [line for line in str(exc).splitlines()
             if line.strip() and not line.startswith((" ", "Location:", "Error: Python:"))]
    return lines[-1] if lines else type(exc).__name__


def _write(context, dg, tmp_col, job, f, s, blank):
    renamed = []
    temps = []
    try:
        os.makedirs(os.path.dirname(f.path), exist_ok=True)
        if _blocked(f.path):   # the exporter only finds out at the end, after all the work
            return (f.path, False, "read-only or open in another program")
        wanted = [(i.name, [i.obj]) for i in f.items] + list(f.merge)
        for name, _objs in wanted:  # free up the names the copies need
            other = bpy.data.objects.get(name)
            # a linked object can't be renamed, and doesn't need to be: names only have to
            # be unique within one .blend
            if other is not None and other.library is None:
                renamed.append((other, name))
                other.name = name + TMP_SUFFIX
        for name, objs in wanted:
            meshes = [_mesh_copy(o, dg, job.pivot, s.triangulate) for o in objs]
            if len(meshes) > 1:
                me = _join(meshes, name, blank)
                for m in meshes:
                    bpy.data.meshes.remove(m)
            else:
                me = meshes[0]
                me.name = name
            ob = bpy.data.objects.new(name, me)
            tmp_col.objects.link(ob)
            temps.append(ob)
        vl = context.view_layer
        vl.update()  # the copies just linked must be known to the view layer
        for o in vl.objects:
            if o is not None:
                o.select_set(False)
        for ob in temps:
            ob.select_set(True)
        vl.objects.active = temps[0] if temps else None
        bad = [ob.name for ob, (name, _o) in zip(temps, wanted) if ob.name != name]
        if not temps:
            return (f.path, False, "nothing to export")
        # Hand the exporter the copies directly. In Local View the copies aren't part of
        # the viewport's selection, and the exporter would write an empty file.
        with context.temp_override(selected_objects=temps, active_object=temps[0], object=temps[0]):
            r = bpy.ops.export_scene.fbx(**_fbx_kwargs(s, f.path))
        if "FINISHED" not in r:
            return (f.path, False, "FBX exporter cancelled")
        msg = f"{len(temps)} mesh{'es' if len(temps) != 1 else ''}, {f.tris:,} tris"
        if bad:
            msg += f" (renamed: {', '.join(bad)})"
        return (f.path, True, msg)
    except Exception as exc:  # report and carry on with the next file
        return (f.path, False, _one_line(exc))
    finally:
        for ob in temps:
            me = ob.data
            bpy.data.objects.remove(ob)
            if me and me.users == 0:
                bpy.data.meshes.remove(me)
        for other, name in renamed:
            other.name = name


def write_log(root, p, results, s):
    """Plain-text log next to the exports. Returns its path (or None)."""
    if not root:
        return None
    lines = [f"OM3D Batch Export  {time.strftime('%Y-%m-%d %H:%M:%S')}",
             f"Preset {s.preset}, axis {s.axis_forward} forward / {s.axis_up} up, "
             f"scale {s.global_scale}, smoothing {s.smoothing}, "
             f"triangulate {'on' if s.triangulate else 'off'}", ""]
    res = {r[0]: r for r in results}
    for job in p.assets:
        lines.append(job.asset)
        for f in job.files:
            r = res.get(f.path)
            state = "OK  " if r and r[1] else "FAIL"
            lines.append(f"  {state} {f.path}  ({r[2] if r else 'not written'})")
        for w in job.warnings:
            lines.append(f"  warn {w}")
        lines.append("")
    if p.skipped:
        lines.append("Skipped")
        lines += [f"  {n}: {why}" for n, why in p.skipped]
    path = os.path.join(root, "om3d_export_log.txt")
    try:
        os.makedirs(root, exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")
    except OSError:
        return None
    return path
