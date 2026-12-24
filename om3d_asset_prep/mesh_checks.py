# SPDX-License-Identifier: GPL-3.0-or-later
"""Read-only mesh checks on a BMesh.

Every function takes a BMesh and returns a dict of offending elements:
{"verts": [...], "edges": [...], "faces": [...]} (keys only when used).
Nothing here writes to the mesh, so callers can run it on a throwaway
bmesh.new() copy for reporting, or on the edit-mode BMesh to select results.
"""
import math

import numpy as np
from mathutils import kdtree
from mathutils.bvhtree import BVHTree


def ngons(bm):
    return {"faces": [f for f in bm.faces if len(f.verts) > 4]}


def _fan_count(v):
    """How many separate face fans meet at a vert. More than 1 = bowtie."""
    seen = set()
    groups = 0
    for f in v.link_faces:
        if f in seen:
            continue
        groups += 1
        seen.add(f)
        stack = [f]
        while stack:
            cur = stack.pop()
            for e in cur.edges:
                if v not in e.verts:
                    continue
                for g in e.link_faces:
                    if g not in seen:
                        seen.add(g)
                        stack.append(g)
    return groups


def non_manifold(bm):
    """Edges shared by 3+ faces, and bowtie verts (two fans touching at a point).

    Open borders and wire edges are not counted here. Borders are normal on
    game assets, and wire edges are reported by loose_geometry.
    """
    edges = [e for e in bm.edges if len(e.link_faces) > 2]
    verts = [v for v in bm.verts if not v.is_manifold and len(v.link_faces) > 1 and _fan_count(v) > 1]
    return {"edges": edges, "verts": verts}


def _islands(bm):
    seen = set()
    for f in bm.faces:
        if f in seen:
            continue
        island = []
        seen.add(f)
        stack = [f]
        while stack:
            cur = stack.pop()
            island.append(cur)
            for e in cur.edges:
                for g in e.link_faces:
                    if g not in seen:
                        seen.add(g)
                        stack.append(g)
        yield island


def _signed_volume(faces):
    vol = 0.0
    for f in faces:
        co = [v.co for v in f.verts]
        a = co[0]
        for i in range(1, len(co) - 1):
            vol += a.dot(co[i].cross(co[i + 1]))
    return vol / 6.0


def _mostly_inward(island, samples=40):
    """Ray parity: from a face, shoot along its normal and count how often the ray crosses
    the shell. Odd = the normal points into the shell. True when most sampled faces do.
    Confirms a negative volume, which can also come from a shell that folds through itself."""
    index = {}
    verts, polys = [], []
    for f in island:
        p = []
        for v in f.verts:
            if v not in index:
                index[v] = len(verts)
                verts.append(v.co.copy())
            p.append(index[v])
        polys.append(p)
    tree = BVHTree.FromPolygons(verts, polys)
    step = max(1, len(island) // samples)
    size = max((max(c[i] for c in verts) - min(c[i] for c in verts)) for i in range(3)) or 1.0
    nudge = size * 1e-6
    inward = outward = 0
    for f in island[::step]:
        n = f.normal
        if n.length < 0.5:
            continue
        p = f.calc_center_median() + n * nudge
        hits = 0
        for _ in range(64):
            h = tree.ray_cast(p, n)
            if h[0] is None:
                break
            hits += 1
            p = h[0] + n * nudge
        if hits % 2:
            inward += 1
        else:
            outward += 1
    return inward > outward


def flipped_normals(bm, volume_eps=1e-12):
    """Two kinds of flip.

    1. Inconsistent winding: a face whose neighbour points the other way.
       Reported as the edges between them.
    2. Inside-out shells: a closed, consistent shell with negative volume whose normals
       a ray test confirms point inward. Reported as the shell's faces.
    """
    bad_edges = [e for e in bm.edges if len(e.link_faces) == 2 and not e.is_contiguous]
    bad_faces = []
    for island in _islands(bm):
        closed = True
        for f in island:
            for e in f.edges:
                if len(e.link_faces) != 2 or not e.is_contiguous:
                    closed = False
                    break
            if not closed:
                break
        if closed and _signed_volume(island) < -volume_eps and _mostly_inward(island):
            bad_faces.extend(island)
    return {"edges": bad_edges, "faces": bad_faces}


def loose_geometry(bm):
    return {"verts": [v for v in bm.verts if not v.link_faces],
            "edges": [e for e in bm.edges if not e.link_faces]}


def zero_area(bm, threshold=1e-10):
    """Collapsed faces: squashed into a line or a point, so they have no area."""
    return {"faces": [f for f in bm.faces if f.calc_area() <= threshold]}


def open_edges(bm):
    """Border edges used by only one face."""
    return {"edges": [e for e in bm.edges if len(e.link_faces) == 1]}


# --------------------------------------------------------------------------
# Overlap helpers (2D triangles, grid broad phase + SAT narrow phase)
# --------------------------------------------------------------------------

def _signed_area_2d(pts):
    a = 0.0
    n = len(pts)
    for i in range(n):
        x1, y1 = pts[i]
        x2, y2 = pts[(i + 1) % n]
        a += x1 * y2 - x2 * y1
    return a * 0.5


def _tri_overlap(a, b, eps):
    """True when two 2D triangles overlap by more than eps. Touching is not overlap."""
    for tri in (a, b):
        for i in range(3):
            p, q = tri[i], tri[(i + 1) % 3]
            nx, ny = q[1] - p[1], p[0] - q[0]
            length = math.hypot(nx, ny)
            if length == 0.0:
                return False
            nx /= length
            ny /= length
            pa = [nx * x + ny * y for x, y in a]
            pb = [nx * x + ny * y for x, y in b]
            if max(pa) <= min(pb) + eps or max(pb) <= min(pa) + eps:
                return False
    return True


FEW = 24          # up to this many triangles, comparing them all in Python is the fastest
PAIRS = 50000     # compared at once
NO_AREA = 1e-14


def _overlapping(tris, eps, counts=None):
    """Indices of 2D triangles that overlap at least one other triangle by more than eps.
    A triangle without an area, or with a corner that is no number, overlaps nothing.
    counts, if given, is asked whether an overlap of two of them counts, by their indices."""
    if len(tris) <= FEW:
        return _overlapping_few(tris, eps, counts)
    pts = np.asarray(tris, dtype=np.float64).reshape(-1, 3, 2)
    side = np.roll(pts, -1, axis=1) - pts
    length = np.hypot(side[..., 0], side[..., 1])
    area = 0.5 * np.abs(side[:, 0, 0] * side[:, 1, 1] - side[:, 0, 1] * side[:, 1, 0])
    keep = np.flatnonzero((np.isfinite(length) & (length > 0)).all(axis=1) & (area > NO_AREA))
    pts, side, length = pts[keep], side[keep], length[keep]
    n = len(pts)
    if n < 2:
        return set()
    lo, hi = pts.min(axis=1), pts.max(axis=1)
    normal = np.stack((side[..., 1], -side[..., 0]), axis=2) / length[..., None]
    along = np.einsum("nek,nvk->nev", normal, pts)      # each corner on each edge's normal
    own_lo, own_hi = along.min(axis=2), along.max(axis=2)
    hit = np.zeros(n, dtype=bool)

    def compare(a, b):
        """Mark the pairs that overlap: no line along an edge has them on two sides."""
        near = ((hi[a] > lo[b] + eps) & (hi[b] > lo[a] + eps)).all(axis=1)
        a, b = a[near], b[near]
        for _ in range(2):
            along = np.einsum("nek,nvk->nev", normal[a], pts[b])
            both = ((own_hi[a] > along.min(axis=2) + eps)
                    & (along.max(axis=2) > own_lo[a] + eps)).all(axis=1)
            a, b = b[both], a[both]
        if counts is None:
            hit[a] = hit[b] = True
            return
        for i, j in zip(a.tolist(), b.tolist()):
            if not (hit[i] and hit[j]) and counts(keep[i], keep[j]):
                hit[i] = hit[j] = True

    # Put every triangle in the cells of a grid it touches, so only cell mates are compared.
    cell = max(2.0 * (hi - lo).max(axis=1).mean(), 1e-9)
    first = np.floor(lo / cell).astype(np.int64)
    span = np.floor(hi / cell).astype(np.int64) - first + 1
    large = (span > 33).any(axis=1)
    small = np.flatnonzero(~large)
    count = span[small].prod(axis=1)
    tri = np.repeat(small, count)
    nth = np.arange(len(tri)) - np.repeat(np.cumsum(count) - count, count)
    wide = span[tri, 0]
    at = first[tri] + np.stack((nth % wide, nth // wide), axis=1)
    at -= at.min(axis=0, initial=0)
    key = at[:, 0] * (at[:, 1].max(initial=0) + 1) + at[:, 1]
    middle = np.round((lo + hi) / cell * 8)     # parts that lie on each other come together
    order = np.lexsort((middle[tri, 1], middle[tri, 0], key))
    tri, key = np.append(tri[order], 0), np.append(key[order], -1)      # -1: past either end

    # Compare each one with the next in its cell, then with the one after that, and so on, until
    # it overlaps something. So UVs that are fully stacked take a few rounds, not n * n.
    left, step = np.arange(len(key) - 1), 1
    while len(left):
        steps = np.arange(step, step + max(1, min(step, PAIRS // len(left))))
        me = np.repeat(left[:, None], len(steps), axis=1)
        ahead = np.minimum(me + steps, len(key) - 1)
        behind = np.maximum(me - steps, -1)
        next_, last = key[ahead] == key[me], key[behind] == key[me]
        back = last & hit[tri[behind]]      # one that isn't marked yet looks ahead itself
        compare(tri[np.concatenate((me[next_], me[back]))],
                tri[np.concatenate((ahead[next_], behind[back]))])
        left = left[(next_ | last)[:, -1] & ~hit[tri[left]]]
        step += len(steps)
    for i in np.flatnonzero(large):
        others = np.flatnonzero(~hit) if hit[i] else np.arange(n)
        others = others[others != i]
        compare(np.full(len(others), i), others)
    return set(keep[hit].tolist())


def _overlapping_few(tris, eps, counts):
    fine = [(i, t) for i, t in enumerate(tris) if NO_AREA < abs(_signed_area_2d(t)) < math.inf]
    out = set()
    for x, (i, a) in enumerate(fine):       # x: how many come before it
        for j, b in fine[:x]:
            if ((i not in out or j not in out) and _tri_overlap(a, b, eps)
                    and (counts is None or counts(i, j))):
                out.update((i, j))
    return out


def _loop_tris(bm):
    return bm.calc_loop_triangles()


def uv_flipped(bm, eps=1e-12):
    """Faces whose UVs are mirrored (wound the opposite way to the face)."""
    uv = bm.loops.layers.uv.active
    if uv is None:
        return {}
    return {"faces": [f for f in bm.faces
                      if _signed_area_2d([tuple(l[uv].uv) for l in f.loops]) < -eps]}


def _uv_split(e, uv):
    """True when the UVs on the two sides of an edge don't meet (a UV seam)."""
    a, b = e.link_loops[0], e.link_loops[1]
    # a runs a.vert -> next; b runs the other way unless the winding is inconsistent
    if a.vert == b.vert:
        pairs = ((a, b), (a.link_loop_next, b.link_loop_next))
    else:
        pairs = ((a, b.link_loop_next), (a.link_loop_next, b))
    return any((x[uv].uv - y[uv].uv).length > 1e-5 for x, y in pairs)


HARD_DOT = 0.999   # normals closer than about 2.5 degrees count as one smooth normal


def hard_edges_without_uv_seam(bm, hard=None):
    """Hard (split-normal) edges where the UVs aren't split. A normal map bake needs a UV
    seam on every hard edge, or the hard edge shows up as a visible line.
    hard: edge indices that are hard (from custom split normals). Without it, an edge is
    hard when it's marked sharp, or when a flat shaded face meets one at another angle."""
    uv = bm.loops.layers.uv.active
    if uv is None:
        return {}
    if hard is not None and len(hard) and max(hard) >= len(bm.edges):
        hard = None  # stale (topology changed since the normals were read)
    if hard is not None:
        bm.edges.ensure_lookup_table()
        edges = [bm.edges[i] for i in hard]
    else:
        edges = [e for e in bm.edges if len(e.link_faces) == 2 and
                 (not e.smooth or not all(f.smooth for f in e.link_faces)
                  and e.link_faces[0].normal.dot(e.link_faces[1].normal) < HARD_DOT)]
    return {"edges": [e for e in edges if len(e.link_loops) == 2 and not _uv_split(e, uv)]}


def uv_overlap(bm, eps=1e-7):
    """Faces whose UVs overlap other UV faces with the same material on the active UV map.
    Each material is its own texture set, so overlaps across materials don't count."""
    uv = bm.loops.layers.uv.active
    if uv is None:
        return {}
    tris = _loop_tris(bm)
    pts = np.array([l[uv].uv[:] for lt in tris for l in lt]).reshape(-1, 3, 2)
    material = np.array([lt[0].face.material_index for lt in tris])
    out = {}
    for index in np.unique(material):
        group = np.flatnonzero(material == index)
        for i in sorted(_overlapping(pts[group], eps)):
            out[tris[group[i]][0].face] = None
    return {"faces": list(out)}


def _clip_area(a, b):
    """Area of the overlap of two 2D triangles (Sutherland-Hodgman)."""
    def ccw(t):
        return list(t) if _signed_area_2d(t) > 0 else list(t)[::-1]

    def inside(p, u, v):
        return (v[0] - u[0]) * (p[1] - u[1]) - (v[1] - u[1]) * (p[0] - u[0]) >= 0

    def cross(p1, p2, u, v):
        dc = (u[0] - v[0], u[1] - v[1])
        dp = (p1[0] - p2[0], p1[1] - p2[1])
        n1 = u[0] * v[1] - u[1] * v[0]
        n2 = p1[0] * p2[1] - p1[1] * p2[0]
        d = dc[0] * dp[1] - dc[1] * dp[0]
        if abs(d) < 1e-30:
            return p2
        return ((n1 * dp[0] - n2 * dc[0]) / d, (n1 * dp[1] - n2 * dc[1]) / d)

    out, clipper = ccw(a), ccw(b)
    for i in range(3):
        u, v = clipper[i], clipper[(i + 1) % 3]
        src, out = out, []
        if not src:
            break
        prev = src[-1]
        for cur in src:
            if inside(cur, u, v):
                if not inside(prev, u, v):
                    out.append(cross(prev, cur, u, v))
                out.append(cur)
            elif inside(prev, u, v):
                out.append(cross(prev, cur, u, v))
            prev = cur
    return abs(_signed_area_2d(out)) if len(out) >= 3 else 0.0


def overlapping_faces(bm, tol=1e-4, min_share=0.01):
    """Faces stacked on top of each other in the same plane, no further apart than tol.

    Counts two faces facing the same way (they z-fight), or a face folded back over a
    neighbour it shares a vert with. Two separate surfaces pressed back to back (a bolt
    head sitting on a plate) face opposite ways, can't z-fight, and aren't counted.
    Overlaps under min_share of the smaller triangle are grazes and don't count either.
    """
    bm.verts.index_update()
    bm.faces.index_update()
    tris = _loop_tris(bm)
    if len(tris) < 2:
        return {}
    co = np.array([v.co[:] for v in bm.verts])
    pts = co[np.array([l.vert.index for lt in tris for l in lt]).reshape(-1, 3)]
    face = np.array([lt[0].face.index for lt in tris])
    with np.errstate(invalid="ignore", over="ignore"):      # verts whose coordinates are no numbers
        normal = np.cross(pts[:, 1] - pts[:, 0], pts[:, 2] - pts[:, 0])
        area = 0.5 * np.linalg.norm(normal, axis=1)
        good = np.flatnonzero((area > 5e-13) & (area < np.inf))
    if len(good) < 2:
        return {}
    pts, face, area = pts[good], face[good], area[good]
    normal = normal[good] / (2.0 * area[:, None])

    # One plane has one direction, whichever way its faces look: its first number that isn't about 0 is positive.
    first = np.argmax(np.abs(normal) > 0.01, axis=1)
    looks = np.sign(normal[np.arange(len(normal)), first])
    along = normal * looks[:, None]
    height = np.einsum("ij,ij->i", along, pts[:, 0])
    way = np.round(along * 200.0).astype(np.int64)
    order = np.lexsort((height, way[:, 2], way[:, 1], way[:, 0]))
    apart = (np.diff(way[order], axis=0) != 0).any(axis=1) | (np.diff(height[order]) > tol)
    start = np.concatenate(([0], np.flatnonzero(apart) + 1))
    end = np.append(start[1:], len(order))
    several = np.minimum.reduceat(face[order], start) != np.maximum.reduceat(face[order], start)

    bm.faces.ensure_lookup_table()
    hit = set()
    for s, e in zip(start[several].tolist(), end[several].tolist()):
        plane = order[s:e]
        across = [(1, 2), (0, 2), (0, 1)][np.argmax(np.abs(along[plane[0]]))]
        corners, up, side = pts[plane].tolist(), normal[plane].tolist(), looks[plane].tolist()
        size, faces = area[plane].tolist(), [bm.faces[i] for i in face[plane].tolist()]
        flat = [[(c[across[0]], c[across[1]]) for c in tri] for tri in corners]

        def counts(i, j):
            f, g = faces[i], faces[j]
            if f == g or side[i] != side[j] and not set(f.verts) & set(g.verts):
                return False        # back to back: separate surfaces touching
            large, small = (j, i) if size[i] < size[j] else (i, j)
            (x, y, z), (a, b, c) = corners[large][0], up[large]
            if any(abs((p[0] - x) * a + (p[1] - y) * b + (p[2] - z) * c) > tol for p in corners[small]):
                return False        # one above the other
            least = min(abs(_signed_area_2d(flat[i])), abs(_signed_area_2d(flat[j])))
            return _clip_area(flat[i], flat[j]) >= least * min_share

        hit.update(faces[i] for i in _overlapping(flat, tol * 0.1, counts))
    return {"faces": sorted(hit, key=lambda f: f.index)}


SAME_PLACE = 0.1   # share of the tolerance: verts this close are in one place, edge or not


def overlapping_verts(bm, tol=1e-4):
    """Verts sitting on top of each other without being merged. Verts joined by very short edges,
    like the rows of a thin bevel, are real detail, unless the edge has next to no length."""
    verts = [v for v in bm.verts if v.co.length_squared < math.inf]      # False when a number is broken
    if len(verts) < 2:
        return {}
    kd = kdtree.KDTree(len(verts))
    for i, v in enumerate(verts):
        kd.insert(v.co, i)
    kd.balance()
    hit = []
    for v in verts:
        _itself, (_co, _i, dist) = kd.find_n(v.co, 2)       # the nearest other one
        if dist > tol:
            continue
        if dist > tol * SAME_PLACE:
            # leave out v itself and what its short edges lead to
            near = {verts[j] for _co, j, _dist in kd.find_range(v.co, tol)} - {v}
            todo = [v]
            while todo:
                at = todo.pop()
                for e in at.link_edges:
                    w = e.other_vert(at)
                    if w in near:
                        near.remove(w)
                        todo.append(w)
            if not near:
                continue
        hit.append(v)
    return {"verts": hit}


def tverts(bm, tol=1e-4, angle_eps=0.01):
    """T-verts.

    1. A vert that makes a straight (180 degree) corner in a face, so it sits
       in the middle of a side. The face is really a triangle or n-gon.
    2. A border vert touching another border edge it isn't connected to
       (a T-junction crack), further than tol from the edge's ends.
    """
    found = dict.fromkeys(_straight_corners(bm, angle_eps))
    border = [e for e in bm.edges if len(e.link_faces) == 1 and 1e-9 < e.calc_length() < math.inf]
    if border:
        # The tree takes no edges, so each one goes in as a triangle that has its end twice.
        tree = BVHTree.FromPolygons([v.co for e in border for v in (*e.verts, e.verts[1])],
                                    [(i, i + 1, i + 2) for i in range(0, 3 * len(border), 3)],
                                    all_triangles=True)
        for v in dict.fromkeys(v for e in border for v in e.verts):
            if v in found:
                continue
            for _co, _normal, i, _dist in tree.find_nearest_range(v.co, tol):
                a, b = border[i].verts
                along = b.co - a.co
                length = along.length
                if v not in (a, b) and tol < (v.co - a.co).dot(along) / length < length - tol:
                    found[v] = None
                    break
    return {"verts": list(found)}


def _straight_corners(bm, angle_eps):
    """Verts that have a corner of 180 degrees in a face, give or take angle_eps."""
    verts = list(bm.verts)
    bm.verts.index_update()
    size = np.array([len(f.verts) for f in bm.faces], dtype=np.int64)
    if not len(size):
        return []
    co = np.array([v.co[:] for v in verts])
    corner = np.array([v.index for f in bm.faces for v in f.verts])
    end = np.cumsum(size)
    start = end - size
    before, after = np.arange(-1, len(corner) - 1), np.arange(1, len(corner) + 1)
    before[start], after[end - 1] = end - 1, start
    with np.errstate(invalid="ignore"):         # coordinates that are no numbers
        to = co[corner] - co[corner[before]]
        on = co[corner[after]] - co[corner]
        long = np.linalg.norm(to, axis=1), np.linalg.norm(on, axis=1)
        straight = (np.einsum("ij,ij->i", to, on) > math.cos(angle_eps) * long[0] * long[1])
        straight &= (long[0] > 1e-9) & (long[1] > 1e-9)
    return [verts[i] for i in np.unique(corner[straight])]


def mesh_scale(obj):
    """How much bigger the mesh is in the scene than in its own numbers: 0.01 for an import
    in centimetres. The largest axis counts."""
    return max(abs(s) for s in obj.matrix_world.to_scale()) or 1.0


def scaled_tolerance(bm, tol, ratio=1e-4):
    """The overlap tolerance, shrunk on small meshes: 0.1 mm is real detail on a 5 mm bolt."""
    if not bm.verts:
        return tol
    lo = [float("inf")] * 3
    hi = [float("-inf")] * 3
    for v in bm.verts:
        c = v.co
        for i in range(3):
            if c[i] < lo[i]:
                lo[i] = c[i]
            if c[i] > hi[i]:
                hi[i] = c[i]
    diag = math.sqrt(sum((hi[i] - lo[i]) ** 2 for i in range(3)))
    return min(tol, diag * ratio) if diag > 0 else tol


def count(found):
    return sum(len(v) for v in found.values())
