"""Mesh builders for stone towers and wall runs."""

import math
import random

import bpy

from .common import TOWER_TAU, TOWER_TILE_W
from .styles import TOWER_ROWS, TOWER_ROW_H, _cyl_point


class _TowerMesh:
    """Shared-vertex polygon soup with per-loop UVs, per-face material and
    smooth flag. `poly` orients each face so its normal points `toward`
    (a world direction), which makes winding correct by construction --
    the same outward-normal guarantee tests/blender_headless_test.py checks
    for the other builders."""

    def __init__(self):
        self.verts, self.index = [], {}
        self.faces, self.uvs, self.mats, self.smooth = [], [], [], []

    def _vid(self, group, p):
        key = (group, round(p[0], 4), round(p[1], 4), round(p[2], 4))
        i = self.index.get(key)
        if i is None:
            i = len(self.verts)
            self.verts.append(tuple(p))
            self.index[key] = i
        return i

    def poly(self, group, pts, uvs, toward, mat=0, smooth=False):
        nx = ny = nz = 0.0
        n_pts = len(pts)
        for i in range(n_pts):
            a, b = pts[i], pts[(i + 1) % n_pts]
            nx += (a[1] - b[1]) * (a[2] + b[2])
            ny += (a[2] - b[2]) * (a[0] + b[0])
            nz += (a[0] - b[0]) * (a[1] + b[1])
        if nx * nx + ny * ny + nz * nz < 1e-18:
            return
        if nx * toward[0] + ny * toward[1] + nz * toward[2] < 0:
            pts, uvs = pts[::-1], uvs[::-1]
        ids = [self._vid(group, p) for p in pts]
        if len(set(ids)) < 3:
            return
        self.faces.append(ids)
        self.uvs.append(uvs)
        self.mats.append(mat)
        self.smooth.append(smooth)

    def append(self, other, rot=0.0, sx=1.0, sy=1.0, offset=(0.0, 0.0, 0.0), mat_map=None):
        """Appends another soup, rotated about Z by rot, then stretched by
        (sx, sy) along X/Y (an ellipse from a circle), then moved. Both
        operations have a positive determinant, so outward-facing winding
        survives."""
        base = len(self.verts)
        c, s_ = math.cos(rot), math.sin(rot)
        for x, y, z in other.verts:
            xr, yr = x * c - y * s_, x * s_ + y * c
            self.verts.append((xr * sx + offset[0], yr * sy + offset[1], z + offset[2]))
        for ids in other.faces:
            self.faces.append([i + base for i in ids])
        self.uvs.extend(other.uvs)
        self.mats.extend([mat_map.get(m, m) for m in other.mats] if mat_map else other.mats)
        self.smooth.extend(other.smooth)

    def to_mesh(self, name):
        mesh = bpy.data.meshes.new(name + "_Mesh")
        mesh.from_pydata(self.verts, [], self.faces)
        mesh.update()
        uv_layer = mesh.uv_layers.new(name="UVMap")
        li = 0
        for poly, uvs, mat, sm in zip(mesh.polygons, self.uvs, self.mats, self.smooth):
            poly.material_index = mat
            poly.use_smooth = sm
            for uv in uvs:
                uv_layer.data[li].uv = uv
                li += 1
        return mesh


class _WallRunBuilder:
    """A straight masonry wall run -- the flat sibling of _TowerBuilder, same
    ideas: smooth brick-textured outer/inner skins, real openings (arch,
    pointed, flat, gap) with reveals and dressed-stone frames, dressed
    plinth, battlements or a ruined stepped top, proud stones and rubble.
    Local frame: x along the run (0..length), outer face at y = -thickness/2,
    inner face at y = +thickness/2, z up. Material slots: 0 brick, 1 stone."""

    def __init__(self, length, height, thickness, battlements=True, seed=1, stones=None,
                 ruin=0.0, plinth=True, rubble=True, end_caps=False):
        self.L, self.H, self.t = length, height, thickness
        self.ruin = max(0.0, min(1.0, ruin))
        self.battle = battlements and self.ruin <= 0.0
        self.Hs = height - (1.0 if self.battle else 0.0)
        self.plinth, self.rubble, self.end_caps = plinth, rubble, end_caps
        self.stones = stones
        self.tile_w, self.tile_h = TOWER_TILE_W, TOWER_ROWS * TOWER_ROW_H
        self.rng = random.Random(seed)
        nr = random.Random(seed * 131 + 11)
        n = max(4, int(length / 0.9) + 2)
        self._lat1 = [nr.random() for _ in range(n)]
        self._lat2 = [nr.random() for _ in range(max(3, n // 3))]
        self._notches = [(nr.uniform(0.0, length), nr.uniform(0.5, 1.6)) for _ in range(1 + int(self.ruin * 3))]
        self._notch_depth = [nr.uniform(0.55, 1.0) for _ in self._notches]
        self.mb = _TowerMesh()
        self.openings = []
        self.columns = []

    # -- openings
    def add_opening(self, xc, width, sill, height, kind='arch'):
        x0, x1 = xc - width / 2.0, xc + width / 2.0
        if x0 < 0.25 or x1 > self.L - 0.25 or width < 0.15:
            return False
        rise = 0.0
        if kind == 'arch':
            spring = sill + max(height - width / 2.0, 0.2)
            apex = spring + width / 2.0
            rise = width / 2.0
        elif kind == 'pointed':
            rise = min(width * 0.85, max(height - 0.4, 0.3))
            spring = sill + height - rise
            apex = sill + height
        elif kind == 'gap':
            spring = apex = self.Hs
        else:
            spring = apex = sill + height
        if kind != 'gap' and apex + 0.4 > self.Hs:
            return False
        for o in self.openings:
            if (x0 < o['x1'] + 0.6 and o['x0'] < x1 + 0.6) and sill < o['apex'] + 0.4 and o['sill'] < apex + 0.4:
                return False
        self.openings.append(dict(xc=xc, w=width, sill=sill, spring=spring, apex=apex, kind=kind, rise=rise, x0=x0, x1=x1))
        return True

    # -- ruin profile
    @staticmethod
    def _lat(vals, x, span):
        n = len(vals)
        u = max(0.0, min(span, x)) / max(span, 1e-6) * (n - 1)
        i = min(int(u), n - 2)
        f = (1.0 - math.cos((u - i) * math.pi)) / 2.0
        return vals[i] * (1.0 - f) + vals[i + 1] * f

    def _ruin_top(self, x):
        if self.ruin <= 0.0:
            return self.Hs
        v = 0.65 * self._lat(self._lat1, x, self.L) + 0.35 * self._lat(self._lat2, x, self.L)
        top = self.Hs * (1.0 - self.ruin * (0.12 + 0.88 * v))
        for (c, half), depth in zip(self._notches, self._notch_depth):
            d = abs(x - c)
            if d < half:
                top *= 1.0 - self.ruin * depth * (1.0 - d / half) ** 0.6
        return max(0.5, min(self.Hs, math.floor(top / TOWER_ROW_H) * TOWER_ROW_H))

    def _build_columns(self):
        colw = 0.35 if self.ruin > 0.0 else 0.5
        if self.ruin > 0.0:
            self.openings = [o for o in self.openings if o['sill'] < self._ruin_top(o['xc']) - 0.3]
        cuts = {0.0, self.L}
        for o in self.openings:
            cuts.update((o['x0'], o['x1']))
        cuts = sorted(cuts)
        cols = []
        for a, b in zip(cuts[:-1], cuts[1:]):
            ops = sorted((o for o in self.openings if o['x0'] - 1e-6 <= a and b <= o['x1'] + 1e-6), key=lambda o: o['sill'])
            if ops:
                k = max(8 if o['kind'] == 'pointed' else 6 if o['kind'] == 'arch' else 1 for o in ops)
            else:
                k = max(1, round((b - a) / colw))
            for i in range(k):
                cols.append(dict(x0=a + (b - a) * i / k, x1=a + (b - a) * (i + 1) / k, ops=ops, gap=None, top=self.Hs))
        if self.ruin > 0.0:
            for c in cols:
                c['top'] = self._ruin_top((c['x0'] + c['x1']) / 2.0)
                need = max((o['apex'] + 0.4 for o in c['ops'] if o['kind'] != 'gap'), default=0.0)
                if need <= self.Hs:
                    c['top'] = max(c['top'], need)
            for o in self.openings:
                if o['kind'] != 'gap' and o['apex'] + 0.4 > self._ruin_top(o['xc']):
                    o['kind'] = 'gap'
        for c in cols:
            gaps = [o for o in c['ops'] if o['kind'] == 'gap']
            c['gap'] = max(gaps, key=lambda o: o['sill']) if gaps else None
        for o in self.openings:
            if o['kind'] != 'gap' or self.ruin <= 0.0:
                continue
            idx = [i for i, c in enumerate(cols) if o in c['ops']]
            left = cols[idx[0] - 1] if idx[0] > 0 else None
            right = cols[idx[-1] + 1] if idx[-1] + 1 < len(cols) else None
            h = min(c['top'] for c in (left, right) if c is not None) if (left or right) else self.Hs
            o['spring'] = o['apex'] = max(o['sill'] + 0.1, min(h, self.Hs))
        self.columns = cols

    def _standing_top(self, x):
        for c in self.columns:
            if c['x0'] - 1e-9 <= x <= c['x1'] + 1e-9:
                return c['gap']['sill'] if c['gap'] is not None else c['top']
        return 0.0

    # -- geometry
    def _uv(self, x, z):
        return (x / self.tile_w, z / self.tile_h)

    def _skin(self, outer):
        y = -self.t / 2.0 if outer else self.t / 2.0
        ny = -1.0 if outer else 1.0

        def face(xz):
            pts = [(x, y, z) for x, z in xz]
            self.mb.poly('out' if outer else 'in', pts, [self._uv(x, z) for x, z in xz], (0.0, ny, 0.0), 0, False)

        for c in self.columns:
            a, b, top_c = c['x0'], c['x1'], c['top']
            z = 0.0
            for op in c['ops']:
                if op['sill'] > z + 1e-6:
                    face([(a, z), (b, z), (b, op['sill']), (a, op['sill'])])
                if op['kind'] == 'gap':
                    z = None
                    break
                top = op['apex'] + (0.2 if op['kind'] in ('arch', 'pointed') else 0.0)
                if op['kind'] in ('arch', 'pointed'):
                    h0 = _TowerBuilder._arch_h(op, a - op['xc'])
                    h1 = _TowerBuilder._arch_h(op, b - op['xc'])
                    face([(a, h0), (b, h1), (b, top), (a, top)])
                z = top
            if z is not None and z < top_c - 1e-6:
                face([(a, z), (b, z), (b, top_c), (a, top_c)])

    def _quad(self, group, pts, toward, mat=0, uvs=None):
        self.mb.poly(group, pts, uvs or [self._uv(p[0], p[2]) for p in pts], toward, mat, False)

    def _reveals(self):
        hy = self.t / 2.0
        for o in self.openings:
            hole = (o['xc'], 0.0, (o['sill'] + o['spring']) / 2.0)

            def quad(pa, pb):
                pts = [(pa[0], -hy, pa[1]), (pb[0], -hy, pb[1]), (pb[0], hy, pb[1]), (pa[0], hy, pa[1])]
                c = tuple(sum(p[k] for p in pts) / 4.0 for k in range(3))
                uvs = [(pa[0] / self.tile_w, 0.0), (pb[0] / self.tile_w, 0.0), (pb[0] / self.tile_w, self.t / self.tile_h), (pa[0] / self.tile_w, self.t / self.tile_h)]
                self._quad('rev', pts, (hole[0] - c[0], hole[1] - c[1], hole[2] - c[2]), 0, uvs)

            for x in (o['x0'], o['x1']):
                quad((x, o['sill']), (x, o['spring']))
            if o['kind'] in ('arch', 'pointed'):
                curve = _TowerBuilder._arch_curve(o, 10)
                for k in range(len(curve) - 1):
                    quad((o['xc'] + curve[k][0], curve[k][1]), (o['xc'] + curve[k + 1][0], curve[k + 1][1]))
            elif o['kind'] != 'gap':
                quad((o['x0'], o['spring']), (o['x1'], o['spring']))
            quad((o['x0'], o['sill']), (o['x1'], o['sill']))

    def _block(self, x0, x1, y0, y1, z0, z1, mat=1):
        pts = [(x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0), (x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)]
        self._solid8(pts, mat)

    def _solid8(self, pts, mat=1):
        c = tuple(sum(p[k] for p in pts) / 8.0 for k in range(3))
        grp = 'b%d' % len(self.mb.faces)
        for f in ((0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)):
            fp = [pts[i] for i in f]
            fc = tuple(sum(p[k] for p in fp) / 4.0 for k in range(3))
            self.mb.poly(grp, fp, [self._uv(p[0] + p[1], p[2]) for p in fp], (fc[0] - c[0], fc[1] - c[1], fc[2] - c[2]), mat, False)

    def _frames(self):
        hy, proud = self.t / 2.0, 0.07
        for o in self.openings:
            if o['kind'] == 'gap':
                continue
            fw = 0.28 if o['kind'] in ('arch', 'pointed') else 0.2
            for side in (-1.0, 1.0):
                ya, yb = (side * (hy - 0.02), side * (hy + proud))
                ya, yb = sorted((ya, yb))
                z, i = o['sill'], 0
                while z < o['spring'] - 1e-4:
                    hh = min(0.36, o['spring'] - z)
                    ext = fw + (0.12 if i % 2 else 0.0)
                    self._block(o['x0'] - ext, o['x0'], ya, yb, z, z + hh)
                    self._block(o['x1'], o['x1'] + ext, ya, yb, z, z + hh)
                    z += hh
                    i += 1
                if o['kind'] in ('arch', 'pointed'):
                    curve = _TowerBuilder._arch_curve(o, 10)
                    for k in range(len(curve) - 1):
                        (xa, za, nxa, nza), (xb, zb, nxb, nzb) = curve[k], curve[k + 1]
                        wd = fw + (0.1 if k % 2 else 0.0)
                        xc = o['xc']
                        self._solid8([(xc + xa, ya, za), (xc + xb, ya, zb), (xc + xb + nxb * wd, ya, zb + nzb * wd), (xc + xa + nxa * wd, ya, za + nza * wd),
                                      (xc + xa, yb, za), (xc + xb, yb, zb), (xc + xb + nxb * wd, yb, zb + nzb * wd), (xc + xa + nxa * wd, yb, za + nza * wd)])
                else:
                    self._block(o['x0'] - fw, o['x1'] + fw, ya, yb, o['spring'], o['spring'] + 0.3)
                if o['sill'] > 0.2:
                    self._block(o['x0'] - fw - 0.05, o['x1'] + fw + 0.05, ya, yb + side * 0.06, o['sill'] - 0.14, o['sill'])

    def _plinth_and_battlements(self):
        hy = self.t / 2.0
        floor_doors = [o for o in self.openings if o['sill'] < 0.2]
        n = max(1, round(self.L / 0.6))
        if self.plinth:
            for k in range(n):
                a, b = self.L * k / n, self.L * (k + 1) / n
                if any(a < o['x1'] + 0.28 and b > o['x0'] - 0.28 for o in floor_doors):
                    continue
                self._block(a, b, -hy - 0.14, -hy + 0.02, 0.0, 0.45)
        if self.battle:
            pitch = 1.5
            m = max(1, int(self.L / pitch))
            # parapet on the outer half only; the rest of the wall top is a walkway
            pt = min(0.5, self.t * 0.45)
            for k in range(m):
                a = self.L * k / m
                w = self.L / m * 0.62
                self._block(a, a + w, -hy, -hy + pt, self.Hs, self.H)
            self._block(0.0, self.L, -hy - 0.12, -hy + 0.02, self.Hs - 0.16, self.Hs)

    def _caps_and_steps(self):
        hy = self.t / 2.0
        cols = self.columns
        for c in cols:
            if c['gap'] is not None:
                if c['gap']['sill'] <= 1e-6:
                    continue
                z = c['gap']['sill']
            else:
                z = c['top']
            a, b = c['x0'], c['x1']
            self._quad('cap', [(a, -hy, z), (b, -hy, z), (b, hy, z), (a, hy, z)], (0.0, 0.0, 1.0), 1,
                       [(a / self.tile_w, 0.0), (b / self.tile_w, 0.0), (b / self.tile_w, self.t / self.tile_h), (a / self.tile_w, self.t / self.tile_h)])
        for i in range(len(cols) - 1):
            ca, cb = cols[i], cols[i + 1]
            xb = cb['x0']
            ga, gb = ca['gap'] is not None, cb['gap'] is not None
            if ga and gb:
                continue
            if ga or gb:
                gap, other = (ca, cb) if ga else (cb, ca)
                lo, hi = gap['gap']['spring'], other['top']
                lower_is_cb = gb
            else:
                lo, hi = sorted((ca['top'], cb['top']))
                lower_is_cb = cb['top'] < ca['top']
            if hi - lo < 1e-4:
                continue
            pts = [(xb, -hy, lo), (xb, -hy, hi), (xb, hy, hi), (xb, hy, lo)]
            self._quad('step', pts, (1.0 if lower_is_cb else -1.0, 0.0, 0.0), 0,
                       [(0.0, lo / self.tile_h), (0.0, hi / self.tile_h), (self.t / self.tile_w, hi / self.tile_h), (self.t / self.tile_w, lo / self.tile_h)])
        caps = tuple(self.end_caps) if isinstance(self.end_caps, (tuple, list)) else (bool(self.end_caps),) * 2
        for (x, nx), cap in zip(((0.0, -1.0), (self.L, 1.0)), caps):
            if cap:
                c = cols[0] if x == 0.0 else cols[-1]
                top = c['gap']['spring'] if c['gap'] is not None else c['top']
                pts = [(x, -hy, 0.0), (x, -hy, top), (x, hy, top), (x, hy, 0.0)]
                self._quad('endc', pts, (nx, 0.0, 0.0), 0, [(0.0, 0.0), (0.0, top / self.tile_h), (self.t / self.tile_w, top / self.tile_h), (self.t / self.tile_w, 0.0)])

    def _stones(self, count):
        hy = self.t / 2.0
        for _ in range(count):
            x = self.rng.uniform(0.4, self.L - 0.4)
            z = self.rng.uniform(0.7, max(0.8, self.Hs - 0.6))
            wl, hh, pr = self.rng.uniform(0.45, 0.8), self.rng.uniform(0.2, 0.3), self.rng.uniform(0.025, 0.05)
            if x - wl / 2 < 0.05 or x + wl / 2 > self.L - 0.05:
                continue
            if any(abs(x - o['xc']) < o['w'] / 2 + 0.55 + wl / 2 and o['sill'] - 0.5 < z < o['apex'] + 0.55 for o in self.openings):
                continue
            if self.ruin > 0.0 and z + hh > min(self._standing_top(x + k * wl / 2) for k in (-1, 0, 1)) - 0.05:
                continue
            side = self.rng.choice((-1.0, 1.0))
            ya, yb = sorted((side * (hy - 0.02), side * (hy + pr)))
            self._block(x - wl / 2, x + wl / 2, ya, yb, z, z + hh)

    def _rubble(self):
        if self.ruin <= 0.0 or not self.rubble:
            return
        hy = self.t / 2.0
        for _ in range(int(self.ruin * self.L * 1.4)):
            x = self.rng.uniform(0.3, self.L - 0.3)
            if any(o['sill'] < 0.3 and abs(x - o['xc']) < o['w'] / 2 + 0.7 for o in self.openings):
                continue
            side = self.rng.choice((-1.0, 1.0))
            y = side * (hy + self.rng.uniform(0.3, 1.8))
            hx, hyy, h = self.rng.uniform(0.12, 0.3), self.rng.uniform(0.1, 0.22), self.rng.uniform(0.1, 0.25)
            yaw = self.rng.uniform(0.0, math.pi)
            c_, s_ = math.cos(yaw), math.sin(yaw)
            bot = [(x + lx * c_ - ly * s_, y + lx * s_ + ly * c_, 0.0) for lx, ly in ((-hx, -hyy), (hx, -hyy), (hx, hyy), (-hx, hyy))]
            pts = bot + [(px, py, h) for px, py, _ in bot]
            self._solid8_open(pts)

    def _solid8_open(self, pts):
        """Box resting on the ground: top and four sides only."""
        cen = tuple(sum(p[k] for p in pts) / 8.0 for k in range(3))
        grp = 'rub%d' % len(self.mb.faces)
        for f in ((4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)):
            fp = [pts[i] for i in f]
            fc = tuple(sum(p[k] for p in fp) / 4.0 for k in range(3))
            self.mb.poly(grp, fp, [self._uv(p[0] + p[1], p[2]) for p in fp], (fc[0] - cen[0], fc[1] - cen[1], fc[2] - cen[2]), 1, False)

    def geometry(self):
        self._build_columns()
        self._skin(True)
        self._skin(False)
        self._reveals()
        self._frames()
        self._plinth_and_battlements()
        if self.ruin > 0.0 or True:
            self._caps_and_steps()
        stones = self.stones if self.stones is not None else int(self.L * self.Hs * 0.35)
        self._stones(stones)
        self._rubble()
        return self.mb


class _TowerBuilder:
    """Builds one round tower. Openings are (angle, width, sill, height, kind)
    with kind 'arch' (round-headed, e.g. doors) or 'rect' (slit windows)."""

    DETAIL_STONES = {'LOW': 0, 'MEDIUM': 70, 'HIGH': 320}

    def __init__(self, radius, height, wall, battlements=True, detail='MEDIUM', seed=1,
                 interior=False, stair_width=1.0, stair_start_deg=0.0,
                 plinth=True, cap_top=False, brick_cols=None, stones=None, seam=0.0,
                 ruin=0.0, rubble_outside=True, floor_levels=None, stair_rail=True, lanterns=False):
        self.R, self.H, self.wall = radius, height, wall
        self.ruin = max(0.0, min(1.0, ruin))
        self.rubble_outside = rubble_outside
        self.stair_rail = stair_rail
        self.lanterns = lanterns
        self.lantern_points = []   # (z) of every lantern's flame, in the tower's own frame (on the axis)
        if self.ruin > 0.0:
            battlements = False  # nothing crenellated survives a ruin
        nr = random.Random(seed * 131 + 7)
        self._lat1 = [nr.random() for _ in range(48)]
        self._lat2 = [nr.random() for _ in range(12)]
        self._notches = [(nr.uniform(0, TOWER_TAU), nr.uniform(0.35, 1.1) / max(radius, 1.0), nr.uniform(0.55, 1.0))
                         for _ in range(1 + int(self.ruin * 3))]
        self.plinth = plinth
        self.cap_top = cap_top
        self.stones = stones            # None: from detail; else an explicit count
        self.seam = seam                # world param angle where the shell's angular sweep starts/ends
        self.interior = interior
        self.stair_w = stair_width
        # snapped to the 64-segment slab grid so the slab hole ends exactly where a stair arrives
        self.stair_a0 = (round(((math.radians(stair_start_deg) - seam) % TOWER_TAU) / (TOWER_TAU / 64.0))
                         * (TOWER_TAU / 64.0))
        self.tile_w, self.tile_h = TOWER_TILE_W, TOWER_ROWS * TOWER_ROW_H
        self.Ko = brick_cols or max(1, round(TOWER_TAU * radius / self.tile_w))
        self.Ki = max(1, round(self.Ko * (radius - wall) / radius))
        self.battle = battlements
        self.detail = detail
        self.rng = random.Random(seed)
        self.mb = _TowerMesh()
        self.Hs = height - (1.0 if battlements else 0.0)  # shell height (battlements sit on top)
        # Storeys are >= 3 m and divide the shell height exactly, so the top
        # storey's slab is the roof platform right behind the battlements.
        self.n_storeys = max(1, int(self.Hs // 3.0))
        self.sh = self.Hs / self.n_storeys
        # slab heights bottom to top; explicit floor_levels (e.g. a castle putting a floor exactly at
        # the wall-walk height) replace the even split
        if floor_levels:
            self.levels = [0.0] + sorted(floor_levels)
            self.n_storeys = len(self.levels) - 1
        else:
            self.levels = [k * self.sh for k in range(self.n_storeys + 1)]
        self.openings = []

    # -- mapping helpers
    def _u(self, a, K):
        return a / TOWER_TAU * K

    def _v(self, z):
        return z / self.tile_h

    def add_opening(self, deg, width, sill, height, kind='arch'):
        """deg is a WORLD angle; the shell sweep starts at self.seam, so convert."""
        ac = (math.radians(deg) - self.seam) % TOWER_TAU
        half = width / 2.0 / self.R
        # keep the whole opening inside (0, 2*pi): the shell is built as one angular sweep
        ac = min(max(ac, half + 0.02), TOWER_TAU - half - 0.02)
        return self._register_opening(ac, half, sill, height, kind)

    def add_opening_range(self, t0, t1, sill, height, kind='arch'):
        """Opening spanning the world parameter angles t0..t1 (t1 > t0); the
        shell's seam is rotated away by self.seam, so it must not straddle it."""
        half = (t1 - t0) / 2.0
        ac = ((t0 + t1) / 2.0 - self.seam) % TOWER_TAU
        if ac - half < 0.01 or ac + half > TOWER_TAU - 0.01:
            return False
        return self._register_opening(ac, half, sill, height, kind)

    @staticmethod
    def _curved(o):
        return o['kind'] in ('arch', 'pointed')

    def _register_opening(self, ac, half, sill, height, kind):
        width = 2.0 * half * self.R
        rise = 0.0
        if kind == 'arch':
            spring = sill + max(height - width / 2.0, 0.2)
            apex = spring + width / 2.0
            rise = width / 2.0
        elif kind == 'pointed':
            rise = min(width * 0.85, max(height - 0.4, 0.3))
            spring = sill + height - rise
            apex = sill + height
        elif kind == 'gap':
            # full-height opening with no frame or lintel: for walls too low to hold a real door
            spring = apex = self.Hs
        else:
            spring = sill + height
            apex = spring
        if (kind != 'gap' and apex + 0.4 > self.Hs) or width >= self.R * 1.9 or width < 0.15:
            return False
        for o in self.openings:  # no overlapping openings
            sep = abs(ac - o['ac']) * self.R
            if sep < (width + o['w']) / 2.0 + 0.6 and sill < o['apex'] + 0.4 and o['sill'] < apex + 0.4:
                return False
        self.openings.append(dict(ac=ac, w=width, sill=sill, spring=spring, apex=apex, kind=kind,
                                  rise=rise, a0=ac - half, a1=ac + half))
        return True

    def storey_of(self, z):
        """Index of the storey whose floor is at or below z."""
        k = 0
        for i in range(self.n_storeys):
            if self.levels[i] <= z + 1e-6:
                k = i
        return k

    def step_blocks_at(self, deg, width):
        """[(z_bottom, z_top), ...] of the spiral steps in front of a wall point at world angle deg, over the
        angular span of `width` metres. Empty without an interior. Mirrors _stairs (same step count, rise, start)."""
        if not self.interior:
            return []
        a = (math.radians(deg) - self.seam) % TOWER_TAU
        half = width / 2.0 / self.R + 0.03
        out = []
        for k in range(self.n_storeys):
            z_lo, z_hi = self.levels[k], self.levels[k + 1]
            h = z_hi - z_lo
            steps = max(12, round(h / 0.18))
            rise = h / steps
            lo = ((a - half - self.stair_a0) % TOWER_TAU) / TOWER_TAU * steps
            hi = lo + 2 * half / TOWER_TAU * steps
            for j in range(int(math.floor(lo)), int(math.floor(hi)) + 1):
                top = z_lo + ((j % steps) + 1) * rise
                out.append((top - 0.30, top))
        return out

    def add_window(self, deg, width, sill, height):
        """A slit window that keeps clear of the spiral steps: the sill is moved (up or down, nearest first, inside
        its storey) until no step block overlaps the opening plus a small margin; dropped when nothing fits."""
        blocks = self.step_blocks_at(deg, width)
        if not blocks:
            return self.add_opening(deg, width, sill, height, 'rect')
        k = self.storey_of(sill)
        z_min, z_max = self.levels[k] + 0.5, self.levels[k + 1] - 0.6
        for shift in [0.0] + [d * s_ for d in range(1, 30) for s_ in (0.1, -0.1)]:
            sl = sill + shift
            if sl < z_min or sl + height > z_max:
                continue
            if any(b0 < sl + height + 0.12 and sl - 0.12 < b1 for b0, b1 in blocks):
                continue
            return self.add_opening(deg, width, sl, height, 'rect')
        return False

    @staticmethod
    def _arch_h(o, s):
        if o['kind'] == 'arch':
            s = max(-o['w'] / 2.0, min(o['w'] / 2.0, s))
            return o['spring'] + math.sqrt(max(0.0, (o['w'] / 2.0) ** 2 - s * s))
        if o['kind'] == 'pointed':
            hs = o['w'] / 2.0
            c = (o['rise'] ** 2 - hs * hs) / (2.0 * hs)
            r = hs + c
            x = abs(max(-hs, min(hs, s))) + c
            return o['spring'] + math.sqrt(max(0.0, r * r - x * x))
        return o['spring']

    @staticmethod
    def _arch_curve(o, n=10):
        """Intrados of a curved opening as (s, z, nx, nz): points left spring
        -> apex -> right spring with the outward unit normal in the (s, z) plane."""
        hs = o['w'] / 2.0
        pts = []
        if o['kind'] == 'arch':
            for k in range(n + 1):
                t = math.pi * (1.0 - k / n)
                pts.append((hs * math.cos(t), o['spring'] + hs * math.sin(t), math.cos(t), math.sin(t)))
            return pts
        c = (o['rise'] ** 2 - hs * hs) / (2.0 * hs)
        r = hs + c
        phi_a = math.acos(max(-1.0, min(1.0, -c / r)))
        half_n = max(1, n // 2)
        left = []
        for k in range(half_n + 1):
            phi = math.pi + (phi_a - math.pi) * k / half_n
            left.append((c + r * math.cos(phi), o['spring'] + r * math.sin(phi), math.cos(phi), math.sin(phi)))
        right = [(-x, z, -nx, nz) for x, z, nx, nz in reversed(left[:-1])]
        return left + right

    # -- ruin profile: wall top height as a function of the world angle t
    @staticmethod
    def _lattice(vals, t):
        n = len(vals)
        u = (t % TOWER_TAU) / TOWER_TAU * n
        i = int(u) % n
        f = u - int(u)
        f = (1.0 - math.cos(f * math.pi)) / 2.0
        return vals[i] * (1.0 - f) + vals[(i + 1) % n] * f

    def _ruin_top(self, t):
        """Wall top at world angle t: smooth low-frequency noise plus a few deep
        notches (breaches), snapped down to whole brick courses so the broken
        edge steps like real masonry. Unruined walls return Hs."""
        if self.ruin <= 0.0:
            return self.Hs
        v = 0.65 * self._lattice(self._lat1, t) + 0.35 * self._lattice(self._lat2, t * 1.7)
        top = self.Hs * (1.0 - self.ruin * (0.12 + 0.88 * v))
        for c, half, depth in self._notches:
            d = abs(((t - c + math.pi) % TOWER_TAU) - math.pi)
            if d < half:
                top *= 1.0 - self.ruin * depth * (1.0 - d / half) ** 0.6
        top = math.floor(top / TOWER_ROW_H) * TOWER_ROW_H
        return max(0.5, min(self.Hs, top))

    def _standing_top(self, a):
        """Height of masonry actually standing at shell angle a (0 across a
        breach whose sill is the ground). Needs self.columns."""
        for c in self.columns:
            if c['a0'] - 1e-9 <= a % TOWER_TAU <= c['a1'] + 1e-9:
                if c['gap'] is not None:
                    return c['gap']['sill']
                return c['top']
        return 0.0

    def _build_columns(self):
        """Angular columns shared by both skins, caps and steps. Each is a dict
        with a0, a1, ops (every opening whose angular span contains it, lowest
        first -- stacked windows share columns), gap (the opening that has
        become a plain breach there, if any) and top."""
        colw = 0.35 if self.ruin > 0.0 else 0.5
        if self.ruin > 0.0:
            # an opening whose sill is above the broken wall top there simply fell with it
            self.openings = [o for o in self.openings if o['sill'] < self._ruin_top(o['ac'] + self.seam) - 0.3]
        hard = {0.0, TOWER_TAU}
        for o in self.openings:
            hard.update((o['a0'], o['a1']))
        hard = sorted(hard)
        cols = []
        for a0, a1 in zip(hard[:-1], hard[1:]):
            ops = sorted((o for o in self.openings if o['a0'] - 1e-6 <= a0 and a1 <= o['a1'] + 1e-6),
                         key=lambda o: o['sill'])
            k = 1
            if not ops:
                k = max(1, round((a1 - a0) * self.R / colw))
            else:
                k = max(8 if o['kind'] == 'pointed' else 6 if o['kind'] == 'arch' else 1 for o in ops)
            for i in range(k):
                cols.append(dict(a0=a0 + (a1 - a0) * i / k, a1=a0 + (a1 - a0) * (i + 1) / k,
                                 ops=ops, gap=None, top=self.Hs))
        if self.ruin > 0.0:
            for c in cols:
                mid = (c['a0'] + c['a1']) / 2.0 + self.seam
                c['top'] = self._ruin_top(mid)
                need = max((o['apex'] + 0.4 for o in c['ops'] if o['kind'] != 'gap'), default=0.0)
                c['top'] = max(c['top'], need) if need <= self.Hs else c['top']
            for o in self.openings:
                if o['kind'] != 'gap' and o['apex'] + 0.4 > self._ruin_top(o['ac'] + self.seam):
                    o['kind'] = 'gap'  # arch/lintel did not survive: becomes a breach
        for c in cols:
            gaps = [o for o in c['ops'] if o['kind'] == 'gap']
            c['gap'] = max(gaps, key=lambda o: o['sill']) if gaps else None
        n = len(cols)
        for o in self.openings:
            if o['kind'] != 'gap':
                continue
            idx = [i for i, c in enumerate(cols) if o in c['ops']]
            left, right = cols[(idx[0] - 1) % n], cols[(idx[-1] + 1) % n]
            if self.ruin > 0.0:
                h = min(left['top'], right['top'])
                o['spring'] = o['apex'] = max(o['sill'] + 0.1, min(h, self.Hs))
        self.columns = cols

    # -- smooth textured shell, outer or inner skin
    def _shell(self, outer):
        R = self.R if outer else self.R - self.wall
        K = self.Ko if outer else self.Ki
        group = 'out' if outer else 'in'

        def face(az):
            pts = [_cyl_point(a, R, z) for a, z in az]
            uvs = [(self._u(a, K), self._v(z)) for a, z in az]
            cx = sum(p[0] for p in pts) / len(pts)
            cy = sum(p[1] for p in pts) / len(pts)
            sgn = 1.0 if outer else -1.0
            self.mb.poly(group, pts, uvs, (cx * sgn, cy * sgn, 0.0), 0, True)

        for c in self.columns:
            a0, a1, top_c = c['a0'], c['a1'], c['top']
            z = 0.0
            for op in c['ops']:
                if op['sill'] > z + 1e-6:
                    face([(a0, z), (a1, z), (a1, op['sill']), (a0, op['sill'])])
                if op['kind'] == 'gap':
                    z = None  # everything above a breach is gone
                    break
                top = op['apex'] + (0.2 if self._curved(op) else 0.0)
                if self._curved(op):
                    h0 = self._arch_h(op, (a0 - op['ac']) * self.R)
                    h1 = self._arch_h(op, (a1 - op['ac']) * self.R)
                    face([(a0, h0), (a1, h1), (a1, top), (a0, top)])
                z = top
            if z is not None and z < top_c - 1e-6:
                face([(a0, z), (a1, z), (a1, top_c), (a0, top_c)])

    def _reveals(self):
        Ro, Ri = self.R, self.R - self.wall
        for o in self.openings:
            a0, a1 = o['a0'], o['a1']
            hole = _cyl_point(o['ac'], (Ro + Ri) / 2.0, (o['sill'] + o['spring']) / 2.0)

            def quad(pa, pb):
                pts = [_cyl_point(pa[0], Ro, pa[1]), _cyl_point(pb[0], Ro, pb[1]),
                       _cyl_point(pb[0], Ri, pb[1]), _cyl_point(pa[0], Ri, pa[1])]
                cx = sum(p[0] for p in pts) / 4.0
                cy = sum(p[1] for p in pts) / 4.0
                cz = sum(p[2] for p in pts) / 4.0
                uvs = [(self._u(pa[0], self.Ko), self._v(pa[1])), (self._u(pb[0], self.Ko), self._v(pb[1])),
                       (self._u(pb[0], self.Ko), self._v(pb[1]) + 0.2), (self._u(pa[0], self.Ko), self._v(pa[1]) + 0.2)]
                self.mb.poly('rev', pts, uvs, (hole[0] - cx, hole[1] - cy, hole[2] - cz), 0, False)

            for a in (a0, a1):
                quad((a, o['sill']), (a, o['spring']))
            if self._curved(o):
                prev = (a0, o['spring'])
                m = 8 if o['kind'] == 'pointed' else 6
                for i in range(1, m + 1):
                    a = a0 + (a1 - a0) * i / m
                    cur = (a, self._arch_h(o, (a - o['ac']) * self.R))
                    quad(prev, cur)
                    prev = cur
            elif o['kind'] != 'gap':
                quad((a0, o['spring']), (a1, o['spring']))
            quad((a0, o['sill']), (a1, o['sill']))

    # -- dressed-stone blocks
    def _solid(self, corners, mat=1):
        """corners: 8 (a, z, r): bottom four (CCW as seen from above) then top four."""
        pts = [_cyl_point(a, r, z) for a, z, r in corners]
        cx = sum(p[0] for p in pts) / 8.0
        cy = sum(p[1] for p in pts) / 8.0
        cz = sum(p[2] for p in pts) / 8.0
        group = 'b%d' % len(self.mb.faces)
        for f in ((0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)):
            fp = [pts[i] for i in f]
            fx = sum(p[0] for p in fp) / 4.0
            fy = sum(p[1] for p in fp) / 4.0
            fz = sum(p[2] for p in fp) / 4.0
            uvs = [(self._u(corners[i][0], self.Ko), self._v(corners[i][1])) for i in f]
            self.mb.poly(group, fp, uvs, (fx - cx, fy - cy, fz - cz), mat, False)

    def _wedge(self, a0, a1, r0, r1, z0, z1, mat=1):
        self._solid([(a0, z0, r0), (a1, z0, r0), (a1, z0, r1), (a0, z0, r1),
                     (a0, z1, r0), (a1, z1, r0), (a1, z1, r1), (a0, z1, r1)], mat)

    def _frames(self):
        Ro, proud = self.R, 0.06
        for o in self.openings:
            if o['kind'] == 'gap':
                continue
            fw = 0.26 if o['kind'] == 'arch' else 0.18
            ac, w = o['ac'], o['w']

            def blk(s0, s1, z0, z1, r1=Ro + proud):
                self._wedge(ac + s0 / Ro, ac + s1 / Ro, Ro - 0.02, r1, z0, z1)

            z, i = o['sill'], 0
            while z < o['spring'] - 1e-4:
                hh = min(0.34, o['spring'] - z)
                ext = fw + (0.12 if i % 2 else 0.0)
                blk(-w / 2 - ext, -w / 2, z, z + hh)
                blk(w / 2, w / 2 + ext, z, z + hh)
                z += hh
                i += 1
            if self._curved(o):
                curve = self._arch_curve(o, 10)
                r0, r1 = Ro - 0.02, Ro + proud
                for k in range(len(curve) - 1):
                    (xa, za, nxa, nza), (xb, zb, nxb, nzb) = curve[k], curve[k + 1]
                    wa = fw + (0.1 if k % 2 else 0.0)
                    xa2, za2 = xa + nxa * wa, za + nza * wa
                    xb2, zb2 = xb + nxb * wa, zb + nzb * wa
                    self._solid([(ac + xa / Ro, za, r0), (ac + xb / Ro, zb, r0), (ac + xb2 / Ro, zb2, r0), (ac + xa2 / Ro, za2, r0),
                                 (ac + xa / Ro, za, r1), (ac + xb / Ro, zb, r1), (ac + xb2 / Ro, zb2, r1), (ac + xa2 / Ro, za2, r1)])
            else:
                blk(-w / 2 - fw, w / 2 + fw, o['spring'], o['spring'] + 0.3)
            if o['sill'] > 0.2:  # a window sill stone; a floor-level doorway has no sill (it would sink below the floor)
                blk(-w / 2 - fw - 0.05, w / 2 + fw + 0.05, o['sill'] - 0.14, o['sill'], Ro + proud + 0.08)

    def _rings(self):
        Ro = self.R
        n = max(24, round(TOWER_TAU * Ro / 0.6))
        doors = [o for o in self.openings if o['sill'] < 0.2]
        for k in range(n):
            a0, a1 = TOWER_TAU * k / n, TOWER_TAU * (k + 1) / n
            am = (a0 + a1) / 2.0
            if any(abs(((am - o['ac'] + math.pi) % TOWER_TAU) - math.pi) < o['w'] / 2 / Ro + 0.28 for o in doors):
                continue
            if self.plinth:
                self._wedge(a0, a1, Ro - 0.02, Ro + 0.16, 0.0, 0.45)
            if self.battle:
                self._wedge(a0, a1, Ro - 0.02, Ro + 0.18, self.Hs - 0.16, self.Hs)

    def _battlements(self):
        if not self.battle:
            return
        Ro, Ri = self.R, self.R - self.wall
        n = max(6, round(TOWER_TAU * Ro / 1.5))
        for k in range(n):
            a0 = TOWER_TAU * k / n
            a1 = a0 + TOWER_TAU / n * 0.62
            self._wedge(a0, a1, Ri, Ro, self.Hs, self.H)
            self._wedge(a1, TOWER_TAU * (k + 1) / n, Ri, Ro, self.Hs - 0.001, self.Hs + 0.001)

    def _stones(self, count):
        Ro = self.R
        for _ in range(count):
            a = self.rng.uniform(0.0, TOWER_TAU)
            z = self.rng.uniform(0.7, max(0.8, self.Hs - 0.6))
            if any(abs(((a - o['ac'] + math.pi) % TOWER_TAU) - math.pi) * Ro < o['w'] / 2 + 0.55
                   and o['sill'] - 0.5 < z < o['apex'] + 0.55 for o in self.openings):
                continue
            wl, hh, pr = self.rng.uniform(0.45, 0.8), self.rng.uniform(0.2, 0.3), self.rng.uniform(0.025, 0.05)
            if self.ruin > 0.0 and z + hh > min(self._standing_top(a + k * wl / 2 / Ro) for k in (-1, 0, 1)) - 0.05:
                continue  # would float above the broken edge or across a breach
            self._wedge(a - wl / 2 / Ro, a + wl / 2 / Ro, Ro - 0.02, Ro + pr, z, z + hh)

    def _caps_and_steps(self):
        """Flat stone cap on every standing column plus the vertical end faces
        where neighbouring columns differ in height (ruined edge) or meet a
        breach. Used for ruins and for rooms with Cap Top."""
        Ro, Ri = self.R, self.R - self.wall
        cols = self.columns
        n = len(cols)
        for c in cols:
            if c['gap'] is not None:
                if c['gap']['sill'] > 1e-6:
                    z = c['gap']['sill']
                else:
                    continue
            else:
                z = c['top']
            a0, a1 = c['a0'], c['a1']
            pts = [_cyl_point(a0, Ro, z), _cyl_point(a1, Ro, z), _cyl_point(a1, Ri, z), _cyl_point(a0, Ri, z)]
            vi = self.wall / self.tile_h  # cap: u along the wall, v across its thickness
            self.mb.poly('cap', pts, [(self._u(a0, self.Ko), 0.0), (self._u(a1, self.Ko), 0.0), (self._u(a1, self.Ko), vi), (self._u(a0, self.Ko), vi)], (0.0, 0.0, 1.0), 1)
        for i in range(n):
            ca, cb = cols[i], cols[(i + 1) % n]
            b = cb['a0']  # boundary angle (0 for the seam join)
            ga = ca['gap'] is not None
            gb = cb['gap'] is not None
            if ga and gb:
                continue
            if ga or gb:
                gap, other = (ca, cb) if ga else (cb, ca)
                lo, hi = gap['gap']['spring'], other['top']
                lower_is_cb = gb  # the face looks into the breach
            else:
                lo, hi = sorted((ca['top'], cb['top']))
                lower_is_cb = cb['top'] < ca['top']
            if hi - lo < 1e-4:
                continue
            pts = [_cyl_point(b, Ro, lo), _cyl_point(b, Ro, hi), _cyl_point(b, Ri, hi), _cyl_point(b, Ri, lo)]
            direction = 1.0 if lower_is_cb else -1.0  # +tangent points toward the cb column
            ui = self.wall / self.tile_w * self.Ko / max(1.0, self.Ko)  # u across the wall's thickness
            u0 = self._u(b, self.Ko)
            self.mb.poly('step', pts, [(u0, self._v(lo)), (u0, self._v(hi)), (u0 + ui, self._v(hi)), (u0 + ui, self._v(lo))],
                         (-math.sin(b) * direction, math.cos(b) * direction, 0.0), 0)

    def _rubble(self):
        """Fallen blocks: yawed boxes scattered by the foot of the wall,
        keeping clear of floor-level openings."""
        if self.ruin <= 0.0:
            return
        n = int(self.ruin * TOWER_TAU * self.R * 1.2)
        inside_ok = not self.interior and not self.rubble_outside
        for _ in range(n):
            a = self.rng.uniform(0.0, TOWER_TAU)
            if self.rubble_outside:
                r = self.R + self.rng.uniform(0.35, 2.2)
            elif inside_ok:
                r = self.R - self.wall - self.rng.uniform(0.25, 0.9)
            else:
                continue
            if any(o['sill'] < 0.3 and abs(((a - o['ac'] + math.pi) % TOWER_TAU) - math.pi) * self.R < o['w'] / 2 + 0.7
                   for o in self.openings):
                continue
            hx, hy, h = self.rng.uniform(0.12, 0.3), self.rng.uniform(0.1, 0.22), self.rng.uniform(0.1, 0.25)
            yaw = self.rng.uniform(0.0, math.pi)
            cx, cy = r * math.cos(a), r * math.sin(a)
            c_, s_ = math.cos(yaw), math.sin(yaw)
            corners = [(-hx, -hy), (hx, -hy), (hx, hy), (-hx, hy)]
            bot = [(cx + lx * c_ - ly * s_, cy + lx * s_ + ly * c_, 0.0) for lx, ly in corners]
            top = [(x, y, h) for x, y, _ in bot]
            pts = bot + top
            cen = (cx, cy, h / 2.0)
            grp = 'rub%d' % len(self.mb.faces)
            for f in ((4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)):
                fp = [pts[i] for i in f]
                fc = tuple(sum(p[k] for p in fp) / 4.0 for k in range(3))
                uvs = [((p[0] + p[1]) / self.tile_w, p[2] / self.tile_h) for p in fp]
                self.mb.poly(grp, fp, uvs, (fc[0] - cen[0], fc[1] - cen[1], fc[2] - cen[2]), 1)

    def _ground(self):
        Ri = self.R - self.wall
        n = max(16, round(TOWER_TAU * Ri / 0.4))
        for k in range(n):
            a0, a1 = TOWER_TAU * k / n, TOWER_TAU * (k + 1) / n
            pts = [(0.0, 0.0, 0.0), _cyl_point(a0, Ri, 0.0), _cyl_point(a1, Ri, 0.0)]
            uvs = [(p[0] / self.tile_w, p[1] / self.tile_w) for p in pts]
            self.mb.poly('floor', pts, uvs, (0.0, 0.0, 1.0), 1, False)

    # -- interior: floor slabs + one full turn of spiral stairs per storey
    SLAB_T = 0.25
    SLAB_SEGS = 64

    def _slab(self, z, hole=None):
        """Floor/roof slab, top face at z. hole = (first_seg, last_seg) slab
        segments whose outer band (the stair lane) is left open, else solid
        to the wall. The inner disc is always solid."""
        Ri = self.R - self.wall + 0.02
        rb = max(0.3, self.R - self.wall - self.stair_w) if hole is not None else Ri
        n, t = self.SLAB_SEGS, self.SLAB_T
        grp = 'slab%d' % len(self.mb.faces)
        up, down = (0.0, 0.0, 1.0), (0.0, 0.0, -1.0)
        c = _cyl_point

        def uv(p):
            return (p[0] / self.tile_w, p[1] / self.tile_w)

        def in_hole(i):
            if hole is None:
                return False
            a, b = hole
            i %= n
            return (a <= i <= b) if a <= b else (i >= a or i <= b)

        for i in range(n):
            a0, a1 = TOWER_TAU * i / n, TOWER_TAU * (i + 1) / n
            for zz, nrm in ((z, up), (z - t, down)):
                pts = [(0.0, 0.0, zz), c(a0, rb, zz), c(a1, rb, zz)]
                self.mb.poly(grp, pts, [uv(p) for p in pts], nrm, 1)
            if in_hole(i):
                if self.stair_rail:
                    self._wedge(a0, a1, rb - 0.06, rb + 0.06, z, z + 0.9)  # balustrade round the stairwell opening
                am = (a0 + a1) / 2.0
                pts = [c(a0, rb, z), c(a1, rb, z), c(a1, rb, z - t), c(a0, rb, z - t)]
                self.mb.poly(grp, pts, [uv(p) for p in pts], (math.cos(am), math.sin(am), 0.0), 1)
                for nb, a_edge, sgn in ((i - 1, a0, 1.0), (i + 1, a1, -1.0)):
                    if not in_hole(nb):
                        # where the solid band begins; this face looks into the hole
                        pts = [c(a_edge, rb, z), c(a_edge, Ri, z), c(a_edge, Ri, z - t), c(a_edge, rb, z - t)]
                        self.mb.poly(grp, pts, [uv(p) for p in pts],
                                     (-math.sin(a_edge) * sgn, math.cos(a_edge) * sgn, 0.0), 1)
                continue
            if rb < Ri:
                for zz, nrm in ((z, up), (z - t, down)):
                    pts = [c(a0, rb, zz), c(a1, rb, zz), c(a1, Ri, zz), c(a0, Ri, zz)]
                    self.mb.poly(grp, pts, [uv(p) for p in pts], nrm, 1)

    def _stairs(self):
        r0 = max(0.3, self.R - self.wall - self.stair_w)
        r1 = self.R - self.wall + 0.02
        n = self.SLAB_SEGS
        seg = TOWER_TAU / n
        a0_seg = int(round(self.stair_a0 / seg)) % n
        tmin = min((c['top'] for c in self.columns if c['gap'] is None), default=self.Hs)
        for k in range(self.n_storeys):
            z_lo, z_hi = self.levels[k], self.levels[k + 1]
            if self.ruin > 0.0 and z_hi > tmin + 0.3:
                break  # floors above the lowest broken wall top have collapsed
            h = z_hi - z_lo
            steps = max(12, round(h / 0.18))
            rise = h / steps
            # the slab above is open over every step whose top is within 2.2 m of it
            j_hole = next(j for j in range(steps) if (j + 1) * rise > h - 2.2)
            hole_segs = max(1, int(math.ceil((steps - j_hole) / steps * n)))
            hole = ((a0_seg - hole_segs) % n, (a0_seg - 1) % n)
            self.stair_hole = hole
            for j in range(steps):
                a = self.stair_a0 + TOWER_TAU * j / steps
                b = self.stair_a0 + TOWER_TAU * (j + 1) / steps
                top = z_lo + (j + 1) * rise
                self._wedge(a, b, r0, r1, 0.0 if k == 0 and j < 2 else top - 0.30, top)
                if self.stair_rail:
                    # a stone balustrade along the open (inner) edge of the lane, 0.9 m above each tread
                    self._wedge(a, b, r0 - 0.06, r0 + 0.06, top, top + 0.9)
            self._slab(z_hi, hole)
            if self.lanterns:
                self._lantern(z_hi)

    def _lantern(self, z_ceiling):
        """A lantern on a thin chain under a floor slab, on the tower's axis (the one place the stair lane never
        reaches). Four wedge quadrants each for the chain and the lamp body."""
        z_lamp0 = z_ceiling - self.SLAB_T - 0.62
        for q in range(4):
            a0, a1 = q * math.pi / 2.0, (q + 1) * math.pi / 2.0
            self._wedge(a0, a1, 0.0, 0.025, z_lamp0 + 0.3, z_ceiling - self.SLAB_T)      # chain
            self._wedge(a0, a1, 0.0, 0.15, z_lamp0, z_lamp0 + 0.3)                        # lamp body
        self.lantern_points.append(z_lamp0 + 0.15)

    def geometry(self, ground=True):
        self._build_columns()
        self._shell(True)
        self._shell(False)
        self._reveals()
        if self.detail != 'LOW':
            self._frames()
        self._rings()
        self._battlements()
        if self.cap_top or self.ruin > 0.0:
            self._caps_and_steps()
        self._rubble()
        self._stones(self.stones if self.stones is not None else self.DETAIL_STONES.get(self.detail, 70))
        if ground:
            self._ground()
        if self.interior:
            self._stairs()
        return self.mb

    def build(self, name):
        self.geometry()
        return self.mb.to_mesh(name)
