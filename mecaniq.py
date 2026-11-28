#!/usr/bin/env python3
# Copyright (C) 2026 pablito10320
# SPDX-License-Identifier: GPL-3.0-or-later
"""Mecaniq v0.1.0 - a 2D physics sandbox in the spirit of Algodoo.

Draw shapes, hinge them, weld them, tie them with springs and chains, add
motors, thrusters, tracers and lasers, then press Space to run the physics.

Requires pygame-ce and pymunk (see requirements.txt).  Everything in this file
(code and artwork) is original; the icons are drawn procedurally.
"""
from __future__ import annotations

import colorsys
import json
import math
import os
import random
import sys
import time
from pathlib import Path

import pygame
import pymunk
from pygame import gfxdraw

# -----------------------------------------------------------------------------
# Constants
# -----------------------------------------------------------------------------
APP_NAME = "Mecaniq"
APP_VERSION = "0.1.0"

# World units are centimetres (1 m = 100 units).  Masses are in kg, densities in
# kg/m^2 (the world is 2D), gravity in m/s^2.
M = 100.0
G_EARTH = 9.82
DEFAULT_ZOOM = 0.5            # pixels per world unit  -> 50 px per metre
ZOOM_MIN, ZOOM_MAX = 0.03, 6.0
FIXED_DT = 1.0 / 120.0
PLANE_EXTENT = 60000.0        # half-size of the "infinite" plane polygon
LASER_RANGE = 250000.0
MAX_TRAIL = 2500
TRAIL_PRUNE_INTERVAL = 0.25
MAX_CHAIN_LINKS = 180
UNDO_LIMIT = 150

DATA_DIR = Path(os.environ.get("XDG_DATA_HOME") or (Path.home() / ".local" / "share")) / "mecaniq"
SCENES_DIR = DATA_DIR / "scenes"
QUICK_PATH = DATA_DIR / "last_scene.json"

# Shape filter bits.  Normal shapes only collide with other normal shapes;
# "ghost" shapes (Collide = off) collide with nothing but are still visible to
# lasers (queries use the default all-bits filter).
CAT_NORMAL, MASK_NORMAL = 0x1, 0x1
CAT_GHOST, MASK_GHOST = 0x2, 0x4

PALETTES = {
    "day":    {"name": "Day",    "top": (88, 150, 221),  "bottom": (207, 229, 247), "plane": (76, 126, 82)},
    "sunset": {"name": "Sunset", "top": (56, 68, 138),   "bottom": (248, 184, 130), "plane": (76, 126, 82)},
    "night":  {"name": "Night",  "top": (9, 15, 38),     "bottom": (48, 66, 114),   "plane": (76, 126, 82)},
    "paper":  {"name": "Paper",  "top": (248, 248, 246), "bottom": (229, 229, 226), "plane": (76, 126, 82)},
}

# name: (density kg/m^2, friction, bounciness)
MATERIALS = {
    "Default": (1.0, 0.50, 0.50),
    "Wood":    (0.6, 0.55, 0.30),
    "Rubber":  (1.1, 1.00, 0.85),
    "Ice":     (0.9, 0.03, 0.15),
    "Metal":   (7.8, 0.35, 0.20),
}
MATERIAL_ORDER = ["Default", "Wood", "Rubber", "Ice", "Metal"]

SWATCHES = [
    (232, 76, 76), (240, 140, 60), (246, 200, 66), (150, 205, 80),
    (70, 180, 110), (60, 190, 190), (70, 150, 230), (96, 100, 220),
    (160, 100, 220), (225, 100, 180), (240, 240, 240), (170, 176, 186),
    (110, 118, 130), (60, 66, 78), (30, 32, 38), (150, 106, 70),
]

UI = {
    # Dark graphite interface with neutral silver controls.
    "panel": (29, 29, 32), "panel2": (42, 42, 46), "border": (83, 83, 90),
    "text": (230, 230, 234), "muted": (157, 157, 164), "accent": (174, 178, 186),
    "accent_l": (65, 65, 71), "hover": (54, 54, 60), "disabled": (100, 100, 107),
    "sel": (215, 215, 220), "outline": (12, 12, 14), "good": (72, 184, 112),
    "bad": (220, 82, 82), "white": (247, 247, 249),
}

# -----------------------------------------------------------------------------
# Translations (English is the source language)
# -----------------------------------------------------------------------------
LANG = "en"
ES: dict = {}


def tr(text: str) -> str:
    return ES.get(text, text) if LANG == "es" else text


# -----------------------------------------------------------------------------
# Small helpers
# -----------------------------------------------------------------------------
def clamp(v, lo, hi):
    return lo if v < lo else hi if v > hi else v


def lerp(a, b, t):
    return a + (b - a) * t


def lerp_color(c1, c2, t):
    return (int(lerp(c1[0], c2[0], t)), int(lerp(c1[1], c2[1], t)), int(lerp(c1[2], c2[2], t)))


def darken(c, f):
    return (int(c[0] * f), int(c[1] * f), int(c[2] * f))


def hsv_to_rgb(h, s, v):
    r, g, b = colorsys.hsv_to_rgb(h % 1.0, clamp(s, 0, 1), clamp(v, 0, 1))
    return (int(r * 255), int(g * 255), int(b * 255))


def rgb_to_hsv(c):
    return colorsys.rgb_to_hsv(c[0] / 255.0, c[1] / 255.0, c[2] / 255.0)


def random_color():
    return hsv_to_rgb(random.random(), random.uniform(0.45, 0.8), random.uniform(0.82, 1.0))


def vlen(v):
    return math.hypot(v[0], v[1])


def vdist(a, b):
    return math.hypot(a[0] - b[0], a[1] - b[1])


def vrot(v, ang):
    c, s = math.cos(ang), math.sin(ang)
    return (c * v[0] - s * v[1], s * v[0] + c * v[1])


def fmt_num(v, digits=2):
    s = f"{v:.{digits}f}"
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return s if s not in ("", "-0") else "0"


# -----------------------------------------------------------------------------
# Pure geometry
# -----------------------------------------------------------------------------
def cross3(a, b, c):
    """z component of (b - a) x (c - a); > 0 means a counter-clockwise turn."""
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def poly_area_signed(p):
    s = 0.0
    n = len(p)
    for i in range(n):
        x1, y1 = p[i]
        x2, y2 = p[(i + 1) % n]
        s += x1 * y2 - x2 * y1
    return s / 2.0


def poly_area(p):
    return abs(poly_area_signed(p))


def poly_centroid(p):
    a = poly_area_signed(p)
    n = len(p)
    if abs(a) < 1e-9:
        return (sum(q[0] for q in p) / n, sum(q[1] for q in p) / n)
    cx = cy = 0.0
    for i in range(n):
        x1, y1 = p[i]
        x2, y2 = p[(i + 1) % n]
        f = x1 * y2 - x2 * y1
        cx += (x1 + x2) * f
        cy += (y1 + y2) * f
    return (cx / (6 * a), cy / (6 * a))


def ensure_ccw(p):
    return list(p) if poly_area_signed(p) >= 0 else list(reversed(p))


def dist_point_segment(p, a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    l2 = dx * dx + dy * dy
    if l2 <= 1e-12:
        return math.hypot(p[0] - a[0], p[1] - a[1])
    t = clamp(((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / l2, 0.0, 1.0)
    return math.hypot(p[0] - (a[0] + t * dx), p[1] - (a[1] + t * dy))


def point_in_poly(pt, poly):
    x, y = pt
    inside = False
    n = len(poly)
    j = n - 1
    for i in range(n):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
            inside = not inside
        j = i
    return inside


def dist_point_poly_edges(pt, poly):
    best = 1e30
    n = len(poly)
    for i in range(n):
        best = min(best, dist_point_segment(pt, poly[i], poly[(i + 1) % n]))
    return best


def point_in_triangle(p, a, b, c, eps=1e-9):
    d1 = cross3(a, b, p)
    d2 = cross3(b, c, p)
    d3 = cross3(c, a, p)
    return d1 >= -eps and d2 >= -eps and d3 >= -eps


def segments_cross(a, b, c, d):
    """True when segments ab and cd properly cross each other."""
    d1 = cross3(c, d, a)
    d2 = cross3(c, d, b)
    d3 = cross3(a, b, c)
    d4 = cross3(a, b, d)
    return ((d1 > 1e-9 and d2 < -1e-9) or (d1 < -1e-9 and d2 > 1e-9)) and \
           ((d3 > 1e-9 and d4 < -1e-9) or (d3 < -1e-9 and d4 > 1e-9))


def is_simple_polygon(p):
    n = len(p)
    if n < 3:
        return False
    for i in range(n):
        a, b = p[i], p[(i + 1) % n]
        for j in range(i + 1, n):
            if j == i or (j + 1) % n == i or (i + 1) % n == j:
                continue
            if segments_cross(a, b, p[j], p[(j + 1) % n]):
                return False
    return True


def rdp(points, eps):
    """Ramer-Douglas-Peucker simplification of an open polyline."""
    if len(points) < 3:
        return list(points)
    keep = [False] * len(points)
    keep[0] = keep[-1] = True
    stack = [(0, len(points) - 1)]
    while stack:
        i0, i1 = stack.pop()
        best, bi = -1.0, -1
        for k in range(i0 + 1, i1):
            d = dist_point_segment(points[k], points[i0], points[i1])
            if d > best:
                best, bi = d, k
        if best > eps and bi >= 0:
            keep[bi] = True
            stack.append((i0, bi))
            stack.append((bi, i1))
    return [p for p, k in zip(points, keep) if k]


def clean_polygon(pts, min_dist=1e-3, collinear_eps=1e-3):
    """Remove duplicate and collinear vertices from a closed polygon."""
    out = []
    for p in pts:
        if not out or vdist(p, out[-1]) > min_dist:
            out.append((float(p[0]), float(p[1])))
    while len(out) > 1 and vdist(out[0], out[-1]) <= min_dist:
        out.pop()
    changed = True
    while changed and len(out) >= 3:
        changed = False
        for i in range(len(out)):
            a, b, c = out[i - 1], out[i], out[(i + 1) % len(out)]
            if dist_point_segment(b, a, c) <= collinear_eps:
                out.pop(i)
                changed = True
                break
    return out


def convex_hull(points):
    pts = sorted(set((float(x), float(y)) for x, y in points))
    if len(pts) <= 2:
        return pts
    lower = []
    for p in pts:
        while len(lower) >= 2 and cross3(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)
    upper = []
    for p in reversed(pts):
        while len(upper) >= 2 and cross3(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)
    return lower[:-1] + upper[:-1]


def triangulate(poly):
    """Ear clipping of a simple counter-clockwise polygon -> index triples."""
    n = len(poly)
    if n < 3:
        return []
    idx = list(range(n))
    tris = []
    guard = 0
    while len(idx) > 3 and guard < 20000:
        guard += 1
        m = len(idx)
        found = False
        for k in range(m):
            i0, i1, i2 = idx[k - 1], idx[k], idx[(k + 1) % m]
            a, b, c = poly[i0], poly[i1], poly[i2]
            if cross3(a, b, c) <= 1e-9:
                continue
            ok = True
            for j in idx:
                if j == i0 or j == i1 or j == i2:
                    continue
                if point_in_triangle(poly[j], a, b, c):
                    ok = False
                    break
            if ok:
                tris.append((i0, i1, i2))
                idx.pop(k)
                found = True
                break
        if not found:
            removed = False
            for k in range(len(idx)):
                a = poly[idx[k - 1]]
                b = poly[idx[k]]
                c = poly[idx[(k + 1) % len(idx)]]
                if abs(cross3(a, b, c)) <= 1e-9:
                    idx.pop(k)
                    removed = True
                    break
            if not removed:
                return tris
    if len(idx) == 3:
        tris.append((idx[0], idx[1], idx[2]))
    return tris


def _is_convex(pts):
    n = len(pts)
    if n < 3:
        return False
    for i in range(n):
        if cross3(pts[i - 1], pts[i], pts[(i + 1) % n]) < -1e-7:
            return False
    return True


def _try_merge(P, Q, pts):
    lp, lq = len(P), len(Q)
    for a in range(lp):
        u, v = P[a], P[(a + 1) % lp]
        for b in range(lq):
            if Q[b] == v and Q[(b + 1) % lq] == u:
                merged = [P[(a + 1 + k) % lp] for k in range(lp)]
                merged += [Q[(b + 2 + k) % lq] for k in range(lq - 2)]
                if _is_convex([pts[i] for i in merged]):
                    return merged
                return None
    return None


def convex_pieces(poly):
    """Decompose a simple polygon into a few convex polygons (Hertel-Mehlhorn)."""
    poly = ensure_ccw(poly)
    area = poly_area(poly)
    tris = triangulate(poly)
    tri_area = sum(abs(cross3(poly[a], poly[b], poly[c])) / 2.0 for a, b, c in tris)
    if not tris or abs(tri_area - area) > 0.02 * area + 1e-6:
        return [convex_hull(poly)]
    groups = [list(t) for t in tris]
    merged = True
    while merged:
        merged = False
        for i in range(len(groups)):
            for j in range(i + 1, len(groups)):
                m = _try_merge(groups[i], groups[j], poly)
                if m is not None:
                    groups[i] = m
                    groups.pop(j)
                    merged = True
                    break
            if merged:
                break
    return [[poly[k] for k in g] for g in groups]


def split_polygon(poly, p, q, segment_only=True):
    """Cut a simple polygon with the line through p and q.

    Returns a list of polygons (just [poly] when nothing was cut).  With
    ``segment_only`` only the chords that lie entirely inside the p-q segment
    are used, so a short stroke cannot slice an object it does not cross.
    """
    dx, dy = q[0] - p[0], q[1] - p[1]
    l2 = dx * dx + dy * dy
    if l2 < 1e-9 or len(poly) < 3:
        return [list(poly)]

    def side(pt):
        return dx * (pt[1] - p[1]) - dy * (pt[0] - p[0])

    ring_pts, ring_t = [], []
    n = len(poly)
    for i in range(n):
        a, b = poly[i], poly[(i + 1) % n]
        ring_pts.append(a)
        ring_t.append(None)
        sa, sb = side(a), side(b)
        if (sa >= 0) != (sb >= 0):
            t = sa / (sa - sb)
            ip = (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)
            ring_pts.append(ip)
            ring_t.append(((ip[0] - p[0]) * dx + (ip[1] - p[1]) * dy) / l2)
    inter = sorted((t, i) for i, t in enumerate(ring_t) if t is not None)
    if len(inter) < 2 or len(inter) % 2:
        return [list(poly)]
    chords = []
    for k in range(0, len(inter), 2):
        (t0, i0), (t1, i1) = inter[k], inter[k + 1]
        if segment_only and not (-1e-9 <= t0 <= 1 + 1e-9 and -1e-9 <= t1 <= 1 + 1e-9):
            continue
        chords.append((i0, i1))
    if not chords:
        return [list(poly)]
    rings = [list(range(len(ring_pts)))]
    for ia, ib in chords:
        for k, ring in enumerate(rings):
            if ia in ring and ib in ring:
                i, j = ring.index(ia), ring.index(ib)
                if i > j:
                    i, j = j, i
                rings[k:k + 1] = [ring[i:j + 1], ring[j:] + ring[:i + 1]]
                break
    out = []
    for ring in rings:
        pts = clean_polygon([ring_pts[i] for i in ring], 1e-4, 1e-4)
        if len(pts) >= 3 and poly_area(pts) > 1e-3:
            out.append(pts)
    return out if len(out) >= 2 else [list(poly)]


def resample_path(pts, spacing):
    """Points every ``spacing`` units along a polyline (first point included)."""
    out = [(float(pts[0][0]), float(pts[0][1]))]
    carry = 0.0
    for i in range(1, len(pts)):
        a, b = pts[i - 1], pts[i]
        seg = vdist(a, b)
        if seg <= 1e-9:
            continue
        d = spacing - carry
        pos = 0.0
        while seg - pos >= d:
            pos += d
            t = pos / seg
            out.append((a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t))
            d = spacing
            carry = 0.0
        carry += seg - pos
    return out


def circle_poly(r, n=None):
    if n is None:
        n = int(clamp(r * 0.6, 20, 96))
    return [(math.cos(2 * math.pi * i / n) * r, math.sin(2 * math.pi * i / n) * r) for i in range(n)]


def gear_outline(r, teeth):
    ro, rr = r * 1.06, r * 0.94
    step = 2 * math.pi / teeth
    pts = []
    for i in range(teeth):
        a = i * step
        for da, rad in ((-0.30, rr), (-0.17, ro), (0.17, ro), (0.30, rr)):
            ang = a + da * step
            pts.append((math.cos(ang) * rad, math.sin(ang) * rad))
    return pts


def internal_gear_outer_outline(r, teeth):
    """Contorno exterior del engranaje hueco."""
    outer = r * 1.06
    step = 2 * math.pi / teeth
    pts = []

    for i in range(teeth):
        a = i * step
        for da in (-0.30, 0.30):
            ang = a + da * step
            pts.append((
                math.cos(ang) * outer,
                math.sin(ang) * outer
            ))

    return pts


def internal_gear_inner_outline(r, teeth):
    """Borde interior del engranaje, con dientes hacia el centro."""
    root = r * 0.94
    tip = r * 0.82
    step = 2 * math.pi / teeth
    pts = []

    for i in range(teeth):
        a = i * step

        for da, rad in (
            (-0.30, root),
            (-0.17, tip),
            (0.17, tip),
            (0.30, root)
        ):
            ang = a + da * step
            pts.append((
                math.cos(ang) * rad,
                math.sin(ang) * rad
            ))

    return pts


def internal_gear_pieces(r, teeth):
    """Descomposición convexa del anillo y sus dientes interiores."""
    outer = r * 1.06
    root = r * 0.94
    tip = r * 0.82
    step = 2 * math.pi / teeth
    pieces = []

    def point(rad, angle):
        return (
            math.cos(angle) * rad,
            math.sin(angle) * rad
        )

    for i in range(teeth):
        a = i * step

        tooth_sector = [
            point(outer, a - 0.30 * step),
            point(outer, a + 0.30 * step),
            point(root, a + 0.30 * step),
            point(root, a - 0.30 * step)
        ]

        valley_sector = [
            point(outer, a + 0.30 * step),
            point(outer, a + 0.70 * step),
            point(root, a + 0.70 * step),
            point(root, a + 0.30 * step)
        ]

        tooth = [
            point(root, a - 0.30 * step),
            point(tip, a - 0.17 * step),
            point(tip, a + 0.17 * step),
            point(root, a + 0.30 * step)
        ]

        pieces.append(ensure_ccw(tooth_sector))
        pieces.append(ensure_ccw(valley_sector))
        pieces.append(ensure_ccw(tooth))

    return pieces


def gear_pieces(r, teeth):
    """Physics pieces of a normal external gear."""
    ro, rr = r * 1.06, r * 0.94
    ri = rr * 0.97
    step = 2 * math.pi / teeth
    quads = []

    for i in range(teeth):
        a = i * step
        quad = []

        for da, rad in ((-0.30, ri), (-0.17, ro), (0.17, ro), (0.30, ri)):
            ang = a + da * step
            quad.append((math.cos(ang) * rad, math.sin(ang) * rad))

        quads.append(quad)

    return rr, quads


def clip_poly_rect(pts, x0, y0, x1, y1):
    """Sutherland-Hodgman clipping of a polygon against an axis-aligned rect."""
    def clip(points, inside, intersect):
        out = []
        n = len(points)
        for i in range(n):
            cur, nxt = points[i], points[(i + 1) % n]
            ci, ni = inside(cur), inside(nxt)
            if ci and ni:
                out.append(nxt)
            elif ci and not ni:
                out.append(intersect(cur, nxt))
            elif not ci and ni:
                out.append(intersect(cur, nxt))
                out.append(nxt)
        return out

    def ix(x):
        return lambda a, b: (x, a[1] + (b[1] - a[1]) * (x - a[0]) / (b[0] - a[0]))

    def iy(y):
        return lambda a, b: (a[0] + (b[0] - a[0]) * (y - a[1]) / (b[1] - a[1]), y)

    out = list(pts)
    for inside, inter in (
        (lambda p: p[0] >= x0, ix(x0)), (lambda p: p[0] <= x1, ix(x1)),
        (lambda p: p[1] >= y0, iy(y0)), (lambda p: p[1] <= y1, iy(y1)),
    ):
        if not out:
            break
        out = clip(out, inside, inter)
    return out


def finalize_polygon(points, eps):
    """Turn a hand-drawn point list into a clean simple CCW polygon (or None)."""
    pts = clean_polygon(points, 1e-6, 1e-6)
    if len(pts) < 3:
        return None, "few"
    simp = rdp(pts + [pts[0]], eps)[:-1]
    simp = clean_polygon(simp, 1e-6, eps * 0.25)
    if len(simp) < 3:
        return None, "few"
    if not is_simple_polygon(simp):
        return None, "cross"
    if poly_area(simp) < 4.0:
        return None, "few"
    return ensure_ccw(simp), None


# -----------------------------------------------------------------------------
# Scene model
# -----------------------------------------------------------------------------
def copy_geom(g):
    return {k: ([tuple(p) for p in v] if k == "pts" else v) for k, v in g.items()}


def geom_area(kind, g):
    """Area in world units^2 (used for mass)."""
    if kind == "circle":
        return math.pi * g["r"] ** 2
    if kind == "gear" and g.get("internal", False):
        return sum(
            poly_area(piece)
            for piece in internal_gear_pieces(g["r"], g["teeth"])
        )
    if kind in ("poly", "gear"):
        return poly_area(g["pts"])
    if kind == "brush":
        pts, r = g["pts"], g["r"]
        length = sum(vdist(pts[i], pts[i + 1]) for i in range(len(pts) - 1))
        return length * 2 * r + math.pi * r * r
    if kind == "link":
        return g["len"] * 2 * g["r"] + math.pi * g["r"] ** 2
    return 1.0


def shape_defs(kind, g):
    """Physics shape descriptions for a geometry: ('circle', r) | ('poly', verts) | ('seg', a, b, r)."""
    if kind == "circle":
        return [("circle", g["r"])]
    if kind == "poly":
        defs = [("poly", v) for v in convex_pieces(g["pts"]) if len(v) >= 3 and poly_area(v) > 1e-3]
        return defs or [("poly", convex_hull(g["pts"]))]
    if kind == "gear":
        if g.get("internal", False):
            return [
                ("poly", piece)
                for piece in internal_gear_pieces(g["r"], g["teeth"])
            ]

        rr, quads = gear_pieces(g["r"], g["teeth"])
        return [("circle", rr)] + [("poly", q) for q in quads]
    if kind == "plane":
        return [("poly", g["pts"])]
    if kind == "brush":
        pts, r = g["pts"], g["r"]
        if len(pts) == 1:
            return [("seg", pts[0], pts[0], r)]
        return [("seg", pts[i], pts[i + 1], r) for i in range(len(pts) - 1)]
    if kind == "link":
        h = g["len"] / 2.0
        return [("seg", (-h, 0.0), (h, 0.0), g["r"])]
    return []


def def_area(d):
    if d[0] == "circle":
        return math.pi * d[1] ** 2
    if d[0] == "poly":
        return max(poly_area(d[1]), 1e-6)
    return vdist(d[1], d[2]) * 2 * d[3] + math.pi * d[3] ** 2


class Obj:
    """A rigid object: one pymunk body with one or more shapes."""

    def __init__(self, oid, kind, geom, label=""):
        self.id = oid
        self.kind = kind          # circle | poly | gear | plane | brush | link
        self.geom = geom
        self.label = label
        self.body = None
        self.shapes = []
        self.defs = []
        self.color = (200, 200, 200)
        self.density = 1.0
        self.friction = 0.5
        self.bounce = 0.5
        self.collide = True
        self.light = "absorb"     # absorb | refract | mirror
        self.refr = 1.5
        self.group = 0
        self.fixed = False

    # -- transforms -----------------------------------------------------------
    def pos(self):
        p = self.body.position
        return (p[0], p[1])

    def to_local(self, pt):
        px, py = self.body.position
        a = self.body.angle
        c, s = math.cos(a), math.sin(a)
        dx, dy = pt[0] - px, pt[1] - py
        return (c * dx + s * dy, -s * dx + c * dy)

    def to_world(self, pt):
        px, py = self.body.position
        a = self.body.angle
        c, s = math.cos(a), math.sin(a)
        return (px + c * pt[0] - s * pt[1], py + s * pt[0] + c * pt[1])

    def local_outline(self):
        if self.kind == "circle":
            return circle_poly(self.geom["r"])
        if self.kind in ("poly", "gear", "plane"):
            return self.geom["pts"]
        return None

    def world_outline(self):
        pts = self.local_outline()
        return None if pts is None else [self.to_world(p) for p in pts]

    def area(self):
        return geom_area(self.kind, self.geom)

    def mass_kg(self):
        return self.density * self.area() / (M * M)

    def hit(self, pt, tol=0.0):
        lp = self.to_local(pt)
        k, g = self.kind, self.geom
        if k == "circle":
            return math.hypot(lp[0], lp[1]) <= g["r"] + tol

        if k == "gear" and g.get("internal", False):
            pieces = internal_gear_pieces(g["r"], g["teeth"])

            if any(point_in_poly(lp, piece) for piece in pieces):
                return True

            return tol > 0 and any(
                dist_point_poly_edges(lp, piece) <= tol
                for piece in pieces
            )

        if k in ("poly", "gear", "plane"):
            pts = g["pts"]
            if point_in_poly(lp, pts):
                return True
            return tol > 0 and dist_point_poly_edges(lp, pts) <= tol
        if k == "brush":
            pts, r = g["pts"], g["r"]
            if len(pts) == 1:
                return vdist(lp, pts[0]) <= r + tol
            return any(dist_point_segment(lp, pts[i], pts[i + 1]) <= r + tol for i in range(len(pts) - 1))
        if k == "link":
            h = g["len"] / 2.0
            return dist_point_segment(lp, (-h, 0.0), (h, 0.0)) <= g["r"] + tol
        return False

    def bbox(self):
        k, g = self.kind, self.geom
        if k == "circle":
            x, y = self.pos()
            return (x - g["r"], y - g["r"], x + g["r"], y + g["r"])
        if k in ("poly", "gear", "plane"):
            pts = self.world_outline()
            r = 0.0
        elif k == "brush":
            pts = [self.to_world(p) for p in g["pts"]]
            r = g["r"]
        else:
            h = g["len"] / 2.0
            pts = [self.to_world((-h, 0.0)), self.to_world((h, 0.0))]
            r = g["r"]
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        return (min(xs) - r, min(ys) - r, max(xs) + r, max(ys) + r)

    def display_name(self):
        return self.label or {"circle": "Circle", "poly": "Polygon", "gear": "Gear", "plane": "Plane",
                              "brush": "Brush", "link": "Chain link"}.get(self.kind, "Object")


class Joint:
    """hinge | pin (chain link connection) | weld (fixate) | spring."""

    def __init__(self, jid, kind, a, b, anchor_a, anchor_b, props):
        self.id = jid
        self.kind = kind
        self.a = a                # Obj (never None)
        self.b = b                # Obj or None (= background)
        self.anchor_a = anchor_a  # local to a
        self.anchor_b = anchor_b  # local to b, or world coordinates when b is None
        self.props = props
        self.cons = []


class Gadget:
    """thruster | tracer | laser, attached to an object (or to the background)."""

    def __init__(self, gid, kind, obj, anchor, angle, props):
        self.id = gid
        self.kind = kind
        self.obj = obj
        self.anchor = anchor      # local to obj, or world when obj is None
        self.angle = angle        # local to obj, or world when obj is None
        self.props = props
        self.trail = []


def default_joint_props(kind):
    if kind == "hinge":
        return {"motor": False, "speed": 3.0, "torque": 60.0}
    if kind == "weld":
        return {"rel": 0.0}
    if kind == "spring":
        return {"k": 40.0, "damp": 1.0, "rest": 100.0}
    return {}


def default_gadget_props(kind):
    if kind == "thruster":
        return {"force": 20.0, "on": True}
    if kind == "tracer":
        return {"color": (226, 70, 70), "trail_duration": 5.0}
    return {"color": (240, 40, 40)}


def _reflect(d, n):
    k = d[0] * n[0] + d[1] * n[1]
    return (d[0] - 2 * k * n[0], d[1] - 2 * k * n[1])


def _refract(d, n, eta):
    cosi = -(d[0] * n[0] + d[1] * n[1])
    k = 1.0 - eta * eta * (1.0 - cosi * cosi)
    if k < 0:
        return None
    f = eta * cosi - math.sqrt(k)
    return (eta * d[0] + f * n[0], eta * d[1] + f * n[1])


# -----------------------------------------------------------------------------
# The physics world
# -----------------------------------------------------------------------------
class World:
    def __init__(self):
        self.space = pymunk.Space()
        # 16 iterations provide a good balance between stability and CPU use.
        # The previous value of 40 was unnecessarily expensive for ordinary scenes.
        self.space.iterations = 16
        # Let settled mechanisms sleep instead of solving every idle frame.
        self.space.sleep_time_threshold = 0.8
        self.objs = []
        self.joints = []
        self.gadgets = []
        self.shape_owner = {}
        self.next_id = 1
        self.next_group = 0
        self._last_tracer_prune = 0.0
        self.gravity = G_EARTH      # m/s^2
        self.gdir = 0.0             # degrees; 0 = straight down, 90 = to the right
        self.air = 0.2
        self.palette = "day"
        self.speed = 1.0
        self.apply_settings()

    # -- settings -------------------------------------------------------------
    def apply_settings(self):
        a = math.radians(self.gdir)
        g = self.gravity * M
        self.space.gravity = (math.sin(a) * g, math.cos(a) * g)
        self.space.damping = math.exp(-0.05 * self.air)

    def settings_dict(self):
        return {"gravity": self.gravity, "gdir": self.gdir, "air": self.air,
                "palette": self.palette, "speed": self.speed}

    def load_settings(self, d):
        self.gravity = float(d.get("gravity", G_EARTH))
        self.gdir = float(d.get("gdir", 0.0))
        self.air = float(d.get("air", 0.2))
        self.palette = d.get("palette", "day") if d.get("palette") in PALETTES else "day"
        self.speed = float(d.get("speed", 1.0))
        self.apply_settings()

    def _new_id(self):
        i = self.next_id
        self.next_id += 1
        return i

    # -- object creation ------------------------------------------------------
    def _mass_moment(self, obj):
        total = max(geom_area(obj.kind, obj.geom), 1e-6)
        mass = max(obj.density * total / (M * M), 1e-4)
        areas = [def_area(d) for d in obj.defs]
        sa = sum(areas) or 1.0
        moment = 0.0
        for d, a in zip(obj.defs, areas):
            mi = mass * a / sa
            if d[0] == "circle":
                moment += pymunk.moment_for_circle(mi, 0, d[1])
            elif d[0] == "poly":
                moment += pymunk.moment_for_poly(mi, d[1])
            else:
                moment += pymunk.moment_for_segment(mi, d[1], d[2], d[3])
        return mass, max(moment, mass * 0.5, 1e-3)

    def _apply_mass(self, obj):
        if obj.fixed or obj.kind == "plane":
            return
        mass, moment = self._mass_moment(obj)
        obj.body.mass = mass
        obj.body.moment = moment

    def _apply_surface(self, obj):
        # Chipmunk multiplies the coefficients of two touching shapes; storing
        # their square roots makes the result the geometric mean (like Box2D).
        fr = math.sqrt(max(obj.friction, 0.0))
        el = math.sqrt(max(obj.bounce, 0.0))
        if obj.collide:
            flt = pymunk.ShapeFilter(group=obj.group, categories=CAT_NORMAL, mask=MASK_NORMAL)
        else:
            flt = pymunk.ShapeFilter(group=obj.group, categories=CAT_GHOST, mask=MASK_GHOST)
        for s in obj.shapes:
            s.friction = fr
            s.elasticity = el
            s.filter = flt

    def _install_shapes(self, obj):
        for s in obj.shapes:
            self.shape_owner.pop(id(s), None)
        if obj.shapes:
            self.space.remove(*obj.shapes)
        obj.shapes = []
        obj.defs = shape_defs(obj.kind, obj.geom)
        for d in obj.defs:
            if d[0] == "circle":
                s = pymunk.Circle(obj.body, d[1])
            elif d[0] == "poly":
                s = pymunk.Poly(obj.body, d[1])
            else:
                s = pymunk.Segment(obj.body, d[1], d[2], d[3])
            obj.shapes.append(s)
        self._apply_surface(obj)
        self.space.add(*obj.shapes)
        for s in obj.shapes:
            self.shape_owner[id(s)] = obj

    def _new_obj(self, kind, geom, pos, angle=0.0, color=None, label="", props=None,
                 fixed=False, oid=None, group=0, insert_at=None):
        obj = Obj(oid if oid is not None else self._new_id(), kind, geom, label)
        if oid is not None:
            self.next_id = max(self.next_id, oid + 1)
        obj.color = tuple(color) if color else (PALETTES[self.palette]["plane"] if kind == "plane" else random_color())
        for k, v in (props or {}).items():
            setattr(obj, k, v)
        obj.group = group
        obj.fixed = bool(fixed or kind == "plane")
        obj.defs = shape_defs(kind, geom)
        if obj.fixed:
            body = pymunk.Body(body_type=pymunk.Body.STATIC)
        else:
            mass, moment = self._mass_moment(obj)
            body = pymunk.Body(mass, moment)
        body.position = (pos[0], pos[1])
        body.angle = angle
        self.space.add(body)
        obj.body = body
        self._install_shapes(obj)
        if insert_at is None:
            self.objs.append(obj)
        else:
            self.objs.insert(insert_at, obj)
        return obj

    def add_circle(self, c, r, **kw):
        r = max(r, 1.0)
        return self._new_obj("circle", {"r": r}, c, label="Circle", **kw)

    def add_polygon(self, wpts, label="Polygon", **kw):
        pts = ensure_ccw(clean_polygon(wpts, 1e-6, 1e-6))
        if len(pts) < 3 or poly_area(pts) < 4.0:
            return None
        c = poly_centroid(pts)
        local = [(p[0] - c[0], p[1] - c[1]) for p in pts]
        return self._new_obj("poly", {"pts": local}, c, label=label, **kw)

    def add_box(self, p1, p2, square=False, **kw):
        w, h = p2[0] - p1[0], p2[1] - p1[1]
        if square:
            m = max(abs(w), abs(h))
            w = math.copysign(m, w if w else 1.0)
            h = math.copysign(m, h if h else 1.0)
        if abs(w) < 3 or abs(h) < 3:
            return None
        x0, x1 = sorted((p1[0], p1[0] + w))
        y0, y1 = sorted((p1[1], p1[1] + h))
        return self.add_polygon([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], label="Box", **kw)

    def add_gear(self, c, r, teeth=None, internal=False, **kw):
        r = max(r, 6.0)

        if not teeth:
            teeth = int(clamp(round(2 * math.pi * r / 24.0), 6, 48))

        teeth = int(teeth)

        if internal:
            geom = {
                "r": r,
                "teeth": teeth,
                "internal": True,
                "pts": internal_gear_outer_outline(r, teeth)
            }
            label = "Internal gear"
        else:
            geom = {
                "r": r,
                "teeth": teeth,
                "pts": gear_outline(r, teeth)
            }
            label = "Gear"

        return self._new_obj("gear", geom, c, label=label, **kw)

    def add_plane(self, p, q, **kw):
        dx, dy = q[0] - p[0], q[1] - p[1]
        if math.hypot(dx, dy) < 5:
            return None
        e = PLANE_EXTENT
        pts = [(-e, 0.0), (e, 0.0), (e, e), (-e, e)]
        mid = ((p[0] + q[0]) / 2.0, (p[1] + q[1]) / 2.0)
        return self._new_obj("plane", {"pts": pts}, mid, angle=math.atan2(dy, dx), label="Plane", fixed=True, **kw)

    def add_brush(self, wpts, r, **kw):
        pts = [(float(x), float(y)) for x, y in wpts]
        if not pts:
            return None
        if len(pts) > 2:
            pts = rdp(pts, max(0.4, r * 0.15))
        if len(pts) > 300:
            pts = pts[:: int(math.ceil(len(pts) / 300.0))] + [pts[-1]]
        if len(pts) == 1:
            c = pts[0]
        else:
            wsum = cx = cy = 0.0
            for i in range(len(pts) - 1):
                ln = vdist(pts[i], pts[i + 1])
                cx += (pts[i][0] + pts[i + 1][0]) / 2.0 * ln
                cy += (pts[i][1] + pts[i + 1][1]) / 2.0 * ln
                wsum += ln
            c = (cx / wsum, cy / wsum) if wsum > 1e-9 else pts[0]
        local = [(p[0] - c[0], p[1] - c[1]) for p in pts]
        return self._new_obj("brush", {"pts": local, "r": max(r, 0.5)}, c, label="Brush", **kw)

    def add_chain(self, path, link_len, r, start_obj, end_obj, pin_start, pin_end, density=3.0, close_loop=False):
        total = sum(vdist(path[i], path[i + 1]) for i in range(len(path) - 1))
        link_len = max(link_len, total / float(MAX_CHAIN_LINKS))
        nodes = resample_path(path, link_len)
        end = (float(path[-1][0]), float(path[-1][1]))
        if len(nodes) >= 2 and vdist(nodes[-1], end) <= link_len * 0.3:
            nodes[-1] = end
        elif vdist(nodes[-1], end) > 1e-6:
            nodes.append(end)
        if len(nodes) < 2:
            return []
        # MECANIQ_JOIN_CHAIN_GROUPS
        attached_links = [
            obj for obj in (start_obj, end_obj)
            if obj is not None and obj.kind == "link"
        ]

        if attached_links:
            grp = attached_links[0].group
            groups_to_merge = {obj.group for obj in attached_links}

            # Si conectamos dos cadenas distintas, pasan a compartir
            # el mismo grupo de colisión.
            if len(groups_to_merge) > 1:
                for old_link in self.objs:
                    if old_link.kind == "link" and old_link.group in groups_to_merge:
                        old_link.group = grp
                        self._apply_surface(old_link)
        else:
            self.next_group += 1
            grp = self.next_group
        links = []
        for i in range(len(nodes) - 1):
            p, q = nodes[i], nodes[i + 1]
            ln = vdist(p, q)
            if ln < 1e-3:
                continue
            mid = ((p[0] + q[0]) / 2.0, (p[1] + q[1]) / 2.0)
            links.append(self._new_obj("link", {"len": ln, "r": r}, mid, math.atan2(q[1] - p[1], q[0] - p[0]),
                                       color=(92, 98, 110), label="Chain link", group=grp,
                                       props={"density": density}))
        for i in range(len(links) - 1):
            a, b = links[i], links[i + 1]
            wp = a.to_world((a.geom["len"] / 2.0, 0.0))
            self.add_joint("pin", a, b, wp)
        if links:
            first, last = links[0], links[-1]
            if start_obj is not None or pin_start:
                self.add_joint(
                    "hinge", first, start_obj,
                    first.to_world((-first.geom["len"] / 2.0, 0.0)),
                    nodes[0], props={"chain_endpoint": True}
                )
            if end_obj is not None or pin_end:
                self.add_joint(
                    "hinge", last, end_obj,
                    last.to_world((last.geom["len"] / 2.0, 0.0)),
                    nodes[-1], props={"chain_endpoint": True}
                )
        # MECANIQ_PROGRESSIVE_CHAIN_LOOP_HINGE
        if close_loop and len(links) >= 2:
            first = links[0]
            last = links[-1]

            first_start = first.to_world(
                (-first.geom["len"] / 2.0, 0.0)
            )
            last_end = last.to_world(
                (last.geom["len"] / 2.0, 0.0)
            )

            self.add_joint(
                "hinge", last, first,
                last_end, first_start,
                props={
                    "chain_endpoint": True,
                    "chain_loop_closure": True
                }
            )
        return links

    # -- joints & gadgets -----------------------------------------------------
    def _joint_bodies(self, j):
        return j.a.body, (j.b.body if j.b is not None else self.space.static_body)

    def _remove_joint_cons(self, j):
        if j.cons:
            self.space.remove(*j.cons)
            j.cons = []

    @staticmethod
    def _immovable(o):
        return o is None or o.fixed or o.kind == "plane"

    def _rebuild_joint(self, j):
        self._remove_joint_cons(j)
        if self._immovable(j.a) and self._immovable(j.b):
            return          # a joint between two immovable things has nothing to solve (and would give NaNs)
        ba, bb = self._joint_bodies(j)
        cons = []
        if j.kind in ("hinge", "pin", "weld"):
            pv = pymunk.PivotJoint(ba, bb, j.anchor_a, j.anchor_b)
            pv.collide_bodies = False
            pv.max_bias = 800.0
            cons.append(pv)
            if j.kind == "weld":
                rel = j.props.get("rel", 0.0)
                rl = pymunk.RotaryLimitJoint(ba, bb, rel, rel)
                rl.collide_bodies = False
                rl.max_bias = 8.0
                cons.append(rl)
            if j.kind == "hinge" and j.props.get("motor"):
                mt = pymunk.SimpleMotor(bb, ba, j.props.get("speed", 3.0))
                mt.max_force = max(j.props.get("torque", 60.0), 0.0) * M * M
                mt.collide_bodies = False
                cons.append(mt)
        elif j.kind == "spring":
            sp = pymunk.DampedSpring(ba, bb, j.anchor_a, j.anchor_b,
                                     max(j.props.get("rest", 100.0), 1.0),
                                     max(j.props.get("k", 40.0), 0.0), max(j.props.get("damp", 1.0), 0.0))
            cons.append(sp)
        self.space.add(*cons)
        j.cons = cons

    def add_joint(self, kind, a, b, wa, wb=None, props=None, jid=None):
        if a is None:
            if b is None:
                return None
            a, b = b, None
            wa, wb = (wb if wb is not None else wa), wa
        if a is b:
            return None
        if wb is None:
            wb = wa
        anchor_a = a.to_local(wa)
        anchor_b = b.to_local(wb) if b is not None else (float(wb[0]), float(wb[1]))
        p = default_joint_props(kind)
        if kind == "spring":
            p["rest"] = max(vdist(wa, wb), 1.0)
        if kind == "weld":
            p["rel"] = (b.body.angle if b is not None else 0.0) - a.body.angle
        p.update(props or {})
        j = Joint(jid if jid is not None else self._new_id(), kind, a, b, anchor_a, anchor_b, p)
        if jid is not None:
            self.next_id = max(self.next_id, jid + 1)
        self.joints.append(j)
        self._rebuild_joint(j)
        return j

    def joint_anchor(self, j, side):
        if side == "a":
            return j.a.to_world(j.anchor_a)
        return j.b.to_world(j.anchor_b) if j.b is not None else (j.anchor_b[0], j.anchor_b[1])

    def remove_joint(self, j):
        self._remove_joint_cons(j)
        if j in self.joints:
            self.joints.remove(j)

    def add_gadget(self, kind, obj, world_pt, world_angle=0.0, props=None, gid=None):
        if kind in ("thruster", "tracer") and obj is None:
            return None
        if obj is not None:
            anchor = obj.to_local(world_pt)
            angle = world_angle - obj.body.angle
        else:
            anchor = (float(world_pt[0]), float(world_pt[1]))
            angle = world_angle
        p = default_gadget_props(kind)
        p.update(props or {})
        g = Gadget(gid if gid is not None else self._new_id(), kind, obj, anchor, angle, p)
        if gid is not None:
            self.next_id = max(self.next_id, gid + 1)
        self.gadgets.append(g)
        return g

    def gadget_pos(self, g):
        return g.obj.to_world(g.anchor) if g.obj is not None else (g.anchor[0], g.anchor[1])

    def gadget_angle(self, g):
        return g.angle + (g.obj.body.angle if g.obj is not None else 0.0)

    def remove_gadget(self, g):
        if g in self.gadgets:
            self.gadgets.remove(g)

    def item_at(self, pt, tol):
        for g in reversed(self.gadgets):
            if vdist(self.gadget_pos(g), pt) <= tol:
                return g
        for j in reversed(self.joints):
            if j.kind == "pin":
                continue
            a = self.joint_anchor(j, "a")
            if j.kind == "spring":
                b = self.joint_anchor(j, "b")
                if vdist(a, pt) <= tol or vdist(b, pt) <= tol or dist_point_segment(pt, a, b) <= tol * 0.5:
                    return j
            elif vdist(a, pt) <= tol:
                return j
        return None

    # -- removal --------------------------------------------------------------
    def remove_obj(self, o):
        for j in [j for j in self.joints if j.a is o or j.b is o]:
            self.remove_joint(j)
        for g in [g for g in self.gadgets if g.obj is o]:
            self.gadgets.remove(g)
        for s in o.shapes:
            self.shape_owner.pop(id(s), None)
        if o.shapes:
            self.space.remove(*o.shapes)
        self.space.remove(o.body)
        o.shapes = []
        if o in self.objs:
            self.objs.remove(o)

    def clear(self):
        for j in list(self.joints):
            self.remove_joint(j)
        for o in list(self.objs):
            self.remove_obj(o)
        self.objs, self.joints, self.gadgets, self.shape_owner = [], [], [], {}

    # -- editing --------------------------------------------------------------
    def reindex(self, o):
        self.space.reindex_shapes_for_body(o.body)

    def set_prop(self, o, name, value):
        if name == "density":
            o.density = clamp(value, 0.01, 200.0)
            self._apply_mass(o)
        elif name == "friction":
            o.friction = clamp(value, 0.0, 3.0)
            self._apply_surface(o)
        elif name == "bounce":
            o.bounce = clamp(value, 0.0, 1.2)
            self._apply_surface(o)
        elif name == "collide":
            o.collide = bool(value)
            self._apply_surface(o)
        elif name == "light":
            o.light = value
        elif name == "refr":
            o.refr = clamp(value, 1.0, 4.0)
        elif name == "color":
            o.color = tuple(int(c) for c in value)

    def set_material(self, o, name):
        d, f, b = MATERIALS[name]
        o.density, o.friction, o.bounce = d, f, b
        self._apply_surface(o)
        self._apply_mass(o)

    def set_fixed(self, o, fixed):
        if o.kind == "plane" or bool(fixed) == o.fixed:
            return
        b = o.body
        if fixed:
            b.velocity = (0, 0)
            b.angular_velocity = 0
            o.fixed = True
            b.body_type = pymunk.Body.STATIC
        else:
            o.fixed = False
            b.body_type = pymunk.Body.DYNAMIC
            self._apply_mass(o)
            b.velocity = (0, 0)
            b.angular_velocity = 0
        self.reindex(o)
        for j in self.joints:
            if j.a is o or j.b is o:
                self._rebuild_joint(j)

    def bring_front(self, o):
        if o in self.objs:
            self.objs.remove(o)
            self.objs.append(o)

    def send_back(self, o):
        if o in self.objs:
            self.objs.remove(o)
            self.objs.insert(0, o)

    def sync_joints(self, moved):
        """After objects were moved by hand: keep background anchors on the objects."""
        ids = {o.id for o in moved}
        for j in self.joints:
            a_in = j.a.id in ids
            b_in = j.b is not None and j.b.id in ids
            if not (a_in or b_in):
                continue
            if j.b is None and a_in:
                w = j.a.to_world(j.anchor_a)
                j.anchor_b = (w[0], w[1])
            if j.kind == "weld" and a_in and (j.b is None or b_in):
                j.props["rel"] = (j.b.body.angle if j.b is not None else 0.0) - j.a.body.angle
            self._rebuild_joint(j)

    def begin_scale(self, o):
        snap = {"kind": o.kind, "geom": copy_geom(o.geom), "label": o.label, "anchors": []}
        for j in self.joints:
            if j.a is o:
                snap["anchors"].append((j, "a", j.anchor_a))
            if j.b is o:
                snap["anchors"].append((j, "b", j.anchor_b))
        for g in self.gadgets:
            if g.obj is o:
                snap["anchors"].append((g, "g", g.anchor))
        return snap

    def apply_scale(self, o, snap, sx, sy):
        kind, g = snap["kind"], snap["geom"]
        sx, sy = clamp(sx, 0.02, 60.0), clamp(sy, 0.02, 60.0)
        label = snap["label"]
        if kind == "circle":
            if abs(sx - sy) <= 1e-3 * max(sx, sy):
                new_kind, new_geom = "circle", {"r": max(g["r"] * sx, 1.0)}
            else:
                pts = [(x * sx, y * sy) for x, y in circle_poly(g["r"], 64)]
                new_kind, new_geom, label = "poly", {"pts": pts}, "Ellipse"
        elif kind == "poly":
            pts = [(x * sx, y * sy) for x, y in g["pts"]]
            if poly_area(pts) < 4.0:
                return False
            new_kind, new_geom = "poly", {"pts": pts}
        elif kind == "gear":
            s = math.sqrt(sx * sy)
            r = max(g["r"] * s, 6.0)

            if g.get("internal", False):
                new_geom = {
                    "r": r,
                    "teeth": g["teeth"],
                    "internal": True,
                    "pts": internal_gear_outer_outline(r, g["teeth"])
                }
            else:
                new_geom = {
                    "r": r,
                    "teeth": g["teeth"],
                    "pts": gear_outline(r, g["teeth"])
                }

            new_kind = "gear"
        elif kind == "brush":
            s = math.sqrt(sx * sy)
            new_kind = "brush"
            new_geom = {"pts": [(x * sx, y * sy) for x, y in g["pts"]], "r": max(g["r"] * s, 0.5)}
        else:
            return False
        o.kind, o.geom, o.label = new_kind, new_geom, label
        self._install_shapes(o)
        self._apply_mass(o)
        for ref, side, anc in snap["anchors"]:
            scaled = (anc[0] * sx, anc[1] * sy)
            if side == "a":
                ref.anchor_a = scaled
            elif side == "b":
                ref.anchor_b = scaled
            else:
                ref.anchor = scaled
        self.sync_joints([o])
        for ref, side, _ in snap["anchors"]:
            if side != "g" and ref.cons == []:
                self._rebuild_joint(ref)
        self.reindex(o)
        return True

    def outline_for_cut(self, o):
        if o.kind in ("plane", "link", "brush"):
            return None
        return o.world_outline()

    def cut(self, p, q):
        """Cut every object crossed by the segment p-q. Returns the list of new pieces."""
        created = []
        for o in list(self.objs):
            outline = self.outline_for_cut(o)
            if outline is None:
                continue
            pieces = split_polygon(outline, p, q, segment_only=True)
            if len(pieces) < 2:
                continue
            created.extend(self._replace_with_pieces(o, pieces))
        return created

    def _replace_with_pieces(self, o, pieces):
        pos, ang = o.pos(), o.body.angle
        vel, avel = (0.0, 0.0), 0.0
        if not o.fixed:
            vel = (o.body.velocity[0], o.body.velocity[1])
            avel = o.body.angular_velocity
        joints = [j for j in self.joints if j.a is o or j.b is o]
        gadgets = [g for g in self.gadgets if g.obj is o]
        refs = []
        for j in joints:
            if j.a is o:
                refs.append((j, "a", j.a.to_world(j.anchor_a)))
            else:
                refs.append((j, "b", j.b.to_world(j.anchor_b)))
            self._remove_joint_cons(j)
        grefs = [(g, self.gadget_pos(g), self.gadget_angle(g)) for g in gadgets]
        idx = self.objs.index(o)
        props = {"density": o.density, "friction": o.friction, "bounce": o.bounce, "collide": o.collide,
                 "light": o.light, "refr": o.refr}
        color, fixed, group = o.color, o.fixed, o.group
        for s in o.shapes:
            self.shape_owner.pop(id(s), None)
        self.space.remove(*o.shapes)
        self.space.remove(o.body)
        o.shapes = []
        self.objs.remove(o)
        new = []
        for k, pts in enumerate(pieces):
            pts = ensure_ccw(pts)
            c = poly_centroid(pts)
            local = [(x - c[0], y - c[1]) for x, y in pts]
            n = self._new_obj("poly", {"pts": local}, c, 0.0, color=color, label="Polygon", props=props,
                              fixed=fixed, group=group, insert_at=min(idx + k, len(self.objs)))
            if not fixed:
                rx, ry = c[0] - pos[0], c[1] - pos[1]
                n.body.velocity = (vel[0] - avel * ry, vel[1] + avel * rx)
                n.body.angular_velocity = avel
            new.append(n)
        outlines = [[n.to_world(p) for p in n.geom["pts"]] for n in new]
        for j, side, w in refs:
            target = None
            for n, ol in zip(new, outlines):
                if point_in_poly(w, ol):
                    target = n
                    break
            if target is None:
                if j in self.joints:
                    self.joints.remove(j)
                continue
            if side == "a":
                j.a = target
                j.anchor_a = target.to_local(w)
            else:
                j.b = target
                j.anchor_b = target.to_local(w)
            if j.a is j.b:
                self.joints.remove(j)
                continue
            self._rebuild_joint(j)
        for g, w, ga in grefs:
            target = None
            for n, ol in zip(new, outlines):
                if point_in_poly(w, ol):
                    target = n
                    break
            if target is None:
                self.gadgets.remove(g)
            else:
                g.obj = target
                g.anchor = target.to_local(w)
                g.angle = ga - target.body.angle
        return new

    # -- simulation -----------------------------------------------------------
    def step(self, dt):
        for g in self.gadgets:
            if g.kind == "thruster" and g.props.get("on", True) and g.obj is not None and not g.obj.fixed:
                f = g.props.get("force", 0.0) * M
                g.obj.body.apply_force_at_local_point((math.cos(g.angle) * f, math.sin(g.angle) * f), g.anchor)
        self.space.step(dt)

    def sample_tracers(self):
        now = time.monotonic()

        # Limpiar puntos vencidos cada 250 ms, no en cada fotograma.
        prune_expired = (
            now - self._last_tracer_prune >= TRAIL_PRUNE_INTERVAL
        )

        if prune_expired:
            self._last_tracer_prune = now

        for g in self.gadgets:
            if g.kind != "tracer" or g.obj is None:
                continue

            duration = max(
                0.1, float(g.props.get("trail_duration", 5.0))
            )

            if prune_expired and g.trail:
                cutoff = now - duration
                first_valid = 0

                # Los puntos están ordenados cronológicamente.
                # Solo recorremos el principio de la lista.
                while (
                    first_valid < len(g.trail)
                    and g.trail[first_valid][0] <= cutoff
                ):
                    first_valid += 1

                if first_valid:
                    del g.trail[:first_valid]

            p = self.gadget_pos(g)

            if not g.trail or vdist(g.trail[-1][1], p) > 1.5:
                g.trail.append((now, p))

                if len(g.trail) > MAX_TRAIL:
                    del g.trail[:len(g.trail) - MAX_TRAIL]

    def clear_trails(self):
        for g in self.gadgets:
            g.trail = []

    def cull(self):
        gone = []
        for o in self.objs:
            x, y = o.body.position
            if not (math.isfinite(x) and math.isfinite(y)) or abs(x) > 8e6 or abs(y) > 8e6:
                gone.append(o)
        for o in gone:
            self.remove_obj(o)
        return gone

    # -- queries ----------------------------------------------------------------
    def pick(self, pt, tol=0.0):
        for o in reversed(self.objs):
            if o.hit(pt, tol):
                return o
        return None

    def objects_at(self, pt, tol=0.0):
        return [o for o in reversed(self.objs) if o.hit(pt, tol)]

    def trace_laser(self, g):
        """Polyline (world points) followed by a laser beam."""
        org = self.gadget_pos(g)
        ang = self.gadget_angle(g)
        d = (math.cos(ang), math.sin(ang))
        cur = org
        pts = [org]
        inside = None
        flt = pymunk.ShapeFilter()
        for _ in range(48):
            far = (cur[0] + d[0] * LASER_RANGE, cur[1] + d[1] * LASER_RANGE)
            if inside is None:
                info = self.space.segment_query_first(cur, far, 0, flt)
                if info is None:
                    pts.append(far)
                    break
                hit = self.shape_owner.get(id(info.shape))
                pt = (info.point[0], info.point[1])
                n = (info.normal[0], info.normal[1])
                if n[0] * d[0] + n[1] * d[1] > 0:
                    n = (-n[0], -n[1])
                pts.append(pt)
                if hit is None:
                    break
                if hit.light == "mirror":
                    d = _reflect(d, n)
                    cur = (pt[0] + d[0] * 0.05, pt[1] + d[1] * 0.05)
                    continue
                if hit.light == "refract" and len(hit.shapes) == 1:
                    nd = _refract(d, n, 1.0 / max(hit.refr, 1.0001))
                    if nd is None:
                        break
                    d = nd
                    inside = hit
                    cur = (pt[0] + d[0] * 0.05, pt[1] + d[1] * 0.05)
                    continue
                break
            else:
                hits = self.space.segment_query(far, cur, 0, flt)
                cand = [h for h in hits if self.shape_owner.get(id(h.shape)) is inside]
                if not cand:
                    break
                h = max(cand, key=lambda x: x.alpha)
                pt = (h.point[0], h.point[1])
                n = (h.normal[0], h.normal[1])
                if n[0] * d[0] + n[1] * d[1] > 0:
                    n = (-n[0], -n[1])
                pts.append(pt)
                nd = _refract(d, n, max(inside.refr, 1.0001))
                if nd is None:
                    d = _reflect(d, n)
                else:
                    d = nd
                    inside = None
                cur = (pt[0] + d[0] * 0.05, pt[1] + d[1] * 0.05)
        return pts

    # -- serialization ----------------------------------------------------------
    def obj_to_dict(self, o):
        g = {k: ([list(p) for p in v] if k == "pts" else v) for k, v in o.geom.items()}
        d = {"id": o.id, "kind": o.kind, "label": o.label, "pos": list(o.pos()), "angle": float(o.body.angle),
             "color": list(o.color), "density": o.density, "friction": o.friction, "bounce": o.bounce,
             "collide": o.collide, "light": o.light, "refr": o.refr, "group": o.group, "fixed": o.fixed,
             "geom": g}
        if not o.fixed:
            d["vel"] = [o.body.velocity[0], o.body.velocity[1]]
            d["avel"] = float(o.body.angular_velocity)
        return d

    def joint_to_dict(self, j):
        return {"id": j.id, "kind": j.kind, "a": j.a.id, "b": j.b.id if j.b is not None else None,
                "anchor_a": list(j.anchor_a), "anchor_b": list(j.anchor_b), "props": dict(j.props)}

    def gadget_to_dict(self, g):
        props = {k: (list(v) if isinstance(v, tuple) else v) for k, v in g.props.items()}
        return {"id": g.id, "kind": g.kind, "obj": g.obj.id if g.obj is not None else None,
                "anchor": list(g.anchor), "angle": g.angle, "props": props}

    def snapshot(self):
        return {"format": "mecaniq", "version": 2, "settings": self.settings_dict(),
                "next_id": self.next_id, "next_group": self.next_group,
                "objects": [self.obj_to_dict(o) for o in self.objs],
                "joints": [self.joint_to_dict(j) for j in self.joints],
                "gadgets": [self.gadget_to_dict(g) for g in self.gadgets]}

    def _obj_from_dict(self, d, oid=None, offset=(0.0, 0.0)):
        g = {k: ([tuple(p) for p in v] if k == "pts" else v) for k, v in d["geom"].items()}
        pos = (d["pos"][0] + offset[0], d["pos"][1] + offset[1])
        props = {"density": float(d.get("density", 1.0)), "friction": float(d.get("friction", 0.5)),
                 "bounce": float(d.get("bounce", 0.5)), "collide": bool(d.get("collide", True)),
                 "light": d.get("light", "absorb"), "refr": float(d.get("refr", 1.5))}
        fixed = bool(d.get("fixed", False))
        o = self._new_obj(d["kind"], g, pos, float(d.get("angle", 0.0)), color=d.get("color"),
                          label=d.get("label", ""), props=props, fixed=fixed,
                          oid=oid if oid is not None else d.get("id"), group=int(d.get("group", 0)))
        if not o.fixed:
            v = d.get("vel", (0.0, 0.0))
            o.body.velocity = (v[0], v[1])
            o.body.angular_velocity = float(d.get("avel", 0.0))
        return o

    def _joint_from_dict(self, d, idmap, jid=None, offset=(0.0, 0.0)):
        a = idmap.get(d["a"])
        b = idmap.get(d["b"]) if d.get("b") is not None else None
        if a is None or (d.get("b") is not None and b is None):
            return None
        ab = d["anchor_b"]
        if b is None:
            ab = (ab[0] + offset[0], ab[1] + offset[1])
        props = dict(d.get("props", {}))
        j = Joint(jid if jid is not None else d["id"], d["kind"], a, b, tuple(d["anchor_a"]), tuple(ab), props)
        self.next_id = max(self.next_id, j.id + 1)
        for k, v in default_joint_props(j.kind).items():
            j.props.setdefault(k, v)
        self.joints.append(j)
        self._rebuild_joint(j)
        return j

    def _gadget_from_dict(self, d, idmap, gid=None, offset=(0.0, 0.0)):
        obj = idmap.get(d["obj"]) if d.get("obj") is not None else None
        if d.get("obj") is not None and obj is None:
            return None
        anchor = tuple(d["anchor"])
        angle = d.get("angle", 0.0)
        if obj is None:
            anchor = (anchor[0] + offset[0], anchor[1] + offset[1])
        props = {k: (tuple(v) if isinstance(v, list) else v) for k, v in d.get("props", {}).items()}
        for k, v in default_gadget_props(d["kind"]).items():
            props.setdefault(k, v)
        g = Gadget(gid if gid is not None else d["id"], d["kind"], obj, anchor, angle, props)
        self.next_id = max(self.next_id, g.id + 1)
        self.gadgets.append(g)
        return g

    def restore(self, data):
        self.clear()
        self.load_settings(data.get("settings", {}))
        self.next_id = int(data.get("next_id", 1))
        self.next_group = int(data.get("next_group", 0))
        for d in data.get("objects", []):
            self._obj_from_dict(d)
        idmap = {o.id: o for o in self.objs}
        for d in data.get("joints", []):
            self._joint_from_dict(d, idmap)
        for d in data.get("gadgets", []):
            self._gadget_from_dict(d, idmap)

    def export_subset(self, objs):
        ids = {o.id for o in objs}
        return {"objects": [self.obj_to_dict(o) for o in objs],
                "joints": [self.joint_to_dict(j) for j in self.joints
                           if j.a.id in ids and (j.b is None or j.b.id in ids)],
                "gadgets": [self.gadget_to_dict(g) for g in self.gadgets
                            if g.obj is not None and g.obj.id in ids]}

    def import_subset(self, clip, offset):
        idmap = {}
        created = []

        # MECANIQ_DUPLICATE_CHAIN_GROUPS
        # Cada cadena copiada obtiene un grupo nuevo, distinto
        # del original y de las demás cadenas de la escena.
        group_map = {}

        current_max = max(
            (int(getattr(obj, "group", 0)) for obj in self.objs),
            default=0
        )
        self.next_group = max(int(self.next_group), current_max)

        for d in clip["objects"]:
            obj_data = d

            if d.get("kind") == "link":
                original_group = int(d.get("group", 0))

                if original_group != 0:
                    if original_group not in group_map:
                        self.next_group += 1
                        group_map[original_group] = self.next_group

                    # Copia el diccionario para no modificar el portapapeles.
                    obj_data = dict(d)
                    obj_data["group"] = group_map[original_group]

            o = self._obj_from_dict(
                obj_data,
                oid=self._new_id(),
                offset=offset
            )
            idmap[d["id"]] = o
            created.append(o)

        for d in clip["joints"]:
            self._joint_from_dict(
                d, idmap, jid=self._new_id(), offset=offset
            )

        for d in clip["gadgets"]:
            self._gadget_from_dict(
                d, idmap, gid=self._new_id(), offset=offset
            )

        return created


# -----------------------------------------------------------------------------
# Drawing helpers
# -----------------------------------------------------------------------------
def _ipts(pts):
    return [(int(round(x)), int(round(y))) for x, y in pts]


def _in_range(pts, lim=30000):
    for x, y in pts:
        if abs(x) > lim or abs(y) > lim:
            return False
    return True


def fill_poly(surf, color, pts):
    pts = _ipts(pts)
    if len(pts) < 3:
        return
    if _in_range(pts):
        gfxdraw.filled_polygon(surf, pts, color)
    else:
        pygame.draw.polygon(surf, color, pts)


def outline_poly(surf, color, pts, width=1):
    pts = _ipts(pts)
    if len(pts) < 3:
        return
    if width <= 1 and _in_range(pts):
        gfxdraw.aapolygon(surf, pts, color)
    else:
        pygame.draw.polygon(surf, color, pts, max(1, int(width)))


def draw_circle(surf, color, c, r, outline=None, width=1):
    x, y = int(round(c[0])), int(round(c[1]))
    r = max(1, int(round(r)))
    w, h = surf.get_size()
    if x + r < 0 or x - r > w or y + r < 0 or y - r > h:
        return
    if r > 1500:
        n = int(clamp(r / 10.0, 96, 720))
        pts = [(c[0] + math.cos(a * 2 * math.pi / n) * r, c[1] + math.sin(a * 2 * math.pi / n) * r) for a in range(n)]
        if color is not None:
            clipped = clip_poly_rect(pts, -5, -5, w + 5, h + 5)
            if len(clipped) >= 3:
                fill_poly(surf, color, clipped)
        edge = outline if outline is not None else None
        if edge is not None:
            for i in range(n):
                seg = clip_segment(pts[i], pts[(i + 1) % n], -5, -5, w + 5, h + 5)
                if seg:
                    pygame.draw.line(surf, edge, seg[0], seg[1], max(1, int(width)))
        return
    if color is not None:
        gfxdraw.filled_circle(surf, x, y, r, color)
        if outline is None:
            gfxdraw.aacircle(surf, x, y, r, color)
    if outline is not None:
        if width <= 1:
            gfxdraw.aacircle(surf, x, y, r, outline)
        else:
            pygame.draw.circle(surf, outline, (x, y), r, int(width))


def draw_line(surf, color, a, b, w=1.0, caps=False):
    if w <= 1.5:
        if _in_range([a, b]):
            pygame.draw.aaline(surf, color, a, b)
        else:
            pygame.draw.line(surf, color, a, b, 1)
        return
    dx, dy = b[0] - a[0], b[1] - a[1]
    ln = math.hypot(dx, dy)
    if ln < 1e-6:
        if caps:
            draw_circle(surf, color, a, w / 2.0)
        return
    nx, ny = -dy / ln * w / 2.0, dx / ln * w / 2.0
    pts = [(a[0] + nx, a[1] + ny), (b[0] + nx, b[1] + ny), (b[0] - nx, b[1] - ny), (a[0] - nx, a[1] - ny)]
    if _in_range(pts):
        fill_poly(surf, color, pts)
        outline_poly(surf, color, pts)
    else:
        pygame.draw.line(surf, color, a, b, int(w))
    if caps:
        draw_circle(surf, color, a, w / 2.0)
        draw_circle(surf, color, b, w / 2.0)


def draw_polyline(surf, color, pts, w=1.0, caps=True):
    for i in range(len(pts) - 1):
        draw_line(surf, color, pts[i], pts[i + 1], w, caps)


def draw_arrow(surf, color, a, b, w=2.0, head=9.0):
    ln = math.hypot(b[0] - a[0], b[1] - a[1])
    if ln < 2:
        return
    ang = math.atan2(b[1] - a[1], b[0] - a[0])
    h = min(head, ln * 0.6)
    base = (b[0] - math.cos(ang) * h * 0.8, b[1] - math.sin(ang) * h * 0.8)
    draw_line(surf, color, a, base, w)
    arrowhead(surf, color, b, ang + math.pi, h)


def arrowhead(surf, color, tip, back_angle, size):
    """Triangle with its tip at ``tip``, opening towards ``back_angle``."""
    a1, a2 = back_angle + 0.42, back_angle - 0.42
    pts = [tip, (tip[0] + math.cos(a1) * size, tip[1] + math.sin(a1) * size),
           (tip[0] + math.cos(a2) * size, tip[1] + math.sin(a2) * size)]
    fill_poly(surf, color, pts)
    outline_poly(surf, color, pts)


_SHADOWS: dict = {}


def draw_panel(surf, rect, radius=8, fill=None, border=None, shadow=True):
    rect = pygame.Rect(rect)
    if shadow:
        key = (rect.w, rect.h, radius)
        sh = _SHADOWS.get(key)
        if sh is None:
            if len(_SHADOWS) > 60:
                _SHADOWS.clear()
            sh = pygame.Surface((rect.w + 16, rect.h + 16), pygame.SRCALPHA)
            for i in range(6):
                pygame.draw.rect(sh, (0, 0, 0, 8 + 7 * i), (i, i + 2, rect.w + 16 - 2 * i, rect.h + 12 - 2 * i),
                                 border_radius=radius + 6 - i)
            _SHADOWS[key] = sh
        surf.blit(sh, (rect.x - 8, rect.y - 6))
    pygame.draw.rect(surf, fill or UI["panel"], rect, border_radius=radius)
    pygame.draw.rect(surf, border or UI["border"], rect, 1, border_radius=radius)


_FONTS: dict = {}
_TEXTS: dict = {}
FONT_NAMES = "dejavusans,notosans,liberationsans,arial,helvetica,sans"


def get_font(size, bold=False):
    key = (size, bold)
    f = _FONTS.get(key)
    if f is None:
        try:
            f = pygame.font.SysFont(FONT_NAMES, size, bold=bold)
        except Exception:
            f = pygame.font.Font(None, size + 4)
        _FONTS[key] = f
    return f


def render_text(s, size, color, bold=False):
    key = (s, size, tuple(color), bold)
    surf = _TEXTS.get(key)
    if surf is None:
        if len(_TEXTS) > 800:
            _TEXTS.clear()
        surf = get_font(size, bold).render(s if s else " ", True, color)
        _TEXTS[key] = surf
    return surf


def text_width(s, size=13, bold=False):
    return render_text(s, size, (0, 0, 0), bold).get_width()


def draw_text(surf, s, pos, size=13, color=None, bold=False, anchor="tl"):
    img = render_text(str(s), size, color or UI["text"], bold)
    r = img.get_rect()
    setattr(r, {"tl": "topleft", "tc": "midtop", "tr": "topright", "ml": "midleft", "mc": "center",
                "mr": "midright", "bl": "bottomleft", "bc": "midbottom", "br": "bottomright"}[anchor],
            (int(pos[0]), int(pos[1])))
    surf.blit(img, r)
    return r


def fit_text(s, width, size=13, bold=False):
    if text_width(s, size, bold) <= width:
        return s
    while len(s) > 1 and text_width(s + "...", size, bold) > width:
        s = s[:-1]
    return s + "..."


# -----------------------------------------------------------------------------
# Procedural icons (all original artwork)
# -----------------------------------------------------------------------------
INK = (44, 54, 70)
BLUE = (47, 128, 224)
RED = (222, 72, 72)
GREEN = (46, 170, 98)
ORANGE = (240, 150, 40)
YELLOW = (250, 205, 70)
GRAY = (140, 150, 164)


def _ln(s, col, a, b, w=2):
    draw_line(s, col, a, b, w)


def icon_move(s, cx, cy, u, col):
    for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
        tip = (cx + dx * u * 0.95, cy + dy * u * 0.95)
        _ln(s, col, (cx, cy), (cx + dx * u * 0.6, cy + dy * u * 0.6), 2)
        arrowhead(s, col, tip, math.atan2(-dy, -dx), u * 0.5)


def icon_drag(s, cx, cy, u, col):
    p = [(0, -1), (0, 0.8), (0.28, 0.5), (0.55, 1.05), (0.8, 0.92), (0.55, 0.38), (0.95, 0.38)]
    pts = [(cx + (x - 0.2) * u, cy + (y - 0.1) * u) for x, y in p]
    fill_poly(s, (255, 255, 255), pts)
    outline_poly(s, col, pts)
    pygame.draw.polygon(s, col, _ipts(pts), 2)
    for i in range(3):
        _ln(s, BLUE, (cx - u * 1.0, cy - u * (0.5 - i * 0.45)), (cx - u * 0.5, cy - u * (0.5 - i * 0.45)), 2)


def icon_rotate(s, cx, cy, u, col):
    r = u * 0.78
    pygame.draw.arc(s, col, pygame.Rect(int(cx - r), int(cy - r), int(2 * r), int(2 * r)), 0.5, 5.3, 2)
    ex, ey = cx + math.cos(0.5) * r, cy - math.sin(0.5) * r
    arrowhead(s, col, (ex + 1, ey - 1), math.pi * 1.05, u * 0.6)
    draw_circle(s, BLUE, (cx, cy), u * 0.2)


def icon_scale(s, cx, cy, u, col):
    pygame.draw.rect(s, col, (int(cx - u), int(cy), int(u), int(u)), 2)
    pygame.draw.rect(s, BLUE, (int(cx - u * 0.1), int(cy - u), int(u * 1.1), int(u * 1.1)), 2)
    _ln(s, RED, (cx - u * 0.2, cy + u * 0.2), (cx + u * 0.7, cy - u * 0.7), 2)
    arrowhead(s, RED, (cx + u * 0.9, cy - u * 0.9), math.atan2(1, -1), u * 0.45)


def icon_cut(s, cx, cy, u, col):
    pygame.draw.rect(s, col, (int(cx - u * 0.9), int(cy - u * 0.6), int(u * 1.8), int(u * 1.3)), 2)
    for i in range(5):
        t0, t1 = i / 5.0, (i + 0.55) / 5.0
        a = (cx - u * 1.0 + t0 * u * 2, cy + u * 1.0 - t0 * u * 2)
        b = (cx - u * 1.0 + t1 * u * 2, cy + u * 1.0 - t1 * u * 2)
        _ln(s, RED, a, b, 2)


def icon_polygon(s, cx, cy, u, col):
    pts = [(cx - u * 0.9, cy + u * 0.5), (cx - u * 0.5, cy - u * 0.8), (cx + u * 0.4, cy - u * 0.6),
           (cx + u * 0.95, cy + u * 0.1), (cx + u * 0.2, cy + u * 0.9)]
    fill_poly(s, (170, 205, 245), pts)
    outline_poly(s, col, pts)
    pygame.draw.polygon(s, col, _ipts(pts), 2)
    for p in pts:
        draw_circle(s, (255, 255, 255), p, 2.4, col)


def icon_brush(s, cx, cy, u, col):
    pts = [(cx - u * 0.95 + i * u * 0.25, cy + math.sin(i * 0.9) * u * 0.45 + u * 0.1) for i in range(9)]
    draw_polyline(s, ORANGE, pts, max(3, u * 0.5), True)
    draw_polyline(s, col, pts[-3:], 1.5, False)


def icon_box(s, cx, cy, u, col):
    r = pygame.Rect(int(cx - u * 0.9), int(cy - u * 0.75), int(u * 1.8), int(u * 1.5))
    pygame.draw.rect(s, (246, 196, 96), r)
    pygame.draw.rect(s, col, r, 2)


def icon_circle(s, cx, cy, u, col):
    draw_circle(s, (130, 200, 150), (cx, cy), u * 0.92)
    draw_circle(s, None, (cx, cy), u * 0.92, col, 2)
    _ln(s, col, (cx, cy), (cx + u * 0.62, cy - u * 0.62), 2)


def icon_gear(s, cx, cy, u, col):
    pts = [(cx + x * u * 0.82, cy + y * u * 0.82) for x, y in gear_outline(1.0, 8)]
    fill_poly(s, (178, 188, 204), pts)
    outline_poly(s, col, pts)
    pygame.draw.polygon(s, col, _ipts(pts), 2)
    draw_circle(s, (255, 255, 255), (cx, cy), u * 0.28, col, 2)


def icon_plane(s, cx, cy, u, col):
    _ln(s, col, (cx - u, cy - u * 0.2), (cx + u, cy - u * 0.2), 3)
    for i in range(5):
        x = cx - u * 0.9 + i * u * 0.45
        _ln(s, GRAY, (x, cy), (x - u * 0.35, cy + u * 0.7), 2)


def icon_chain(s, cx, cy, u, col):
    pygame.draw.rect(s, col, (int(cx - u), int(cy - u * 0.55), int(u * 1.3), int(u * 0.9)), 2, border_radius=int(u * 0.45))
    pygame.draw.rect(s, BLUE, (int(cx - u * 0.3), int(cy - u * 0.35), int(u * 1.3), int(u * 0.9)), 2, border_radius=int(u * 0.45))


def icon_spring(s, cx, cy, u, col):
    pts = [(cx - u, cy)]
    n = 6
    for i in range(n):
        pts.append((cx - u * 0.7 + i * u * 1.4 / (n - 1), cy + (u * 0.6 if i % 2 else -u * 0.6)))
    pts.append((cx + u, cy))
    draw_polyline(s, col, pts, 2, False)
    draw_circle(s, col, pts[0], 2.5)
    draw_circle(s, col, pts[-1], 2.5)


def icon_fixate(s, cx, cy, u, col):
    pygame.draw.rect(s, (230, 234, 240), (int(cx - u * 0.9), int(cy - u * 0.2), int(u * 1.8), int(u * 0.9)))
    pygame.draw.rect(s, col, (int(cx - u * 0.9), int(cy - u * 0.2), int(u * 1.8), int(u * 0.9)), 2)
    _ln(s, RED, (cx - u * 0.45, cy - u * 0.75), (cx + u * 0.45, cy + u * 0.35), 3)
    _ln(s, RED, (cx + u * 0.45, cy - u * 0.75), (cx - u * 0.45, cy + u * 0.35), 3)


def icon_hinge(s, cx, cy, u, col):
    _ln(s, GRAY, (cx - u, cy + u * 0.5), (cx + u * 0.2, cy - u * 0.5), 4)
    _ln(s, GRAY, (cx - u * 0.2, cy + u * 0.5), (cx + u, cy - u * 0.5), 4)
    draw_circle(s, (255, 255, 255), (cx, cy), u * 0.45, col, 2)
    draw_circle(s, col, (cx, cy), u * 0.15)


def icon_tracer(s, cx, cy, u, col):
    for i in range(7):
        x = cx - u + i * u * 0.33
        draw_circle(s, BLUE, (x, cy + u * 0.4 - math.sin(i * 0.55) * u * 0.8), 1.8)
    pts = [(cx + u * 0.9, cy - u * 0.9), (cx + u * 0.3, cy - u * 0.3), (cx + u * 0.5, cy - u * 0.1), (cx + u * 1.0, cy - u * 0.7)]
    fill_poly(s, RED, pts)


def icon_thruster(s, cx, cy, u, col):
    pygame.draw.rect(s, GRAY, (int(cx - u * 0.35), int(cy - u * 0.9), int(u * 0.7), int(u * 0.8)))
    pygame.draw.rect(s, col, (int(cx - u * 0.35), int(cy - u * 0.9), int(u * 0.7), int(u * 0.8)), 2)
    fill_poly(s, ORANGE, [(cx - u * 0.45, cy - u * 0.05), (cx + u * 0.45, cy - u * 0.05), (cx, cy + u * 1.0)])
    fill_poly(s, YELLOW, [(cx - u * 0.2, cy - u * 0.05), (cx + u * 0.2, cy - u * 0.05), (cx, cy + u * 0.55)])


def icon_laser(s, cx, cy, u, col):
    pygame.draw.rect(s, col, (int(cx - u), int(cy - u * 0.4), int(u * 0.8), int(u * 0.8)))
    _ln(s, RED, (cx - u * 0.2, cy), (cx + u, cy), 3)
    draw_circle(s, (255, 150, 150), (cx + u * 0.9, cy), 2.5)


def icon_play(s, cx, cy, u, col):
    fill_poly(s, col, [(cx - u * 0.6, cy - u * 0.85), (cx - u * 0.6, cy + u * 0.85), (cx + u * 0.9, cy)])


def icon_pause(s, cx, cy, u, col):
    pygame.draw.rect(s, col, (int(cx - u * 0.7), int(cy - u * 0.8), int(u * 0.5), int(u * 1.6)))
    pygame.draw.rect(s, col, (int(cx + u * 0.2), int(cy - u * 0.8), int(u * 0.5), int(u * 1.6)))


def icon_reset(s, cx, cy, u, col):
    r = u * 0.75
    pygame.draw.arc(s, col, pygame.Rect(int(cx - r), int(cy - r), int(2 * r), int(2 * r)), 0.2, 5.2, 2)
    arrowhead(s, col, (cx + r * math.cos(0.2) + 1, cy - r * math.sin(0.2)), math.pi * 0.35, u * 0.6)
    pygame.draw.rect(s, col, (int(cx - u * 0.2), int(cy - u * 0.2), int(u * 0.4), int(u * 0.4)))


def icon_undo(s, cx, cy, u, col):
    r = u * 0.7
    pygame.draw.arc(s, col, pygame.Rect(int(cx - r), int(cy - r * 0.6), int(2 * r), int(2 * r)), 0.0, 2.9, 2)
    arrowhead(s, col, (cx - r - 1, cy + r * 0.4), math.pi * 0.5 + 0.3, u * 0.6)


def icon_redo(s, cx, cy, u, col):
    r = u * 0.7
    pygame.draw.arc(s, col, pygame.Rect(int(cx - r), int(cy - r * 0.6), int(2 * r), int(2 * r)), 0.25, math.pi, 2)
    arrowhead(s, col, (cx + r + 1, cy + r * 0.4), math.pi * 0.5 - 0.3, u * 0.6)


def _magnifier(s, cx, cy, u, col):
    draw_circle(s, (255, 255, 255), (cx - u * 0.15, cy - u * 0.15), u * 0.62, col, 2)
    _ln(s, col, (cx + u * 0.3, cy + u * 0.3), (cx + u * 0.9, cy + u * 0.9), 3)


def icon_zoom_in(s, cx, cy, u, col):
    _magnifier(s, cx, cy, u, col)
    _ln(s, col, (cx - u * 0.45, cy - u * 0.15), (cx + u * 0.15, cy - u * 0.15), 2)
    _ln(s, col, (cx - u * 0.15, cy - u * 0.45), (cx - u * 0.15, cy + u * 0.15), 2)


def icon_zoom_out(s, cx, cy, u, col):
    _magnifier(s, cx, cy, u, col)
    _ln(s, col, (cx - u * 0.45, cy - u * 0.15), (cx + u * 0.15, cy - u * 0.15), 2)


def icon_fit(s, cx, cy, u, col):
    for sx in (-1, 1):
        for sy in (-1, 1):
            c = (cx + sx * u * 0.85, cy + sy * u * 0.85)
            _ln(s, col, c, (c[0] - sx * u * 0.5, c[1]), 2)
            _ln(s, col, c, (c[0], c[1] - sy * u * 0.5), 2)


def icon_gravity(s, cx, cy, u, col):
    draw_circle(s, (190, 215, 245), (cx, cy - u * 0.5), u * 0.38, col, 2)
    draw_arrow(s, col, (cx, cy - u * 0.1), (cx, cy + u * 0.95), 2, u * 0.7)
    _ln(s, col, (cx - u * 0.6, cy + u * 1.0), (cx + u * 0.6, cy + u * 1.0), 2)


def icon_grid(s, cx, cy, u, col):
    for i in (-0.45, 0.45):
        _ln(s, col, (cx + i * u, cy - u * 0.95), (cx + i * u, cy + u * 0.95), 2)
        _ln(s, col, (cx - u * 0.95, cy + i * u), (cx + u * 0.95, cy + i * u), 2)


def icon_vectors(s, cx, cy, u, col):
    draw_circle(s, col, (cx - u * 0.6, cy + u * 0.5), u * 0.25)
    draw_arrow(s, RED, (cx - u * 0.6, cy + u * 0.5), (cx + u * 0.9, cy - u * 0.7), 2, u * 0.7)


def icon_air(s, cx, cy, u, col):
    for i, off in enumerate((-0.6, 0.0, 0.6)):
        _ln(s, col, (cx - u * 0.9, cy + off * u), (cx + u * (0.5 - 0.15 * i), cy + off * u), 2)
        pygame.draw.arc(s, col, pygame.Rect(int(cx + u * (0.2 - 0.15 * i)), int(cy + off * u - u * 0.3), int(u * 0.6), int(u * 0.6)), -1.6, 1.6, 2)


ICONS = {
    "move": icon_move, "drag": icon_drag, "rotate": icon_rotate, "scale": icon_scale, "cut": icon_cut,
    "polygon": icon_polygon, "brush": icon_brush, "box": icon_box, "circle": icon_circle, "gear": icon_gear,
    "plane": icon_plane, "chain": icon_chain, "spring": icon_spring, "fixate": icon_fixate,
    "hinge": icon_hinge, "tracer": icon_tracer, "thruster": icon_thruster, "laser": icon_laser,
    "play": icon_play, "pause": icon_pause, "reset": icon_reset, "undo": icon_undo, "redo": icon_redo,
    "zoom_in": icon_zoom_in, "zoom_out": icon_zoom_out, "fit": icon_fit, "gravity": icon_gravity,
    "grid": icon_grid, "vectors": icon_vectors, "air": icon_air,
}


def draw_icon(surf, name, cx, cy, u=11, color=INK):
    fn = ICONS.get(name)
    if fn:
        fn(surf, cx, cy, u, color)


def clip_segment(a, b, x0, y0, x1, y1):
    """Liang-Barsky clipping of segment ab to a rectangle; returns (p, q) or None."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    t0, t1 = 0.0, 1.0
    for p, q in ((-dx, a[0] - x0), (dx, x1 - a[0]), (-dy, a[1] - y0), (dy, y1 - a[1])):
        if abs(p) < 1e-12:
            if q < 0:
                return None
            continue
        r = q / p
        if p < 0:
            if r > t1:
                return None
            t0 = max(t0, r)
        else:
            if r < t0:
                return None
            t1 = min(t1, r)
    return ((a[0] + t0 * dx, a[1] + t0 * dy), (a[0] + t1 * dx, a[1] + t1 * dy))


class Col:
    """Vertical layout helper for panels. With draw=False it only measures."""

    def __init__(self, app, x, y, w, draw=True):
        self.app, self.x, self.y0, self.y, self.w, self.draw = app, x, y, y, w, draw

    def height(self):
        return self.y - self.y0

    def gap(self, h=6):
        self.y += h

    def text(self, s, size=12, color=None, bold=False, h=None, wrap=False):
        lines = [s]
        if wrap:
            lines, cur = [], ""
            for word in s.split():
                if text_width((cur + " " + word).strip(), size, bold) > self.w:
                    lines.append(cur)
                    cur = word
                else:
                    cur = (cur + " " + word).strip()
            lines.append(cur)
        for ln in lines:
            if self.draw:
                draw_text(self.app.screen, ln, (self.x + 2, self.y), size, color or UI["text"], bold)
            self.y += h if h else size + 6

    def slider(self, label, value, lo, hi, setter, fmt="{:.2f}", log=False, integer=False, undo=True):
        if self.draw:
            self.app.ui_slider((self.x, self.y, self.w, 38), label, value, lo, hi, setter, fmt, log, integer, undo)
        self.y += 40

    def check(self, label, value, cb, enabled=True):
        if self.draw:
            self.app.ui_check((self.x, self.y, self.w, 24), label, value, cb, enabled)
        self.y += 26

    def chips(self, items, per_row=3):
        gap = 4
        cw = (self.w - gap * (per_row - 1)) // per_row
        for i, (label, cb, active) in enumerate(items):
            row, colno = divmod(i, per_row)
            if self.draw:
                r = pygame.Rect(self.x + colno * (cw + gap), self.y + row * 30, cw, 26)
                self.app.ui_button(r, cb, label=label, active=active, size=12)
        rows = (len(items) + per_row - 1) // per_row
        self.y += rows * 30

    def swatches(self, colors, cb, current=None, per_row=8):
        cell = self.w // per_row
        for i, c in enumerate(colors):
            row, colno = divmod(i, per_row)
            if self.draw:
                r = pygame.Rect(self.x + colno * cell, self.y + row * cell, cell - 3, cell - 3)
                pygame.draw.rect(self.app.screen, c, r, border_radius=5)
                chosen = current is not None and tuple(current) == tuple(c)
                pygame.draw.rect(self.app.screen, UI["accent"] if chosen else UI["border"], r, 2 if chosen else 1,
                                 border_radius=5)
                self.app.add_hit(r, "btn", (lambda c=c: cb(c)))
        self.y += ((len(colors) + per_row - 1) // per_row) * cell + 4

    def buttons(self, items):
        gap = 6
        bw = (self.w - gap * (len(items) - 1)) // len(items)
        if self.draw:
            for i, (label, cb, enabled) in enumerate(items):
                self.app.ui_button(pygame.Rect(self.x + i * (bw + gap), self.y, bw, 30), cb, label=label,
                                   enabled=enabled, size=13)
        self.y += 36


HELP_LINES = [
    "Space: run / pause          Ctrl+Z / Ctrl+Y: undo / redo",
    "Tools: M move, D drag, E rotate, R scale, T cut, P polygon, B brush, X box, C circle,",
    "       G gear, A plane, N chain, S spring, F fixate, H hinge, Q tracer, O thruster, L laser",
    "Mouse wheel: zoom        Middle or right drag: pan        Right click: context menu",
    "Shift + drag (Scale): proportional      Ctrl + drag (Scale): whole multiples",
    "Shift + click (Polygon): straight edges, Enter closes      Shift + click: add to selection",
    "Ctrl+C / Ctrl+V / Ctrl+D: copy / paste / clone      Ctrl+A: select all      Del: delete",
    "K: fix / release the selection      0-4: materials      I: velocity vectors",
    "[ and ]: gravity down / up      Tab: properties panel      Home: fit view",
    "Ctrl+N new, Ctrl+O open, Ctrl+S save, F5 quick save, F9 quick load, Ctrl+Q quit",
]


# -----------------------------------------------------------------------------
# Tools
# -----------------------------------------------------------------------------
TOOLS = [
    ("move", "Move", "m"), ("drag", "Drag", "d"), ("rotate", "Rotate", "e"), ("scale", "Scale", "r"),
    ("cut", "Cut", "t"), None,
    ("polygon", "Polygon", "p"), ("brush", "Brush", "b"), ("box", "Box", "x"), ("circle", "Circle", "c"),
    ("gear", "Gear", "g"), ("plane", "Plane", "a"), None,
    ("chain", "Chain", "n"), ("spring", "Spring", "s"), ("fixate", "Fixate", "f"), ("hinge", "Hinge", "h"),
    ("tracer", "Tracer", "q"), ("thruster", "Thruster", "o"), ("laser", "Laser pen", "l"),
]
TOOL_KEYS = {ord(t[2]): t[0] for t in TOOLS if t}
TOOL_NAMES = {t[0]: t[1] for t in TOOLS if t}
TOOL_HINTS = {
    "move": "Move: click to select, drag to move, drag empty space to box-select (Shift adds).",
    "drag": "Drag: grab objects and pull them with a force while the simulation runs.",
    "rotate": "Rotate: drag an object around its centre (Shift snaps to 15 degrees).",
    "scale": "Scale: drag an object to stretch it. Shift = proportional, Ctrl = whole multiples.",
    "cut": "Cut: draw a line completely through an object to split it.",
    "polygon": "Polygon: draw freehand and release to close. Hold Shift for straight edges (Enter closes).",
    "brush": "Brush: paint a solid stroke.",
    "box": "Box: drag from corner to corner. Hold Shift for a square.",
    "circle": "Circle: drag out from the centre.",
    "gear": "Gear: drag out from the centre. It gets an axle automatically.",
    "plane": "Plane: drag a line; the solid side is on the right of the drag direction.",
    "chain": "Chain: draw a path. Ends attach to objects, or to the background if enabled.",
    "spring": "Spring: press on one object (or the background), drag, release on another.",
    "fixate": "Fixate: click an object to weld it to the object behind it, or to the background.",
    "hinge": "Hinge: click to pin an object to the one behind it, or to the background.",
    "tracer": "Tracer: click an object to draw the path of that point.",
    "thruster": "Thruster: press on an object and drag to set the push direction.",
    "laser": "Laser pen: press and drag to aim. Set object light (mirror / refract) in the panel.",
}
CREATE_TOOLS = {"polygon", "brush", "box", "circle", "gear", "plane", "chain", "spring", "cut", "thruster", "laser"}
POINT_TOOLS = {"fixate", "hinge", "tracer"}


def mi(label, cb=None, key="", checked=None, enabled=True, sub=None):
    return {"label": label, "cb": cb, "key": key, "checked": checked, "enabled": enabled, "sub": sub}


SEP = {"sep": True}


class Mecaniq:
    def __init__(self, size=(1280, 780)):
        pygame.init()
        pygame.display.set_caption("Mecaniq - 2D Physics Lab")
        self.screen = pygame.display.set_mode(size, pygame.RESIZABLE)
        self.clock = pygame.time.Clock()
        self.world = World()
        self.mouse_body = pymunk.Body(body_type=pymunk.Body.KINEMATIC)
        self.world.space.add(self.mouse_body)
        self.mouse_joint = None

        self.running = True
        self.paused = True
        self.tool = "move"
        self.zoom = DEFAULT_ZOOM
        self.pan = [size[0] * 0.42, size[1] * 0.68]
        self.sel = []
        self.sel_item = None
        self.drag = None
        self.poly_click = []
        self.pan_drag = None
        self.rdown = None
        self.mouse = (0, 0)
        self.show_grid = False
        self.show_vectors = False
        self.show_trails = True
        self.show_panel = True
        self.scene_name = ""
        self.clip = None
        self.undo_stack = []
        self.redo_stack = []
        self._pending = None
        self.base_snapshot = None
        self.status = ""
        self.status_until = 0.0

        self.hits = []
        self.menus = []
        self.menubar_rects = []
        self.popup = None
        self.popup_rect = None
        self.popup_opener = None
        self.dialog = None
        self.slider_drag = None
        self.panel_rect = None
        self.panel_scroll = 0
        self.panel_max_scroll = 0
        self.hit_clip = None
        self.hover_key = None
        self.hover_since = 0.0
        self.tip = None
        self._cursor = None
        self._bg = None
        self._bg_key = None
        self._trail_layer = None
        self.tool_opts = {"brush_r": 8.0, "gear_teeth": 0, "gear_internal": False,
                          "chain_len": 40.0, "chain_r": 4.0, "chain_pin": True,
                          "spring_k": 40.0, "spring_c": 1.0, "hinge_motor": False, "hinge_speed": 3.0,
                          "thr_force": 20.0}
        self.make_demo()
        self.say(tr("Welcome! Press Space to run the physics. Ctrl+N starts an empty scene."), 7)

    # ------------------------------------------------------------------ helpers
    def say(self, text, secs=4.0):
        self.status = text
        self.status_until = time.time() + secs

    def size(self):
        return self.screen.get_size()

    def shift_down(self):
        return bool(pygame.key.get_mods() & pygame.KMOD_SHIFT)

    def ctrl_down(self):
        return bool(pygame.key.get_mods() & pygame.KMOD_CTRL)

    # ------------------------------------------------------------------ demo
    def make_demo(self):
        w = self.world
        w.add_plane((-1200, 0), (1200, 0))
        for i in range(3):
            w.add_box((-320, -80 * (i + 1)), (-240, -80 * i))
        w.add_circle((-100, -40), 40)
        w.add_polygon([(80, 0), (200, 0), (140, -100)], label="Polygon")
        plank = w.add_box((300, -95), (580, -80))
        w.set_material(plank, "Wood")
        w.add_joint("hinge", plank, None, (440, -88))
        w.add_circle((340, -260), 26)

    # ------------------------------------------------------------------ view
    def w2s(self, p):
        return (p[0] * self.zoom + self.pan[0], p[1] * self.zoom + self.pan[1])

    def s2w(self, p):
        return ((p[0] - self.pan[0]) / self.zoom, (p[1] - self.pan[1]) / self.zoom)

    def zoom_at(self, factor, pt=None):
        W, H = self.size()
        pt = pt or (W / 2.0, H / 2.0)
        before = self.s2w(pt)
        self.zoom = clamp(self.zoom * factor, ZOOM_MIN, ZOOM_MAX)
        self.pan[0] = pt[0] - before[0] * self.zoom
        self.pan[1] = pt[1] - before[1] * self.zoom

    def fit_view(self):
        boxes = [o.bbox() for o in self.world.objs if o.kind != "plane"]
        W, H = self.size()
        if not boxes:
            self.zoom = DEFAULT_ZOOM
            self.pan = [W * 0.42, H * 0.68]
            return
        x0 = min(b[0] for b in boxes)
        y0 = min(b[1] for b in boxes)
        x1 = max(b[2] for b in boxes)
        y1 = max(b[3] for b in boxes)
        aw, ah = max(W - 360, 200), max(H - 180, 200)
        self.zoom = clamp(min(aw / max(x1 - x0, 20.0), ah / max(y1 - y0, 20.0)), ZOOM_MIN, 2.0)
        cx, cy = (x0 + x1) / 2.0, (y0 + y1) / 2.0
        self.pan = [W / 2.0 - cx * self.zoom, H / 2.0 - 10 - cy * self.zoom]

    # ------------------------------------------------------------------ selection
    def prune_selection(self):
        alive = set(id(o) for o in self.world.objs)
        self.sel = [o for o in self.sel if id(o) in alive]
        it = self.sel_item
        if it is not None and it not in self.world.joints and it not in self.world.gadgets:
            self.sel_item = None

    def select_all(self):
        self.sel = list(self.world.objs)
        self.sel_item = None

    def selected_joint(self):
        return self.sel_item if isinstance(self.sel_item, Joint) else None

    def selected_gadget(self):
        return self.sel_item if isinstance(self.sel_item, Gadget) else None

    # ------------------------------------------------------------------ undo / redo
    def _push(self, snap):
        self.undo_stack.append(snap)
        if len(self.undo_stack) > UNDO_LIMIT:
            del self.undo_stack[0]
        self.redo_stack.clear()
        self.base_snapshot = None

    def edit(self, fn):
        """Run an edit; the previous state becomes an undo step if the edit did something."""
        snap = self.world.snapshot()
        result = fn()
        if result:
            self._push(snap)
        return result

    def push_undo(self):
        self._push(self.world.snapshot())

    def begin_edit(self):
        self._pending = self.world.snapshot()

    def touch(self):
        if self._pending is not None:
            self._push(self._pending)
            self._pending = None

    def end_edit(self):
        self._pending = None

    def restore_snapshot(self, snap):
        ids = [o.id for o in self.sel]
        item_id = self.sel_item.id if self.sel_item is not None else None
        self.end_mouse_joint()
        self.world.restore(snap)
        byid = {o.id: o for o in self.world.objs}
        self.sel = [byid[i] for i in ids if i in byid]
        self.sel_item = None
        if item_id is not None:
            for it in self.world.joints + self.world.gadgets:
                if it.id == item_id:
                    self.sel_item = it
                    break

    def do_undo(self):
        if self.drag or not self.undo_stack:
            return
        self.redo_stack.append(self.world.snapshot())
        self.restore_snapshot(self.undo_stack.pop())
        self.say(tr("Undo"))

    def do_redo(self):
        if self.drag or not self.redo_stack:
            return
        self.undo_stack.append(self.world.snapshot())
        self.restore_snapshot(self.redo_stack.pop())
        self.say(tr("Redo"))

    # ------------------------------------------------------------------ play / reset
    def toggle_play(self):
        if self.paused:
            if self.base_snapshot is None:
                self.base_snapshot = self.world.snapshot()
            self.paused = False
            self.say(tr("Simulation running. Space pauses."), 2.5)
        else:
            self.paused = True
            self.say(tr("Paused: build and edit freely."), 2.5)

    def reset_sim(self):
        if self.base_snapshot is None:
            self.say(tr("Nothing to reset: the scene was edited since the simulation started."))
            return
        snap = self.base_snapshot
        self.undo_stack.append(self.world.snapshot())
        self.redo_stack.clear()
        self.restore_snapshot(snap)
        self.base_snapshot = snap
        self.paused = True
        self.world.clear_trails()
        self.say(tr("Scene reset to the moment you pressed play."))

    # ------------------------------------------------------------------ mouse joint (Drag tool)
    def begin_mouse_joint(self, o, wp):
        self.end_mouse_joint()
        body = o.body
        self.mouse_body.position = wp
        j = pymunk.PivotJoint(self.mouse_body, body, (0, 0), o.to_local(wp))
        j.max_force = body.mass * 25000.0
        j.error_bias = (1 - 0.15) ** 60
        j.max_bias = 2500.0
        self.world.space.add(j)
        self.mouse_joint = j

    def end_mouse_joint(self):
        if self.mouse_joint is not None:
            try:
                self.world.space.remove(self.mouse_joint)
            except Exception:
                pass
            self.mouse_joint = None

    # ------------------------------------------------------------------ files
    def scene_files(self):
        try:
            return sorted(p for p in SCENES_DIR.glob("*.json"))
        except OSError:
            return []

    def write_scene(self, path):
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(self.world.snapshot()))
            return True
        except OSError as exc:
            self.say(tr("Save failed: {e}").format(e=exc), 6)
            return False

    def read_scene(self, path):
        try:
            data = json.loads(path.read_text())
        except FileNotFoundError:
            self.say(tr("No saved scene yet. Press F5 to quick-save one first."))
            return False
        except (OSError, ValueError) as exc:
            self.say(tr("Could not load scene: {e}").format(e=exc), 6)
            return False
        if not isinstance(data, dict) or data.get("format") != "mecaniq" or data.get("version") != 2:
            self.say(tr("This file is not a Mecaniq 2.0 scene (old v1 scenes are not compatible)."), 7)
            return False
        self.push_undo()
        try:
            self.restore_snapshot(data)
        except Exception as exc:  # corrupt file: go back to the previous scene
            self.restore_snapshot(self.undo_stack.pop())
            self.say(tr("Could not load scene: {e}").format(e=exc), 6)
            return False
        self.sel, self.sel_item = [], None
        self.paused = True
        self.base_snapshot = None
        self.fit_view()
        return True

    def quick_save(self):
        if self.write_scene(QUICK_PATH):
            self.say(tr("Quick-saved to {p}").format(p=QUICK_PATH))

    def quick_load(self):
        if self.read_scene(QUICK_PATH):
            self.say(tr("Quick-loaded."))

    def new_scene(self):
        self.push_undo()
        self.end_mouse_joint()
        self.world.clear()
        # Start every new scene with the same green ground as the demo.
        self.world.add_plane((-1200, 0), (1200, 0))
        self.sel, self.sel_item = [], None
        self.paused = True
        self.scene_name = ""
        self.say(tr("New empty scene. Ctrl+Z brings the old one back."))

    def open_save_dialog(self):
        self.menus = []
        self.dialog = {"kind": "save", "title": tr("Save scene"), "input": self.scene_name or "scene",
                       "scroll": 0, "sel": None}

    def open_load_dialog(self):
        self.menus = []
        self.dialog = {"kind": "open", "title": tr("Open scene"), "scroll": 0, "sel": None}

    def do_save_named(self, name):
        name = "".join(ch for ch in name.strip() if ch.isalnum() or ch in " _-.()") or "scene"
        if name.lower().endswith(".json"):
            name = name[:-5]
        if self.write_scene(SCENES_DIR / (name + ".json")):
            self.scene_name = name
            self.say(tr("Saved: {n}").format(n=name))
            return True
        return False

    def save_current(self):
        if self.scene_name:
            if self.do_save_named(self.scene_name):
                return
        else:
            self.open_save_dialog()

    def show_info(self, title, lines):
        self.menus = []
        self.dialog = {"kind": "info", "title": title, "lines": lines}

    # ------------------------------------------------------------------ clipboard
    def copy_selection(self):
        if not self.sel:
            return
        self.clip = self.world.export_subset(list(self.sel))
        self.say(tr("Copied {n} object(s).").format(n=len(self.sel)))

    def _paste(self, offset):
        if not self.clip:
            return
        made = self.edit(lambda: self.world.import_subset(self.clip, offset))
        if made:
            self.sel = list(made)
            self.sel_item = None

    def paste_at(self, wp):
        if not self.clip or not self.clip["objects"]:
            return
        pts = [d["pos"] for d in self.clip["objects"]]
        cx = sum(p[0] for p in pts) / len(pts)
        cy = sum(p[1] for p in pts) / len(pts)
        self._paste((wp[0] - cx, wp[1] - cy))

    def paste(self):
        self.paste_at(self.s2w(self.mouse) if self.mouse_in_canvas() else self.s2w(tuple(v / 2 for v in self.size())))

    def clone_selection(self):
        if not self.sel:
            return
        self.clip = self.world.export_subset(list(self.sel))
        off = 24.0 / self.zoom
        self._paste((off, off))

    def mouse_in_canvas(self):
        return not any(h[0].collidepoint(self.mouse) for h in self.hits)

    # ------------------------------------------------------------------ actions
    def delete_selection(self):
        def do():
            did = False
            for o in list(self.sel):
                self.world.remove_obj(o)
                did = True
            it = self.sel_item
            if isinstance(it, Joint):
                self.world.remove_joint(it)
                did = True
            elif isinstance(it, Gadget):
                self.world.remove_gadget(it)
                did = True
            return did
        if self.edit(do):
            self.sel, self.sel_item = [], None

    def set_obj_prop(self, name, value):
        for o in self.sel:
            self.world.set_prop(o, name, value)

    def toggle_obj_prop(self, name):
        if not self.sel:
            return
        target = not getattr(self.sel[0], name)
        self.edit(lambda: [self.world.set_prop(o, name, target) for o in self.sel] or True)

    def apply_material(self, name):
        if not self.sel:
            self.say(tr("Select an object first."))
            return
        self.edit(lambda: [self.world.set_material(o, name) for o in self.sel] or True)
        self.say(tr("Material: {m}").format(m=tr(name)))

    def toggle_fixed(self):
        if not self.sel:
            self.say(tr("Select an object first."))
            return
        target = not all(o.fixed for o in self.sel)
        self.edit(lambda: [self.world.set_fixed(o, target) for o in self.sel] or True)
        self.say(tr("Fixed in place.") if target else tr("Released."))

    def bring_front(self):
        self.edit(lambda: [self.world.bring_front(o) for o in list(self.sel)] or bool(self.sel))

    def send_back(self):
        self.edit(lambda: [self.world.send_back(o) for o in reversed(list(self.sel))] or bool(self.sel))

    def set_palette(self, name):
        self.push_undo()
        self.world.palette = name

    def set_gravity(self, mag=None, direction=None):
        if mag is not None:
            self.world.gravity = clamp(mag, 0.0, 60.0)
        if direction is not None:
            self.world.gdir = clamp(direction, -180.0, 180.0)
        self.world.apply_settings()

    def set_air(self, v):
        self.world.air = clamp(v, 0.0, 10.0)
        self.world.apply_settings()

    def set_speed(self, v):
        self.world.speed = clamp(v, 0.05, 3.0)

    def set_language(self, lang):
        global LANG
        LANG = lang
        _TEXTS.clear()
        self.menus = []
        save_prefs()

    def set_tool(self, name):
        if name == self.tool:
            return
        self.cancel_action()
        self.tool = name
        self.popup = None
        self.say(tr(TOOL_HINTS[name]), 6)

    def cancel_action(self):
        d = self.drag
        if d and d.get("tool") == "move" and not d.get("box"):
            self.end_edit()
        self.end_mouse_joint()
        self.drag = None
        self.poly_click = []

    # ------------------------------------------------------------------ events
    def handle_event(self, e):
        t = e.type
        if t == pygame.QUIT:
            self.running = False
        elif t == pygame.KEYDOWN:
            self.on_key(e)
        elif t == pygame.MOUSEBUTTONDOWN:
            if e.button in (1, 2, 3):      # wheel "buttons" are handled by MOUSEWHEEL only
                self.on_mouse_down(e)
        elif t == pygame.MOUSEBUTTONUP:
            if e.button in (1, 2, 3):
                self.on_mouse_up(e)
        elif t == pygame.MOUSEMOTION:
            self.on_mouse_motion(e)
        elif t == pygame.MOUSEWHEEL:
            self.on_wheel(e)

    def on_wheel(self, e):
        if self.dialog:
            self.dialog["scroll"] = max(0, self.dialog.get("scroll", 0) - e.y)
            return
        if self.menus:
            return
        if self.panel_rect is not None and self.panel_rect.collidepoint(self.mouse):
            self.panel_scroll = int(clamp(self.panel_scroll - e.y * 30, 0, self.panel_max_scroll))
            return
        if not self.mouse_in_canvas():
            return
        self.zoom_at(1.15 ** e.y, self.mouse)

    def on_key(self, e):
        k = e.key
        mods = pygame.key.get_mods()
        ctrl = bool(mods & pygame.KMOD_CTRL)
        shift = bool(mods & pygame.KMOD_SHIFT)
        if self.dialog:
            self.dialog_key(e)
            return
        if k == pygame.K_ESCAPE:
            if self.menus:
                self.menus = []
            elif self.popup:
                self.popup = None
            elif self.drag or self.poly_click:
                self.cancel_action()
            elif self.sel or self.sel_item:
                self.sel, self.sel_item = [], None
            return
        if k == pygame.K_SPACE:
            self.toggle_play()
        elif ctrl and k == pygame.K_z:
            self.do_redo() if shift else self.do_undo()
        elif ctrl and k == pygame.K_y:
            self.do_redo()
        elif ctrl and k == pygame.K_c:
            self.copy_selection()
        elif ctrl and k == pygame.K_v:
            self.paste()
        elif ctrl and k == pygame.K_d:
            self.clone_selection()
        elif ctrl and k == pygame.K_a:
            self.select_all()
        elif ctrl and k == pygame.K_n:
            self.new_scene()
        elif ctrl and k == pygame.K_o:
            self.open_load_dialog()
        elif ctrl and k == pygame.K_s:
            self.save_current()
        elif ctrl and k == pygame.K_q:
            self.running = False
        elif k in (pygame.K_DELETE, pygame.K_BACKSPACE):
            self.delete_selection()
        elif k in (pygame.K_RETURN, pygame.K_KP_ENTER):
            if self.poly_click:
                self.finish_polygon(self.poly_click)
                self.poly_click = []
        elif k == pygame.K_TAB:
            self.show_panel = not self.show_panel
        elif k == pygame.K_HOME:
            self.fit_view()
        elif k == pygame.K_F5:
            self.quick_save()
        elif k == pygame.K_F9:
            self.quick_load()
        elif ctrl:
            return
        elif k == pygame.K_i:
            self.show_vectors = not self.show_vectors
        elif k == pygame.K_k:
            self.toggle_fixed()
        elif k == pygame.K_LEFTBRACKET:
            self.set_gravity(self.world.gravity - 1.0)
        elif k == pygame.K_RIGHTBRACKET:
            self.set_gravity(self.world.gravity + 1.0)
        elif k in (pygame.K_0, pygame.K_KP0):
            self.apply_material("Default")
        elif k in (pygame.K_1, pygame.K_2, pygame.K_3, pygame.K_4):
            self.apply_material({pygame.K_1: "Wood", pygame.K_2: "Rubber", pygame.K_3: "Ice", pygame.K_4: "Metal"}[k])
        elif k in TOOL_KEYS:
            self.set_tool(TOOL_KEYS[k])

    def on_mouse_down(self, e):
        pos = e.pos
        self.mouse = pos
        if self.dialog:
            self.dialog_click(pos, e.button)
            return
        if self.menus:
            self.menu_click(pos)
            return
        if self.popup is not None and self.popup_rect is not None and not self.popup_rect.collidepoint(pos):
            opener = self.popup_opener
            self.popup = None
            if opener is not None and opener.collidepoint(pos):
                return
        for rect, kind, data, _tip in reversed(self.hits):
            if rect.collidepoint(pos):
                if e.button == 1:
                    if kind == "btn":
                        data()
                    elif kind == "slider":
                        self.push_undo_if_slider(data)
                        self.slider_drag = data
                        self.slider_update(data, pos[0])
                return
        wp = self.s2w(pos)
        if e.button == 2:
            self.pan_drag = (pos, tuple(self.pan))
        elif e.button == 3:
            self.rdown = {"pos": pos, "pan": tuple(self.pan), "moved": False}
        elif e.button == 1:
            self.tool_down(wp, pos)

    def push_undo_if_slider(self, sd):
        if sd.get("undo", True):
            self.push_undo()

    def slider_update(self, sd, x):
        t = clamp((x - sd["x0"]) / max(1.0, sd["x1"] - sd["x0"]), 0.0, 1.0)
        lo, hi = sd["lo"], sd["hi"]
        if sd.get("log"):
            v = math.exp(lerp(math.log(lo), math.log(hi), t))
        else:
            v = lerp(lo, hi, t)
        if sd.get("int"):
            v = int(round(v))
        sd["set"](v)

    def on_mouse_motion(self, e):
        pos = e.pos
        self.mouse = pos
        if self.slider_drag is not None:
            self.slider_update(self.slider_drag, pos[0])
            return
        if self.pan_drag:
            o, p0 = self.pan_drag
            self.pan[0] = p0[0] + pos[0] - o[0]
            self.pan[1] = p0[1] + pos[1] - o[1]
            return
        if self.rdown:
            if vdist(pos, self.rdown["pos"]) > 4:
                self.rdown["moved"] = True
            if self.rdown["moved"]:
                self.pan[0] = self.rdown["pan"][0] + pos[0] - self.rdown["pos"][0]
                self.pan[1] = self.rdown["pan"][1] + pos[1] - self.rdown["pos"][1]
            return
        if self.drag:
            self.tool_move(self.s2w(pos), pos)

    def on_mouse_up(self, e):
        pos = e.pos
        self.mouse = pos
        if self.slider_drag is not None and e.button == 1:
            self.slider_drag = None
            return
        if e.button == 2:
            self.pan_drag = None
        elif e.button == 3:
            rd, self.rdown = self.rdown, None
            if rd and not rd["moved"] and not self.dialog:
                self.open_context_menu(pos)
        elif e.button == 1 and self.drag:
            self.tool_up(self.s2w(pos), pos)

    # ------------------------------------------------------------------ context menu
    def open_context_menu(self, pos):
        wp = self.s2w(pos)
        items = []

        # Joints and gadgets are independent scene entities. Check them BEFORE
        # picking a body, because a hinge anchor usually lies inside its object.
        # Otherwise a right-click on the hinge opens the body's menu and Delete
        # removes the entire object instead of only the hinge.
        item = self.world.item_at(wp, self._item_pick_tol())
        if item is not None:
            self.sel, self.sel_item = [], item
            items = [mi(tr("Delete"), self.delete_selection, "Del")]
        else:
            o = self.world.pick(wp, 4.0 / self.zoom)
            if o is not None:
                if o not in self.sel:
                    self.sel = [o]
                    self.sel_item = None
                items = [
                    mi(tr("Clone"), self.clone_selection, "Ctrl+D"),
                    mi(tr("Delete"), self.delete_selection, "Del"),
                    SEP,
                    mi(tr("Fixed in place"), self.toggle_fixed, "K", checked=all(x.fixed for x in self.sel),
                       enabled=all(x.kind != "plane" for x in self.sel)),
                    mi(tr("Material"), sub=[mi(tr(n), (lambda nn=n: self.apply_material(nn))) for n in MATERIAL_ORDER]),
                    SEP,
                    mi(tr("Bring to front"), self.bring_front),
                    mi(tr("Send to back"), self.send_back),
                ]
            else:
                items = [
                    mi(tr("Paste"), lambda: self.paste_at(wp), "Ctrl+V", enabled=bool(self.clip)),
                    mi(tr("Select all"), self.select_all, "Ctrl+A"),
                    mi(tr("Fit view"), self.fit_view, "Home"),
                ]
        self.menus = [{"items": items, "x": pos[0], "y": pos[1]}]

    # ------------------------------------------------------------------ tool dispatch
    def tool_down(self, wp, pos):
        mods = pygame.key.get_mods()
        name = self.tool
        if name == "drag" and self.paused:
            name = "move"
        fn = getattr(self, "_down_" + name, None)
        if fn:
            fn(wp, pos, mods)

    def tool_move(self, wp, pos):
        d = self.drag
        if not d:
            return
        fn = getattr(self, "_move_" + d["tool"], None)
        if fn:
            fn(wp, pos, pygame.key.get_mods())

    def tool_up(self, wp, pos):
        d = self.drag
        if not d:
            return
        self.drag = None
        fn = getattr(self, "_up_" + d["tool"], None)
        if fn:
            fn(d, wp, pos, pygame.key.get_mods())

    def _tol(self, px=4.0):
        return px / self.zoom

    def _item_pick_tol(self):
        # Keep scene-item picking aligned with the on-screen size of joint markers.
        # The hinge icon grows slightly with zoom, so its hit area should too.
        return max(12.0, 5.5 * self.zoom + 6.0) / self.zoom

    # ------------------------------------------------------------------ move
    def _down_move(self, wp, pos, mods):
        item = self.world.item_at(wp, self._item_pick_tol())
        if item is not None:
            self.sel, self.sel_item = [], item
            return
        o = self.world.pick(wp, self._tol())
        shift = bool(mods & pygame.KMOD_SHIFT)
        if o is None:
            if not shift:
                self.sel, self.sel_item = [], None
            self.drag = {"tool": "move", "box": True, "p0": pos, "p1": pos, "base": list(self.sel)}
            return
        self.sel_item = None
        if shift:
            if o in self.sel:
                self.sel.remove(o)
                return
            self.sel.append(o)
        elif o not in self.sel:
            self.sel = [o]
        self.begin_edit()
        self.drag = {"tool": "move", "start": wp, "start_pos": pos, "moved": False,
                     "orig": [(x, x.pos()) for x in self.sel]}

    def _move_move(self, wp, pos, mods):
        d = self.drag
        if d.get("box"):
            d["p1"] = pos
            return
        if not d["moved"]:
            if vdist(pos, d["start_pos"]) < 3:
                return
            d["moved"] = True
            self.touch()
        dx, dy = wp[0] - d["start"][0], wp[1] - d["start"][1]
        for o, p0 in d["orig"]:
            o.body.position = (p0[0] + dx, p0[1] + dy)
            if not o.fixed:
                o.body.velocity = (0, 0)
                o.body.angular_velocity = 0
            self.world.reindex(o)
        self.world.sync_joints([o for o, _ in d["orig"]])

    def _up_move(self, d, wp, pos, mods):
        if d.get("box"):
            x0, y0 = self.s2w(d["p0"])
            x1, y1 = self.s2w(d["p1"])
            if vdist(d["p0"], d["p1"]) >= 4:
                lo_x, hi_x = sorted((x0, x1))
                lo_y, hi_y = sorted((y0, y1))
                hit = []
                for o in self.world.objs:
                    b = o.bbox()
                    if o.kind == "plane":
                        continue
                    if b[2] >= lo_x and b[0] <= hi_x and b[3] >= lo_y and b[1] <= hi_y:
                        hit.append(o)
                self.sel = list(d["base"]) + [o for o in hit if o not in d["base"]]
            return
        self.end_edit()

    # ------------------------------------------------------------------ drag (forces)
    def _down_drag(self, wp, pos, mods):
        o = self.world.pick(wp, self._tol())
        if o is None:
            self.sel, self.sel_item = [], None
            return
        self.sel, self.sel_item = [o], None
        if not o.fixed:
            self.begin_mouse_joint(o, wp)
            self.drag = {"tool": "drag"}

    def _move_drag(self, wp, pos, mods):
        self.mouse_body.position = wp

    def _up_drag(self, d, wp, pos, mods):
        self.end_mouse_joint()

    # ------------------------------------------------------------------ rotate
    def _down_rotate(self, wp, pos, mods):
        o = self.world.pick(wp, self._tol())
        if o is None:
            self.sel, self.sel_item = [], None
            return
        if o not in self.sel:
            self.sel = [o]
        self.sel_item = None
        objs = list(self.sel)
        cx = sum(x.pos()[0] for x in objs) / len(objs)
        cy = sum(x.pos()[1] for x in objs) / len(objs)
        if vdist(wp, (cx, cy)) < 2.0:
            return
        self.begin_edit()
        self.drag = {"tool": "rotate", "c": (cx, cy), "a0": math.atan2(wp[1] - cy, wp[0] - cx), "moved": False,
                     "objs": [(x, x.pos(), x.body.angle) for x in objs], "start_pos": pos}

    def _move_rotate(self, wp, pos, mods):
        d = self.drag
        if not d["moved"]:
            if vdist(pos, d["start_pos"]) < 3:
                return
            d["moved"] = True
            self.touch()
        cx, cy = d["c"]
        da = math.atan2(wp[1] - cy, wp[0] - cx) - d["a0"]
        if mods & pygame.KMOD_SHIFT:
            step = math.radians(15)
            da = round(da / step) * step
        for o, p0, a0 in d["objs"]:
            r = vrot((p0[0] - cx, p0[1] - cy), da)
            o.body.position = (cx + r[0], cy + r[1])
            o.body.angle = a0 + da
            if not o.fixed:
                o.body.velocity = (0, 0)
                o.body.angular_velocity = 0
            self.world.reindex(o)
        self.world.sync_joints([o for o, _, _ in d["objs"]])

    def _up_rotate(self, d, wp, pos, mods):
        self.end_edit()

    # ------------------------------------------------------------------ scale
    def _down_scale(self, wp, pos, mods):
        o = self.world.pick(wp, self._tol())
        if o is None:
            self.sel, self.sel_item = [], None
            return
        self.sel, self.sel_item = [o], None
        if o.kind in ("plane", "link"):
            self.say(tr("Planes and chain links cannot be scaled."))
            return
        r0 = o.to_local(wp)
        if math.hypot(*r0) < 1.0:
            r0 = (1.0, 0.0)
        self.begin_edit()
        self.drag = {"tool": "scale", "obj": o, "snap": self.world.begin_scale(o), "r0": r0, "moved": False,
                     "start_pos": pos}

    def _move_scale(self, wp, pos, mods):
        d = self.drag
        if not d["moved"]:
            if vdist(pos, d["start_pos"]) < 3:
                return
            d["moved"] = True
            self.touch()
        o = d["obj"]
        r0 = d["r0"]
        lp = o.to_local(wp)
        n0 = math.hypot(*r0)
        if mods & pygame.KMOD_SHIFT:
            sx = sy = math.hypot(*lp) / n0
        else:
            sx = self._axis_scale(abs(lp[0]), abs(r0[0]), n0)
            sy = self._axis_scale(abs(lp[1]), abs(r0[1]), n0)
        if mods & pygame.KMOD_CTRL:
            sx, sy = self._snap_scale(sx), self._snap_scale(sy)
        self.world.apply_scale(o, d["snap"], sx, sy)

    @staticmethod
    def _axis_scale(cur, orig, norm):
        w = clamp(orig / (0.5 * norm), 0.0, 1.0)
        ratio = cur / max(orig, 1e-6)
        return max(0.02, 1.0 + w * (ratio - 1.0))

    @staticmethod
    def _snap_scale(s):
        if s >= 1.0:
            return float(max(1, round(s)))
        return 1.0 / max(1, round(1.0 / s))

    def _up_scale(self, d, wp, pos, mods):
        self.end_edit()

    # ------------------------------------------------------------------ cut
    def _down_cut(self, wp, pos, mods):
        self.drag = {"tool": "cut", "p0": wp, "p1": wp}

    def _move_cut(self, wp, pos, mods):
        self.drag["p1"] = wp

    def _up_cut(self, d, wp, pos, mods):
        p0, p1 = d["p0"], wp
        if vdist(p0, p1) < 4:
            return
        snap = self.world.snapshot()
        made = self.world.cut(p0, p1)
        if made:
            self._push(snap)
            self.sel, self.sel_item = list(made), None
            self.prune_selection()
            self.say(tr("Cut done."))
        else:
            self.say(tr("Nothing was cut: draw the line completely through an object."))

    # ------------------------------------------------------------------ polygon
    def _down_polygon(self, wp, pos, mods):
        if self.poly_click or (mods & pygame.KMOD_SHIFT):
            if len(self.poly_click) >= 3 and vdist(self.w2s(self.poly_click[0]), pos) < 10:
                pts, self.poly_click = self.poly_click, []
                self.finish_polygon(pts)
            else:
                self.poly_click.append(wp)
            return
        self.drag = {"tool": "polygon", "pts": [wp], "last": pos}

    def _move_polygon(self, wp, pos, mods):
        d = self.drag
        if vdist(pos, d["last"]) > 4:
            d["pts"].append(wp)
            d["last"] = pos

    def _up_polygon(self, d, wp, pos, mods):
        self.finish_polygon(d["pts"])

    def finish_polygon(self, pts):
        poly, err = finalize_polygon(pts, 3.0 / self.zoom)
        if poly is None:
            self.say(tr("The outline crosses itself.") if err == "cross" else tr("Not enough points for a polygon."))
            return
        o = self.edit(lambda: self.world.add_polygon(poly))
        if o:
            self.sel, self.sel_item = [o], None

    # ------------------------------------------------------------------ brush
    def _down_brush(self, wp, pos, mods):
        self.drag = {"tool": "brush", "pts": [wp], "last": pos}

    def _move_brush(self, wp, pos, mods):
        d = self.drag
        if vdist(pos, d["last"]) > 3:
            d["pts"].append(wp)
            d["last"] = pos

    def _up_brush(self, d, wp, pos, mods):
        o = self.edit(lambda: self.world.add_brush(d["pts"], self.tool_opts["brush_r"]))
        if o:
            self.sel, self.sel_item = [o], None

    # ------------------------------------------------------------------ box / circle / gear / plane
    def _down_two_point(self, wp, pos, mods):
        self.drag = {"tool": self.tool, "p0": wp, "p1": wp}

    _down_box = _down_circle = _down_gear = _down_plane = _down_two_point
    _down_spring = _down_thruster = _down_laser = _down_two_point

    def _move_two_point(self, wp, pos, mods):
        self.drag["p1"] = wp

    _move_box = _move_circle = _move_gear = _move_plane = _move_two_point
    _move_spring = _move_thruster = _move_laser = _move_two_point

    def _up_box(self, d, wp, pos, mods):
        o = self.edit(lambda: self.world.add_box(d["p0"], wp, square=bool(mods & pygame.KMOD_SHIFT)))
        if o:
            self.sel, self.sel_item = [o], None

    def _up_circle(self, d, wp, pos, mods):
        r = vdist(d["p0"], wp)
        if r < 2:
            return
        o = self.edit(lambda: self.world.add_circle(d["p0"], r))
        if o:
            self.sel, self.sel_item = [o], None

    def _up_gear(self, d, wp, pos, mods):
        r = vdist(d["p0"], wp)
        if r < 6:
            return
        c = d["p0"]

        def make():
            under = self.world.objects_at(c)
            g = self.world.add_gear(
                c,
                r,
                self.tool_opts["gear_teeth"] or None,
                internal=self.tool_opts["gear_internal"]
            )
            target = next((x for x in under if x is not g), None)
            self.world.add_joint("hinge", g, target, c)
            return g
        g = self.edit(make)
        if g:
            self.sel, self.sel_item = [g], None

    def _up_plane(self, d, wp, pos, mods):
        o = self.edit(lambda: self.world.add_plane(d["p0"], wp))
        if o:
            self.sel, self.sel_item = [o], None

    # ------------------------------------------------------------------ chain
    def _down_chain(self, wp, pos, mods):
        self.drag = {"tool": "chain", "pts": [wp], "last": pos}

    def _move_chain(self, wp, pos, mods):
        d = self.drag
        if vdist(pos, d["last"]) > 3:
            d["pts"].append(wp)
            d["last"] = pos
        d["cur"] = wp

    def _up_chain(self, d, wp, pos, mods):
        pts = list(d["pts"])

        if not pts:
            return

        if vdist(pts[-1], wp) > 1e-6:
            pts.append(wp)
        else:
            pts[-1] = wp

        o = self.tool_opts
        total = sum(
            vdist(pts[i], pts[i + 1])
            for i in range(len(pts) - 1)
        )

        if total < o["chain_len"] * 1.5:
            return

        endpoint_tol = self._tol(14.0)

        # Regresar al punto de inicio cierra la misma cadena.
        close_loop = (
            len(pts) >= 3
            and vdist(pts[0], pts[-1]) <= endpoint_tol
        )

        if close_loop:
            pts[-1] = pts[0]
            start_obj = None
            end_obj = None
        else:
            # Se mantienen las uniones normales con objetos y cadenas.
            start_obj = self.world.pick(pts[0], self._tol())
            end_obj = self.world.pick(pts[-1], self._tol())

        # Este es el único punto donde se crean los cuerpos físicos.
        links = self.edit(lambda: self.world.add_chain(
            pts,
            o["chain_len"],
            o["chain_r"],
            start_obj,
            end_obj,
            o["chain_pin"] if not close_loop else False,
            o["chain_pin"] if not close_loop else False,
            close_loop=close_loop
        ))

        if links:
            self.sel, self.sel_item = [], None
            self.say(tr("Chain made of {n} links.").format(n=len(links)))

    # ------------------------------------------------------------------ spring
    def _up_spring(self, d, wp, pos, mods):
        p0, p1 = d["p0"], wp
        if vdist(p0, p1) < 5:
            return
        a = self.world.pick(p0, self._tol())
        b = self.world.pick(p1, self._tol())
        if a is None and b is None:
            self.say(tr("A spring needs at least one object at an end."))
            return
        o = self.tool_opts
        j = self.edit(lambda: self.world.add_joint("spring", a, b, p0, p1,
                                                   props={"k": o["spring_k"], "damp": o["spring_c"]}))
        if j:
            self.sel, self.sel_item = [], j

    # ------------------------------------------------------------------ fixate / hinge / tracer
    def _click_joint(self, wp, kind, props=None):
        objs = self.world.objects_at(wp, self._tol(2.0))
        if not objs:
            self.say(tr("Click on an object."))
            return
        a = objs[0]
        b = objs[1] if len(objs) > 1 else None
        # MECANIQ_CENTER_HINGE_SNAP
        if kind == "hinge":
            center_candidates = [obj for obj in (a, b) if obj is not None]
            if center_candidates:
                center_obj = min(
                    center_candidates,
                    key=lambda obj: vdist(wp, obj.pos())
                )
                if vdist(wp, center_obj.pos()) <= self._tol(14.0):
                    wp = center_obj.pos()
        if a.fixed and b is not None and not b.fixed:
            a, b = b, a
        if (a.fixed or a.kind == "plane") and (b is None or b.fixed or b.kind == "plane"):
            self.say(tr("Both sides are immovable: nothing to connect."))
            return
        j = self.edit(lambda: self.world.add_joint(kind, a, b, wp, props=props))
        if j:
            self.sel, self.sel_item = [], j

    def _down_fixate(self, wp, pos, mods):
        self._click_joint(wp, "weld")

    def _down_hinge(self, wp, pos, mods):
        o = self.tool_opts
        props = {"motor": o["hinge_motor"], "speed": o["hinge_speed"]} if o["hinge_motor"] else None
        self._click_joint(wp, "hinge", props)

    def _down_tracer(self, wp, pos, mods):
        o = self.world.pick(wp, self._tol())
        if o is None:
            self.say(tr("Click on an object."))
            return
        g = self.edit(lambda: self.world.add_gadget("tracer", o, wp))
        if g:
            self.sel, self.sel_item = [], g

    # ------------------------------------------------------------------ thruster / laser
    def _aim_angle(self, p0, p1, default):
        return math.atan2(p1[1] - p0[1], p1[0] - p0[0]) if vdist(p0, p1) > 6 / self.zoom else default

    def _up_thruster(self, d, wp, pos, mods):
        p0 = d["p0"]
        o = self.world.pick(p0, self._tol())
        if o is None or o.fixed:
            self.say(tr("A thruster must be attached to a movable object."))
            return
        ang = self._aim_angle(p0, wp, o.body.angle - math.pi / 2)
        g = self.edit(lambda: self.world.add_gadget("thruster", o, p0, ang,
                                                    props={"force": self.tool_opts["thr_force"]}))
        if g:
            self.sel, self.sel_item = [], g

    def _up_laser(self, d, wp, pos, mods):
        p0 = d["p0"]
        o = self.world.pick(p0, self._tol())
        ang = self._aim_angle(p0, wp, 0.0)
        g = self.edit(lambda: self.world.add_gadget("laser", o, p0, ang))
        if g:
            self.sel, self.sel_item = [], g

    # ------------------------------------------------------------------ UI primitives
    def add_hit(self, rect, kind, data=None, tip=None):
        r = pygame.Rect(rect)
        clip = getattr(self, "hit_clip", None)
        if clip is not None:
            r = r.clip(clip)
            if r.w <= 0 or r.h <= 0:
                return
        self.hits.append((r, kind, data, tip))

    def overlay_open(self):
        return bool(self.menus or self.dialog)

    def ui_button(self, rect, cb, icon=None, label=None, active=False, tip=None, enabled=True,
                  size=13, bold=False, color=None):
        s = self.screen
        r = pygame.Rect(rect)
        hov = enabled and not self.overlay_open() and r.collidepoint(self.mouse)
        fill = UI["accent_l"] if active else (UI["hover"] if hov else UI["panel"])
        pygame.draw.rect(s, fill, r, border_radius=6)
        pygame.draw.rect(s, UI["accent"] if active else UI["border"], r, 1, border_radius=6)
        if icon:
            draw_icon(s, icon, r.centerx, r.centery, min(r.w, r.h) * 0.3, color or (INK if enabled else UI["disabled"]))
        if label:
            col = color or (UI["accent"] if active else (UI["text"] if enabled else UI["disabled"]))
            draw_text(s, fit_text(label, r.w - 6, size, bold), r.center, size, col, bold, "mc")
        self.add_hit(r, "btn" if enabled else "block", cb if enabled else None, tip)

    def ui_slider(self, rect, label, value, lo, hi, setter, fmt="{:.2f}", log=False, integer=False, undo=True):
        s = self.screen
        r = pygame.Rect(rect)
        draw_text(s, label, (r.x + 2, r.y), 12, UI["muted"])
        if fmt:
            txt = fmt(value) if callable(fmt) else fmt.format(value)
            draw_text(s, txt, (r.right - 2, r.y), 12, UI["text"], True, "tr")
        x0, x1 = r.x + 7, r.right - 7
        ty = r.y + 25
        v = clamp(value, lo, hi)
        if log:
            t = (math.log(v) - math.log(lo)) / (math.log(hi) - math.log(lo))
        else:
            t = (v - lo) / (hi - lo) if hi > lo else 0.0
        pygame.draw.rect(s, UI["panel2"], (x0, ty - 2, x1 - x0, 5), border_radius=3)
        pygame.draw.rect(s, UI["accent"], (x0, ty - 2, int((x1 - x0) * t), 5), border_radius=3)
        draw_circle(s, (255, 255, 255), (x0 + (x1 - x0) * t, ty), 6.5, UI["accent"], 2)
        sd = {"x0": x0, "x1": x1, "lo": lo, "hi": hi, "log": log, "int": integer, "set": setter, "undo": undo}
        self.add_hit((r.x, r.y + 14, r.w, 24), "slider", sd)

    def ui_check(self, rect, label, value, cb, enabled=True):
        s = self.screen
        r = pygame.Rect(rect)
        box = pygame.Rect(r.x + 2, r.centery - 8, 16, 16)
        pygame.draw.rect(s, UI["white"] if enabled else UI["panel2"], box, border_radius=4)
        pygame.draw.rect(s, UI["accent"] if value and enabled else UI["border"], box, 1, border_radius=4)
        if value:
            col = UI["accent"] if enabled else UI["disabled"]
            draw_line(s, col, (box.x + 3, box.centery), (box.x + 7, box.bottom - 4), 2)
            draw_line(s, col, (box.x + 7, box.bottom - 4), (box.right - 3, box.y + 4), 2)
        draw_text(s, label, (box.right + 8, r.centery), 13, UI["text"] if enabled else UI["disabled"], False, "ml")
        self.add_hit(r, "btn" if enabled else "block", cb if enabled else None)

    # ------------------------------------------------------------------ properties panel content
    def col(self, x, y, w, draw=True):
        return Col(self, x, y, w, draw)

    def props_content(self, col):
        if self.sel:
            self.panel_objects(col)
        elif isinstance(self.sel_item, Joint):
            self.panel_joint(col, self.sel_item)
        elif isinstance(self.sel_item, Gadget):
            self.panel_gadget(col, self.sel_item)

    def has_props(self):
        return bool(self.sel or self.sel_item is not None)

    def panel_objects(self, col):
        sel = self.sel
        o = sel[0]
        w = self.world
        single = len(sel) == 1
        col.text(tr(o.display_name()) if single else tr("{n} objects").format(n=len(sel)), 15, bold=True, h=22)
        if single:
            speed = 0.0 if o.fixed else math.hypot(o.body.velocity[0], o.body.velocity[1]) / M
            col.text(f"{tr('Mass')} {fmt_num(o.mass_kg(), 2)} kg   {tr('Speed')} {fmt_num(speed, 2)} m/s", 11,
                     UI["muted"], h=18)

        # A gear is created with a central hinge. Reuse that hinge for its
        # built-in motor controls instead of creating a second physics system.
        if single and o.kind == "gear":
            gear_hinge = next((j for j in w.joints
                               if j.kind == "hinge" and (j.a is o or j.b is o)), None)
            col.gap(4)
            col.text(tr("Gear motor"), 12, UI["muted"], True, h=18)
            if gear_hinge is None:
                col.text(tr("This gear has no axle hinge."), 11, UI["muted"], h=18, wrap=True)
            else:
                col.check(tr("Motor"), gear_hinge.props.get("motor", False),
                          lambda: self.edit(lambda: (self.set_joint_prop(
                              gear_hinge, "motor", not gear_hinge.props.get("motor", False)), True)[1]),
                          enabled=not o.fixed)
                if gear_hinge.props.get("motor"):
                    reverse = bool(gear_hinge.props.get(
                        "reverse", float(gear_hinge.props.get("speed", 3.0)) < 0.0))
                    col.check(tr("Reverse motor"), reverse,
                              lambda: self.edit(lambda: (self.set_gear_motor_reverse(
                                  gear_hinge, not reverse), True)[1]))
                    rpm = abs(float(gear_hinge.props.get("speed", 3.0))) * 60.0 / (2.0 * math.pi)
                    direction = -1.0 if reverse else 1.0
                    col.slider(tr("Revolutions (RPM)"), rpm, 0.0, 600.0,
                               lambda v: self.set_joint_prop(
                                   gear_hinge, "speed", direction * v * (2.0 * math.pi / 60.0)),
                               fmt=lambda v: f"{v:.0f} RPM", integer=True)
                    col.slider(tr("Torque (N m)"), gear_hinge.props.get("torque", 60.0), 0.0, 400.0,
                               lambda v: self.set_joint_prop(gear_hinge, "torque", v),
                               fmt=lambda v: fmt_num(v, 0))
            col.gap(4)
        col.gap(4)
        col.text(tr("Color"), 12, UI["muted"], True, h=18)
        col.swatches(SWATCHES, lambda c: self.edit(lambda: [w.set_prop(x, "color", c) for x in sel] or True), o.color)

        def set_hue(v):
            for x in sel:
                h, sat, val = rgb_to_hsv(x.color)
                if sat < 0.12:
                    sat, val = 0.6, 0.95
                w.set_prop(x, "color", hsv_to_rgb(v, sat, val))
        col.slider(tr("Hue"), rgb_to_hsv(o.color)[0], 0.0, 1.0, set_hue, fmt=None)
        col.gap(2)
        col.text(tr("Material"), 12, UI["muted"], True, h=18)
        cur = None
        for n in MATERIAL_ORDER:
            d, f, b = MATERIALS[n]
            if abs(o.density - d) < 1e-6 and abs(o.friction - f) < 1e-6 and abs(o.bounce - b) < 1e-6:
                cur = n
        col.chips([(tr(n), (lambda nn=n: self.apply_material(nn)), n == cur) for n in MATERIAL_ORDER], 3)
        col.gap(4)
        col.slider(tr("Density (kg/m2)"), o.density, 0.1, 20.0, lambda v: self.set_obj_prop("density", v),
                   fmt=lambda v: fmt_num(v, 2), log=True)
        col.slider(tr("Friction"), o.friction, 0.0, 2.0, lambda v: self.set_obj_prop("friction", v))
        col.slider(tr("Bounciness"), o.bounce, 0.0, 1.0, lambda v: self.set_obj_prop("bounce", v))
        col.gap(2)
        col.check(tr("Collide"), o.collide, lambda: self.toggle_obj_prop("collide"))
        anyplane = any(x.kind == "plane" for x in sel)
        col.check(tr("Fixed in place"), all(x.fixed for x in sel), self.toggle_fixed, enabled=not anyplane)
        col.gap(4)
        col.text(tr("Light"), 12, UI["muted"], True, h=18)
        modes = [("absorb", "Absorb"), ("refract", "Refract"), ("mirror", "Mirror")]
        col.chips([(tr(lab), (lambda m=m: self.edit(lambda: [w.set_prop(x, "light", m) for x in sel] or True)),
                    o.light == m) for m, lab in modes], 3)
        if o.light == "refract":
            col.slider(tr("Refraction index"), o.refr, 1.0, 3.0, lambda v: self.set_obj_prop("refr", v))
        col.gap(6)
        col.buttons([(tr("Clone"), self.clone_selection, True), (tr("Delete"), self.delete_selection, True)])
        col.buttons([(tr("To front"), self.bring_front, True), (tr("To back"), self.send_back, True)])

    def set_gear_motor_reverse(self, j, reverse):
        """Set gear-motor direction while retaining the requested RPM magnitude."""
        reverse = bool(reverse)
        j.props["reverse"] = reverse
        magnitude = abs(float(j.props.get("speed", 3.0)))
        self.set_joint_prop(j, "speed", -magnitude if reverse else magnitude)

    def set_joint_motor_reverse(self, j, reverse):
        reverse = bool(reverse)
        j.props["reverse"] = reverse
        magnitude = abs(float(j.props.get("speed", 3.0)))
        self.set_joint_prop(j, "speed", -magnitude if reverse else magnitude)

    def set_joint_prop(self, j, name, v):
        j.props[name] = v

        if j.kind == "spring" and j.cons:
            spring = j.cons[0]
            if name == "k":
                spring.stiffness = v
            elif name == "damp":
                spring.damping = v
            elif name == "rest":
                spring.rest_length = max(v, 1.0)

        elif j.kind == "hinge" and name in ("speed", "torque"):
            # Actualizar el motor existente sin reconstruir el PivotJoint.
            motor = next(
                (c for c in j.cons if isinstance(c, pymunk.SimpleMotor)),
                None
            )

            if motor is not None:
                if name == "speed":
                    motor.rate = float(v)
                else:
                    motor.max_force = max(float(v), 0.0) * M * M

        else:
            self.world._rebuild_joint(j)

    def panel_joint(self, col, j):
        titles = {"hinge": "Hinge", "weld": "Fixate", "spring": "Spring", "pin": "Chain link joint"}
        col.text(tr(titles.get(j.kind, "Joint")), 15, bold=True, h=22)
        col.gap(4)
        if j.kind == "hinge":
            col.check(tr("Motor"), j.props.get("motor", False),
                      lambda: self.edit(lambda: (self.set_joint_prop(j, "motor", not j.props.get("motor", False)), True)[1]))
            if j.props.get("motor"):
                reverse = bool(j.props.get(
                    "reverse", float(j.props.get("speed", 3.0)) < 0.0
                ))
            
                col.check(
                    tr("Reverse motor"), reverse,
                    lambda: self.edit(lambda: (
                        self.set_joint_motor_reverse(j, not reverse), True
                    )[1])
                )
            
                speed = abs(float(j.props.get("speed", 3.0)))
                col.slider(
                    tr("Speed (rad/s)"), speed, 0.0, 30.0,
                    lambda v: self.set_joint_prop(
                        j, "speed", -v if j.props.get("reverse", False) else v
                    ),
                    fmt=lambda v: fmt_num(v, 1)
                )
            
                col.slider(
                    tr("Torque (N m)"), j.props.get("torque", 60.0), 0.0, 400.0,
                    lambda v: self.set_joint_prop(j, "torque", v),
                    fmt=lambda v: fmt_num(v, 0)
                )
        elif j.kind == "spring":
            col.slider(tr("Stiffness"), j.props["k"], 1.0, 2000.0, lambda v: self.set_joint_prop(j, "k", v),
                       fmt=lambda v: fmt_num(v, 1), log=True)
            col.slider(tr("Damping"), j.props["damp"], 0.0, 60.0, lambda v: self.set_joint_prop(j, "damp", v),
                       fmt=lambda v: fmt_num(v, 1))
            col.slider(tr("Rest length (m)"), j.props["rest"] / M, 0.02, 8.0,
                       lambda v: self.set_joint_prop(j, "rest", v * M), fmt=lambda v: fmt_num(v, 2), log=True)
        elif j.kind == "weld":
            col.text(tr("Welds two objects together (or one to the background)."), 11, UI["muted"], h=18, wrap=True)
        col.gap(8)
        col.buttons([(tr("Delete"), self.delete_selection, True)])

    def panel_gadget(self, col, g):
        titles = {"thruster": "Thruster", "tracer": "Tracer", "laser": "Laser pen"}
        col.text(tr(titles[g.kind]), 15, bold=True, h=22)
        col.gap(4)
        if g.kind == "thruster":
            col.check(tr("Active"), g.props.get("on", True),
                      lambda: self.edit(lambda: (g.props.__setitem__("on", not g.props.get("on", True)), True)[1]))
            col.slider(tr("Force (N)"), g.props.get("force", 20.0), 0.0, 300.0,
                       lambda v: g.props.__setitem__("force", v), fmt=lambda v: fmt_num(v, 0))
        else:
            cols = [(226, 70, 70), (240, 150, 40), (250, 205, 70), (70, 190, 110), (70, 150, 230), (160, 100, 220),
                    (240, 240, 240), (30, 32, 38)]
            col.text(tr("Color"), 12, UI["muted"], True, h=18)
            col.swatches(cols, lambda c: self.edit(lambda: (g.props.__setitem__("color", c), True)[1]),
                         g.props.get("color"), per_row=8)
        if g.kind == "tracer":
            col.gap(4)
            # MECANIQ_TRAIL_DURATION_SLIDER
            col.slider(
                tr("Trail duration (s)"),
                g.props.get("trail_duration", 5.0),
                0.5, 30.0,
                lambda v: g.props.__setitem__("trail_duration", v),
                fmt=lambda v: f"{v:.1f} s"
            )
            col.buttons([(tr("Clear trail"), lambda: setattr(g, "trail", []), True)])
        col.gap(8)
        col.buttons([(tr("Delete"), self.delete_selection, True)])

    # ------------------------------------------------------------------ tool options
    def tool_options_content(self, col):
        o = self.tool_opts
        t = self.tool
        col.text(tr(TOOL_NAMES[t]), 14, bold=True, h=22)
        if t == "brush":
            col.slider(tr("Brush size (cm)"), o["brush_r"], 1.0, 40.0, lambda v: o.__setitem__("brush_r", v),
                       fmt=lambda v: fmt_num(v, 1), undo=False)
        elif t == "gear":
            col.slider(tr("Teeth (0 = auto)"), o["gear_teeth"], 0, 48, lambda v: o.__setitem__("gear_teeth", 0 if v < 6 else v),
                       fmt=lambda v: tr("auto") if v < 6 else str(int(v)), integer=True, undo=False)

            col.check(
                tr("Hollow gear (internal teeth)"),
                o["gear_internal"],
                lambda: o.__setitem__(
                    "gear_internal", not o["gear_internal"]
                )
            )
        elif t == "chain":
            col.slider(tr("Link length (cm)"), o["chain_len"], 10.0, 100.0, lambda v: o.__setitem__("chain_len", v),
                       fmt=lambda v: fmt_num(v, 0), undo=False)
            col.slider(tr("Link thickness (cm)"), o["chain_r"], 1.0, 14.0, lambda v: o.__setitem__("chain_r", v),
                       fmt=lambda v: fmt_num(v, 1), undo=False)
            col.check(tr("Pin ends to background"), o["chain_pin"], lambda: o.__setitem__("chain_pin", not o["chain_pin"]))
        elif t == "spring":
            col.slider(tr("Stiffness"), o["spring_k"], 1.0, 2000.0, lambda v: o.__setitem__("spring_k", v),
                       fmt=lambda v: fmt_num(v, 1), log=True, undo=False)
            col.slider(tr("Damping"), o["spring_c"], 0.0, 60.0, lambda v: o.__setitem__("spring_c", v),
                       fmt=lambda v: fmt_num(v, 1), undo=False)
        elif t == "hinge":
            col.check(tr("Create as motor"), o["hinge_motor"], lambda: o.__setitem__("hinge_motor", not o["hinge_motor"]))
            if o["hinge_motor"]:
                col.slider(tr("Speed (rad/s)"), o["hinge_speed"], -30.0, 30.0, lambda v: o.__setitem__("hinge_speed", v),
                           fmt=lambda v: fmt_num(v, 1), undo=False)
        elif t == "thruster":
            col.slider(tr("Force (N)"), o["thr_force"], 0.0, 300.0, lambda v: o.__setitem__("thr_force", v),
                       fmt=lambda v: fmt_num(v, 0), undo=False)

    def has_tool_options(self):
        return self.tool in ("brush", "gear", "chain", "spring", "hinge", "thruster")

    # ------------------------------------------------------------------ popups
    def open_popup(self, name, opener):
        if self.popup == name:
            self.popup = None
        else:
            self.popup, self.popup_opener = name, pygame.Rect(opener)

    def popup_content(self, col):
        w = self.world
        if self.popup == "gravity":
            col.text(tr("Gravity"), 14, bold=True, h=22)
            presets = [("Earth", G_EARTH), ("Moon", 1.62), ("Mars", 3.71), ("Zero", 0.0)]
            col.chips([(tr(n), (lambda v=v: (self.push_undo(), self.set_gravity(v, 0.0))), abs(w.gravity - v) < 0.005)
                       for n, v in presets], 4)
            col.gap(4)
            col.slider(tr("Strength (m/s2)"), w.gravity, 0.0, 30.0, lambda v: self.set_gravity(v),
                       fmt=lambda v: fmt_num(v, 2))
            col.slider(tr("Direction (deg)"), w.gdir, -180.0, 180.0, lambda v: self.set_gravity(None, v),
                       fmt=lambda v: fmt_num(v, 0))
        elif self.popup == "air":
            col.text(tr("Air and speed"), 14, bold=True, h=22)
            col.slider(tr("Air friction"), w.air, 0.0, 5.0, self.set_air, fmt=lambda v: fmt_num(v, 2))
            col.slider(tr("Simulation speed"), w.speed, 0.1, 2.0, self.set_speed,
                       fmt=lambda v: fmt_num(v, 2) + "x", undo=False)
            col.chips([(f"{v}x", (lambda v=v: self.set_speed(v)), abs(w.speed - v) < 0.01) for v in (0.25, 0.5, 1.0, 2.0)], 4)

    def draw_popup(self, W, H):
        if self.popup is None or self.popup_opener is None:
            self.popup_rect = None
            return
        width = 240
        m = self.col(0, 0, width - 20, False)
        self.popup_content(m)
        h = m.height() + 18
        op = self.popup_opener
        x = clamp(op.centerx - width // 2, 8, W - width - 8)
        y = op.top - h - 10
        rect = pygame.Rect(x, y, width, h)
        self.popup_rect = rect
        draw_panel(self.screen, rect, 10)
        self.add_hit(rect, "block")
        self.popup_content(self.col(x + 10, y + 9, width - 20, True))

    # ------------------------------------------------------------------ menus
    def menu_file(self):
        return [mi(tr("New scene"), self.new_scene, "Ctrl+N"), mi(tr("Open..."), self.open_load_dialog, "Ctrl+O"),
                mi(tr("Save"), self.save_current, "Ctrl+S"), mi(tr("Save as..."), self.open_save_dialog),
                SEP, mi(tr("Quick save"), self.quick_save, "F5"), mi(tr("Quick load"), self.quick_load, "F9"),
                SEP, mi(tr("Exit"), lambda: setattr(self, "running", False), "Ctrl+Q")]

    def menu_edit(self):
        return [mi(tr("Undo"), self.do_undo, "Ctrl+Z", enabled=bool(self.undo_stack)),
                mi(tr("Redo"), self.do_redo, "Ctrl+Y", enabled=bool(self.redo_stack)), SEP,
                mi(tr("Copy"), self.copy_selection, "Ctrl+C", enabled=bool(self.sel)),
                mi(tr("Paste"), self.paste, "Ctrl+V", enabled=bool(self.clip)),
                mi(tr("Clone"), self.clone_selection, "Ctrl+D", enabled=bool(self.sel)),
                mi(tr("Select all"), self.select_all, "Ctrl+A"),
                mi(tr("Delete"), self.delete_selection, "Del", enabled=self.has_props())]

    def _toggle(self, name):
        setattr(self, name, not getattr(self, name))

    def menu_view(self):
        return [mi(tr("Grid"), lambda: self._toggle("show_grid"), checked=self.show_grid),
                mi(tr("Velocity vectors"), lambda: self._toggle("show_vectors"), "I", checked=self.show_vectors),
                mi(tr("Tracer trails"), lambda: self._toggle("show_trails"), checked=self.show_trails),
                mi(tr("Properties panel"), lambda: self._toggle("show_panel"), "Tab", checked=self.show_panel),
                SEP, mi(tr("Fit view"), self.fit_view, "Home"),
                mi(tr("Reset zoom"), lambda: self.zoom_at(DEFAULT_ZOOM / self.zoom))]

    def menu_scene(self):
        grav = [mi(tr(n), (lambda v=v: (self.push_undo(), self.set_gravity(v, 0.0))))
                for n, v in (("Earth", G_EARTH), ("Moon", 1.62), ("Mars", 3.71), ("Zero", 0.0))]
        back = [mi(tr(p["name"]), (lambda k=k: self.set_palette(k)), checked=self.world.palette == k)
                for k, p in PALETTES.items()]
        speed = [mi(f"{v}x", (lambda v=v: self.set_speed(v)), checked=abs(self.world.speed - v) < 0.01)
                 for v in (0.25, 0.5, 1.0, 2.0)]
        return [mi(tr("Gravity"), sub=grav), mi(tr("Background"), sub=back), mi(tr("Speed"), sub=speed), SEP,
                mi(tr("Reset simulation"), self.reset_sim, enabled=self.base_snapshot is not None),
                mi(tr("Clear tracer trails"), self.world.clear_trails)]

    def menu_help(self):
        return [mi(tr("Keyboard shortcuts"), self.show_shortcuts),
                mi(tr("Language"), sub=[mi("Espanol", lambda: self.set_language("es"), checked=LANG == "es"),
                                        mi("English", lambda: self.set_language("en"), checked=LANG == "en")]),
                mi(tr("About Mecaniq"), self.show_about)]

    def show_shortcuts(self):
        self.show_info(tr("Keyboard shortcuts"), [tr(s) for s in HELP_LINES])

    def show_about(self):
        self.show_info(tr("About Mecaniq"), [f"Mecaniq {APP_VERSION}",
                                             tr("A 2D physics sandbox in the spirit of Algodoo."),
                                             tr("Built with Python, pygame-ce and Pymunk (Chipmunk2D)."),
                                             tr("All code and artwork are original.")])

    MENUBAR = [("File", "menu_file"), ("Edit", "menu_edit"), ("View", "menu_view"), ("Scene", "menu_scene"),
               ("Help", "menu_help")]

    def open_menu(self, idx, rect=None):
        builder = getattr(self, self.MENUBAR[idx][1])
        x = rect.x if rect is not None else 8
        self.popup = None
        self.menus = [{"items": builder(), "x": x, "y": 28, "owner": idx}]

    def update_menu_hover(self):
        for k in range(len(self.menus) - 1, -1, -1):
            m = self.menus[k]
            for r, it in m.get("rows", []):
                if it.get("sep") or not r.collidepoint(self.mouse):
                    continue
                if it.get("sub") and it.get("enabled", True):
                    if not (len(self.menus) > k + 1 and self.menus[k + 1].get("src") is it):
                        self.menus = self.menus[:k + 1] + [{"items": it["sub"], "x": m["rect"].right - 2,
                                                            "y": r.y - 4, "src": it}]
                else:
                    self.menus = self.menus[:k + 1]
                return

    def menu_click(self, pos):
        for m in reversed(self.menus):
            rect = m.get("rect")
            if rect is not None and rect.collidepoint(pos):
                for r, it in m.get("rows", []):
                    if r.collidepoint(pos) and not it.get("sep"):
                        if it.get("sub") or not it.get("enabled", True) or not it.get("cb"):
                            return
                        self.menus = []
                        it["cb"]()
                        return
                return
        for r, i in self.menubar_rects:
            if r.collidepoint(pos):
                if self.menus and self.menus[0].get("owner") == i:
                    self.menus = []
                else:
                    self.open_menu(i, r)
                return
        self.menus = []

    def draw_menus(self, W, H):
        s = self.screen
        for k, m in enumerate(self.menus):
            items = m["items"]
            labels = [text_width(it.get("label", ""), 13) for it in items if not it.get("sep")]
            keys = [text_width(it.get("key", ""), 12) for it in items if not it.get("sep")]
            width = max(labels or [60]) + (max(keys) + 30 if any(keys) else 0) + 52
            height = sum(8 if it.get("sep") else 26 for it in items) + 8
            x = min(m["x"], W - width - 4)
            y = min(m["y"], H - height - 4)
            if k > 0 and m["x"] + width > W:
                x = max(4, self.menus[k - 1]["rect"].x - width + 2)
            rect = pygame.Rect(int(x), int(y), int(width), int(height))
            m["rect"] = rect
            # Context and menu-bar popups: sky-blue surface with a white rim.
            menu_bg = (135, 206, 235)
            menu_hover = (174, 225, 246)
            menu_text = (30, 42, 52)
            menu_muted = (64, 83, 96)
            draw_panel(s, rect, 6, menu_bg, (255, 255, 255))
            rows = []
            yy = rect.y + 4
            for it in items:
                if it.get("sep"):
                    pygame.draw.line(s, (255, 255, 255), (rect.x + 8, yy + 4), (rect.right - 8, yy + 4))
                    yy += 8
                    continue
                r = pygame.Rect(rect.x + 4, yy, rect.w - 8, 26)
                rows.append((r, it))
                enabled = it.get("enabled", True)
                if enabled and r.collidepoint(self.mouse):
                    pygame.draw.rect(s, menu_hover, r, border_radius=4)
                col = menu_text if enabled else menu_muted
                if it.get("checked"):
                    draw_line(s, (82, 91, 99), (r.x + 6, r.centery), (r.x + 10, r.centery + 4), 2)
                    draw_line(s, (82, 91, 99), (r.x + 10, r.centery + 4), (r.x + 17, r.centery - 5), 2)
                draw_text(s, it["label"], (r.x + 24, r.centery), 13, col, False, "ml")
                if it.get("key"):
                    draw_text(s, it["key"], (r.right - 8, r.centery), 12, menu_muted, False, "mr")
                if it.get("sub"):
                    fill_poly(s, col, [(r.right - 14, r.centery - 4), (r.right - 14, r.centery + 4), (r.right - 8, r.centery)])
                yy += 26
            m["rows"] = rows

    # ------------------------------------------------------------------ dialogs
    def dialog_click(self, pos, button):
        d = self.dialog
        for r, action, data in d.get("hits", []):
            if r.collidepoint(pos):
                if action == "close":
                    self.dialog = None
                elif action == "pick":
                    now = time.time()
                    dbl = d.get("sel") == data and now - d.get("t", 0) < 0.45
                    d["sel"], d["t"] = data, now
                    if d["kind"] == "save":
                        d["input"] = data.stem
                    elif dbl:
                        self.dialog_confirm()
                elif action == "ok":
                    self.dialog_confirm()
                return

    def dialog_confirm(self):
        d = self.dialog
        if d["kind"] == "info":
            self.dialog = None
        elif d["kind"] == "open":
            if d.get("sel") is not None:
                path = d["sel"]
                self.dialog = None
                if self.read_scene(path):
                    self.scene_name = path.stem
                    self.say(tr("Opened: {n}").format(n=path.stem))
        elif d["kind"] == "save":
            name = d.get("input", "").strip()
            if name and self.do_save_named(name):
                self.dialog = None

    def dialog_key(self, e):
        d = self.dialog
        if e.key == pygame.K_ESCAPE:
            self.dialog = None
        elif e.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
            self.dialog_confirm()
        elif d["kind"] == "save":
            if e.key == pygame.K_BACKSPACE:
                d["input"] = d.get("input", "")[:-1]
            elif e.unicode and e.unicode.isprintable() and len(d.get("input", "")) < 48:
                d["input"] = d.get("input", "") + e.unicode

    def draw_dialog(self, W, H):
        d = self.dialog
        s = self.screen
        dim = pygame.Surface((W, H), pygame.SRCALPHA)
        dim.fill((16, 24, 38, 120))
        s.blit(dim, (0, 0))
        kind = d["kind"]
        files = self.scene_files() if kind in ("open", "save") else []
        if kind == "info":
            lines = d["lines"]
            width = 600
            height = 90 + 22 * len(lines) + 50
        else:
            width, height = 460, 420
        rect = pygame.Rect((W - width) // 2, max(20, (H - height) // 2), width, height)
        draw_panel(s, rect, 10, UI["panel"], UI["white"])
        draw_text(s, d["title"], (rect.x + 20, rect.y + 16), 17, UI["text"], True)
        hits = []
        y = rect.y + 52
        if kind == "info":
            for line in d["lines"]:
                draw_text(s, line, (rect.x + 24, y), 13, UI["text"])
                y += 22
        else:
            if kind == "save":
                box = pygame.Rect(rect.x + 20, y, rect.w - 40, 32)
                pygame.draw.rect(s, UI["panel"], box, border_radius=6)
                pygame.draw.rect(s, UI["accent"], box, 1, border_radius=6)
                txt = d.get("input", "")
                r = draw_text(s, txt, (box.x + 10, box.centery), 14, UI["text"], False, "ml")
                if int(time.time() * 2) % 2 == 0:
                    pygame.draw.line(s, UI["text"], (r.right + 2, box.y + 7), (r.right + 2, box.bottom - 7))
                y += 46
            draw_text(s, tr("Saved scenes"), (rect.x + 20, y), 12, UI["muted"], True)
            y += 20
            lst = pygame.Rect(rect.x + 20, y, rect.w - 40, rect.bottom - y - 66)
            pygame.draw.rect(s, UI["panel"], lst, border_radius=6)
            pygame.draw.rect(s, UI["border"], lst, 1, border_radius=6)
            rows = max(1, lst.h // 28)
            scroll = int(clamp(d.get("scroll", 0), 0, max(0, len(files) - rows)))
            d["scroll"] = scroll
            if not files:
                draw_text(s, tr("No scenes saved yet."), lst.center, 13, UI["muted"], False, "mc")
            for i, p in enumerate(files[scroll:scroll + rows]):
                r = pygame.Rect(lst.x + 4, lst.y + 4 + i * 28, lst.w - 8, 26)
                if d.get("sel") == p:
                    pygame.draw.rect(s, UI["accent_l"], r, border_radius=4)
                draw_text(s, fit_text(p.stem, r.w - 16, 13), (r.x + 8, r.centery), 13, UI["text"], False, "ml")
                hits.append((r, "pick", p))
        by = rect.bottom - 48
        ok_label = {"open": tr("Open"), "save": tr("Save"), "info": tr("Close")}[kind]
        okr = pygame.Rect(rect.right - 120, by, 100, 32)
        pygame.draw.rect(s, UI["accent"], okr, border_radius=6)
        draw_text(s, ok_label, okr.center, 13, UI["white"], True, "mc")
        hits.append((okr, "ok", None))
        if kind != "info":
            cr = pygame.Rect(rect.right - 230, by, 100, 32)
            pygame.draw.rect(s, UI["panel"], cr, border_radius=6)
            pygame.draw.rect(s, UI["border"], cr, 1, border_radius=6)
            draw_text(s, tr("Cancel"), cr.center, 13, UI["text"], False, "mc")
            hits.append((cr, "close", None))
        d["hits"] = hits

    # ------------------------------------------------------------------ toolbar / bars
    def draw_menubar(self, W):
        s = self.screen
        pygame.draw.rect(s, UI["panel"], (0, 0, W, 28))
        pygame.draw.line(s, UI["border"], (0, 28), (W, 28))
        draw_text(s, "Mecaniq", (12, 14), 15, UI["accent"], True, "ml")
        x = 96
        self.menubar_rects = []
        for i, (lab, _b) in enumerate(self.MENUBAR):
            txt = tr(lab)
            r = pygame.Rect(x, 3, text_width(txt, 13) + 20, 22)
            open_ = bool(self.menus) and self.menus[0].get("owner") == i
            if open_ or (not self.overlay_open() and r.collidepoint(self.mouse)):
                pygame.draw.rect(s, UI["accent_l"], r, border_radius=5)
            draw_text(s, txt, r.center, 13, UI["text"], False, "mc")
            self.menubar_rects.append((r, i))
            self.add_hit(r, "btn", (lambda i=i, r=r: self.open_menu(i, r)) if not open_ else (lambda: setattr(self, "menus", [])))
            x += r.w + 2
        state = tr("Paused") if self.paused else tr("Running")
        dot = UI["muted"] if self.paused else UI["good"]
        title = (self.scene_name or tr("Untitled")) + "   "
        r = draw_text(s, state, (W - 14, 14), 12, UI["muted"], False, "mr")
        draw_circle(s, dot, (r.x - 10, 14), 4)
        draw_text(s, title, (r.x - 22, 14), 12, UI["muted"], False, "mr")

    def draw_toolbar(self, H):
        s = self.screen
        bsz, gap = 34, 2
        x0, y0 = 10, 40
        limit = y0 + max(H - y0 - 44, bsz * 4)
        x, y = x0, y0
        placed = []
        for t in TOOLS:
            if t is None:
                y += 8
                continue
            if y + bsz > limit:
                x += bsz + gap
                y = y0
            placed.append((t, pygame.Rect(x, y, bsz, bsz)))
            y += bsz + gap
        right = max(r.right for _, r in placed)
        bottom = max(r.bottom for _, r in placed)
        panel = pygame.Rect(x0 - 5, y0 - 5, right - x0 + 10, bottom - y0 + 10)
        draw_panel(s, panel, 8)
        self.add_hit(panel, "block")
        for t, r in placed:
            tip = f"{tr(t[1])} ({t[2].upper()})"
            self.ui_button(r, (lambda n=t[0]: self.set_tool(n)), icon=t[0], active=self.tool == t[0], tip=tip)
        return panel

    def draw_bottombar(self, W, H):
        s = self.screen
        bh = 46
        items = [("reset", 38), ("play", 56), ("undo", 38), ("redo", 38), None, ("zoom_out", 38), ("zlabel", 56),
                 ("zoom_in", 38), ("fit", 38), None, ("gravity", 38), ("air", 38), ("grid", 38), ("vectors", 38)]
        total = sum((12 if it is None else it[1] + 3) for it in items) + 10
        x = (W - total) // 2 + 5
        y = H - bh - 8
        bar = pygame.Rect((W - total) // 2, y - 4, total, bh)
        draw_panel(s, bar, 10)
        self.add_hit(bar, "block")
        by = y
        for it in items:
            if it is None:
                x += 12
                continue
            name, wd = it
            r = pygame.Rect(x, by, wd, 38)
            x += wd + 3
            if name == "reset":
                self.ui_button(r, self.reset_sim, icon="reset", tip=tr("Reset to the moment you pressed play"),
                               enabled=self.base_snapshot is not None)
            elif name == "play":
                self.ui_button(r, self.toggle_play, icon="pause" if not self.paused else "play",
                               active=not self.paused, tip=tr("Run / pause (Space)"),
                               color=UI["good"] if self.paused else None)
            elif name == "undo":
                self.ui_button(r, self.do_undo, icon="undo", tip=tr("Undo (Ctrl+Z)"), enabled=bool(self.undo_stack))
            elif name == "redo":
                self.ui_button(r, self.do_redo, icon="redo", tip=tr("Redo (Ctrl+Y)"), enabled=bool(self.redo_stack))
            elif name == "zoom_out":
                self.ui_button(r, lambda: self.zoom_at(1 / 1.25), icon="zoom_out", tip=tr("Zoom out"))
            elif name == "zlabel":
                draw_text(s, f"{int(round(self.zoom / DEFAULT_ZOOM * 100))}%", r.center, 13, UI["text"], True, "mc")
                self.add_hit(r, "btn", lambda: self.zoom_at(DEFAULT_ZOOM / self.zoom), tr("Reset zoom"))
            elif name == "zoom_in":
                self.ui_button(r, lambda: self.zoom_at(1.25), icon="zoom_in", tip=tr("Zoom in"))
            elif name == "fit":
                self.ui_button(r, self.fit_view, icon="fit", tip=tr("Fit view (Home)"))
            elif name == "gravity":
                self.ui_button(r, (lambda r=r: self.open_popup("gravity", r)), icon="gravity",
                               active=self.popup == "gravity", tip=tr("Gravity"))
            elif name == "air":
                self.ui_button(r, (lambda r=r: self.open_popup("air", r)), icon="air",
                               active=self.popup == "air", tip=tr("Air and speed"))
            elif name == "grid":
                self.ui_button(r, lambda: self._toggle("show_grid"), icon="grid", active=self.show_grid, tip=tr("Grid"))
            elif name == "vectors":
                self.ui_button(r, lambda: self._toggle("show_vectors"), icon="vectors", active=self.show_vectors,
                               tip=tr("Velocity vectors (I)"))
        return bar

    def draw_side_panels(self, W, H, toolbar):
        s = self.screen
        self.hit_clip = None
        if self.has_tool_options():
            m = self.col(0, 0, 210, False)
            self.tool_options_content(m)
            r = pygame.Rect(toolbar.right + 10, 40, 230, m.height() + 20)
            draw_panel(s, r, 8)
            self.add_hit(r, "block")
            self.tool_options_content(self.col(r.x + 10, r.y + 10, 210, True))
        self.panel_rect = None
        if self.show_panel and self.has_props():
            width = 250
            m = self.col(0, 0, width - 24, False)
            self.props_content(m)
            full = m.height() + 22
            avail = H - 40 - 70
            h = min(full, avail)
            rect = pygame.Rect(W - width - 10, 40, width, h)
            self.panel_rect = rect
            self.panel_max_scroll = max(0, full - h)
            self.panel_scroll = int(clamp(getattr(self, "panel_scroll", 0), 0, self.panel_max_scroll))
            draw_panel(s, rect, 10)
            self.add_hit(rect, "block")
            s.set_clip(rect.inflate(-2, -2))
            self.hit_clip = rect
            self.props_content(self.col(rect.x + 12, rect.y + 11 - self.panel_scroll, width - 24, True))
            self.hit_clip = None
            s.set_clip(None)
        else:
            self.panel_max_scroll = 0

    def draw_status(self, W, H, bar):
        s = self.screen
        if time.time() < self.status_until and self.status:
            txt = fit_text(self.status, W - 60, 13)
            wd = text_width(txt, 13) + 28
            r = pygame.Rect((W - wd) // 2, bar.top - 40, wd, 30)
            draw_panel(s, r, 15, (34, 42, 56), (34, 42, 56))
            draw_text(s, txt, r.center, 13, (240, 244, 250), False, "mc")

    def draw_tooltip(self, W, H):
        if self.overlay_open() or self.drag or self.slider_drag is not None:
            self.hover_key = None
            return
        tip = None
        key = None
        for rect, kind, data, t in reversed(self.hits):
            if rect.collidepoint(self.mouse):
                if t:
                    tip, key = t, (rect.x, rect.y, t)
                break
        if key != self.hover_key:
            self.hover_key, self.hover_since = key, time.time()
            return
        if tip and time.time() - self.hover_since > 0.45:
            wd = text_width(tip, 12) + 18
            r = pygame.Rect(min(self.mouse[0] + 14, W - wd - 4), min(self.mouse[1] + 20, H - 30), wd, 24)
            draw_panel(self.screen, r, 6, (34, 42, 56), (34, 42, 56), shadow=False)
            draw_text(self.screen, tip, r.center, 12, (240, 244, 250), False, "mc")

    def draw_scale_bar(self, W, H):
        s = self.screen
        want = 90.0
        meters = want / (M * self.zoom)
        nice = 0.01
        for c in (0.01, 0.02, 0.05, 0.1, 0.2, 0.5, 1, 2, 5, 10, 20, 50, 100, 200, 500, 1000, 2000, 5000):
            nice = c
            if c >= meters:
                break
        px = nice * M * self.zoom
        x, y = 16, H - 26
        col = (40, 48, 62) if self.world.palette != "night" else (225, 232, 245)
        draw_line(s, col, (x, y), (x + px, y), 2)
        draw_line(s, col, (x, y - 5), (x, y + 5), 2)
        draw_line(s, col, (x + px, y - 5), (x + px, y + 5), 2)
        label = f"{fmt_num(nice * 100, 0)} cm" if nice < 1 else f"{fmt_num(nice, 0)} m"
        draw_text(s, label, (x + px / 2, y - 8), 12, col, True, "bc")

    def update_cursor(self):
        want = "cross" if (self.tool in CREATE_TOOLS or self.tool in POINT_TOOLS) and self.mouse_in_canvas() \
            and not self.overlay_open() else "arrow"
        if want != self._cursor:
            self._cursor = want
            try:
                pygame.mouse.set_cursor(pygame.SYSTEM_CURSOR_CROSSHAIR if want == "cross" else pygame.SYSTEM_CURSOR_ARROW)
            except Exception:
                pass


    # ------------------------------------------------------------------ scene rendering
    def draw_background(self, W, H):
        key = (W, H, self.world.palette)
        if self._bg_key != key:
            p = PALETTES[self.world.palette]
            bg = pygame.Surface((W, H))
            for y in range(H):
                pygame.draw.line(bg, lerp_color(p["top"], p["bottom"], y / max(1, H - 1)), (0, y), (W, y))
            self._bg, self._bg_key = bg, key
        self.screen.blit(self._bg, (0, 0))

    def draw_grid(self, W, H):
        if not self.show_grid:
            return
        s = self.screen
        step = M
        while step * self.zoom < 14:
            step *= 5
        night = self.world.palette == "night"
        base = lerp_color(PALETTES[self.world.palette]["bottom"], (255, 255, 255), 0.12 if night else 0.45)
        major = lerp_color(base, (0, 0, 0), 0.10)
        x0, y0 = self.s2w((0, 0))
        x1, y1 = self.s2w((W, H))
        i = int(math.floor(x0 / step))
        while i * step <= x1:
            sx = int(i * step * self.zoom + self.pan[0])
            pygame.draw.line(s, major if i % 5 == 0 else base, (sx, 0), (sx, H))
            i += 1
        j = int(math.floor(y0 / step))
        while j * step <= y1:
            sy = int(j * step * self.zoom + self.pan[1])
            pygame.draw.line(s, major if j % 5 == 0 else base, (0, sy), (W, sy))
            j += 1

    def draw_obj(self, s, o, selected, W, H):
        z = self.zoom
        px, py = self.pan
        bx, by = o.body.position
        a = o.body.angle
        c, sn = math.cos(a), math.sin(a)

        def tp(p):
            return ((bx + c * p[0] - sn * p[1]) * z + px, (by + sn * p[0] + c * p[1]) * z + py)

        fill, edge, k, g = o.color, UI["outline"], o.kind, o.geom
        if k == "circle":
            cen = tp((0, 0))
            r = g["r"] * z
            draw_circle(s, fill, cen, r, edge, 1)
            draw_line(s, edge, cen, tp((g["r"], 0)), 1.0)
            if selected:
                draw_circle(s, None, cen, r + 2, UI["sel"], 3)
        elif k == "gear" and g.get("internal", False):
            # Dibujar el anillo por piezas para no rellenar el hueco.
            for piece in internal_gear_pieces(g["r"], g["teeth"]):
                fill_poly(s, fill, [tp(p) for p in piece])

            outer_pts = [tp(p) for p in g["pts"]]
            inner_pts = [
                tp(p)
                for p in internal_gear_inner_outline(g["r"], g["teeth"])
            ]

            outline_poly(s, edge, outer_pts)
            outline_poly(s, edge, inner_pts)

            if selected:
                outline_poly(s, UI["sel"], outer_pts, 3)
                outline_poly(s, UI["sel"], inner_pts, 3)

        elif k in ("poly", "gear"):
            pts = [tp(p) for p in g["pts"]]
            fill_poly(s, fill, pts)
            outline_poly(s, edge, pts)

            if k == "gear":
                draw_circle(s, darken(fill, 0.82), tp((0, 0)), g["r"] * 0.2 * z, edge, 1)

            if selected:
                pygame.draw.polygon(s, UI["sel"], _ipts(pts), 3)
        elif k == "plane":
            pts = clip_poly_rect([tp(p) for p in g["pts"]], -6, -6, W + 6, H + 6)
            if len(pts) >= 3:
                fill_poly(s, fill, pts)
            seg = clip_segment(tp((-PLANE_EXTENT, 0)), tp((PLANE_EXTENT, 0)), -6, -6, W + 6, H + 6)
            if seg:
                if selected:
                    draw_line(s, UI["sel"], seg[0], seg[1], 6.0)
                draw_line(s, edge, seg[0], seg[1], 2.0)
        else:
            if k == "brush":
                pts = [tp(p) for p in g["pts"]]
            else:
                h = g["len"] / 2.0
                pts = [tp((-h, 0)), tp((h, 0))]
            wpx = max(2.0, 2 * g["r"] * z)
            if selected:
                draw_polyline(s, UI["sel"], pts, wpx + 6, True)
            draw_polyline(s, edge, pts, wpx + 2, True)
            draw_polyline(s, fill, pts, wpx, True)

    def draw_spring(self, s, a, b, selected=False):
        dx, dy = b[0] - a[0], b[1] - a[1]
        ln = math.hypot(dx, dy)
        if ln < 2:
            return
        ux, uy = dx / ln, dy / ln
        nx, ny = -uy, ux
        n = max(4, min(80, int(ln / 10)))
        n += n % 2
        stub = min(12.0, ln * 0.15)
        body = ln - 2 * stub
        pts = [a, (a[0] + ux * stub, a[1] + uy * stub)]
        for i in range(1, n):
            t = stub + body * i / n
            off = 6 if i % 2 else -6
            pts.append((a[0] + ux * t + nx * off, a[1] + uy * t + ny * off))
        pts += [(b[0] - ux * stub, b[1] - uy * stub), b]
        if selected:
            draw_polyline(s, UI["sel"], pts, 6, True)
        col = (72, 78, 102) if self.world.palette != "night" else (210, 216, 232)
        draw_polyline(s, col, pts, 2, True)
        draw_circle(s, col, a, 3.5)
        draw_circle(s, col, b, 3.5)

    def draw_joints(self, s):
        z = self.zoom
        for j in self.world.joints:
            if j.kind == "pin":
                continue
            a = self.w2s(self.world.joint_anchor(j, "a"))
            sel = j is self.sel_item
            if j.kind == "hinge":
                # A hinge is drawn as a distinct sky-blue mechanical marker,
                # not as part of the body it is attached to.
                endpoint = bool(j.props.get("chain_endpoint"))
                r = max(9.0, 7.0 * z) if endpoint else max(7.0, 5.5 * z)
                if endpoint:
                    draw_circle(s, None, a, r + 4, (255, 190, 75), 2)
                draw_circle(s, (135, 206, 235), a, r, (255, 255, 255), 2)
                draw_circle(s, UI["outline"], a, max(2.0, r * 0.30))
                if j.props.get("motor"):
                    draw_circle(s, None, a, r + 4, ORANGE, 2)
            elif j.kind == "weld":
                r = max(4.0, 3 * z)
                draw_line(s, UI["bad"], (a[0] - r, a[1] - r), (a[0] + r, a[1] + r), 2.5)
                draw_line(s, UI["bad"], (a[0] - r, a[1] + r), (a[0] + r, a[1] - r), 2.5)
            elif j.kind == "spring":
                self.draw_spring(s, a, self.w2s(self.world.joint_anchor(j, "b")), sel)
                continue
            if sel:
                draw_circle(s, None, a, 12, UI["sel"], 3)

    def draw_gadgets(self, s):
        w = self.world
        running = not self.paused
        # MECANIQ_TRAIL_FADE_RENDER
        if self.show_trails:
            tracers = [
                g for g in w.gadgets
                if g.kind == "tracer" and len(g.trail) > 1
            ]

            if tracers:
                size = s.get_size()

                # Reutilizar la superficie mientras conserve el tamaño.
                if (
                    self._trail_layer is None
                    or self._trail_layer.get_size() != size
                ):
                    self._trail_layer = pygame.Surface(
                        size, pygame.SRCALPHA
                    )

                layer = self._trail_layer
                layer.fill((0, 0, 0, 0))

                now = time.monotonic()

                for tracer in tracers:
                    trail = tracer.trail

                    duration = max(
                        0.1,
                        float(tracer.props.get("trail_duration", 5.0))
                    )
                    color = tracer.props.get(
                        "color", (226, 70, 70)
                    )

                    # Convertir cada punto a coordenadas de pantalla
                    # una sola vez, evitando listas temporales y slices.
                    previous = self.w2s(trail[0][1])
                    previous = (
                        round(previous[0]),
                        round(previous[1])
                    )

                    for i in range(1, len(trail)):
                        t1, p1 = trail[i]

                        current = self.w2s(p1)
                        current = (
                            round(current[0]),
                            round(current[1])
                        )

                        age = max(0.0, now - t1)
                        remaining = max(
                            0.0, 1.0 - age / duration
                        )

                        if remaining > 0.0:
                            alpha = int(255 * remaining ** 1.5)

                            pygame.draw.line(
                                layer,
                                (*color, alpha),
                                previous,
                                current,
                                2
                            )

                        previous = current

                s.blit(layer, (0, 0))
        for g in w.gadgets:
            p = self.w2s(w.gadget_pos(g))
            ang = w.gadget_angle(g)
            ux, uy = math.cos(ang), math.sin(ang)
            nx, ny = -uy, ux
            sel = g is self.sel_item
            col = g.props.get("color", (226, 70, 70))
            if g.kind == "tracer":
                draw_circle(s, col, p, 4.5, UI["outline"], 1)
            elif g.kind == "thruster":
                nozzle = [(p[0] + nx * 5, p[1] + ny * 5), (p[0] + nx * 8 - ux * 10, p[1] + ny * 8 - uy * 10),
                          (p[0] - nx * 8 - ux * 10, p[1] - ny * 8 - uy * 10), (p[0] - nx * 5, p[1] - ny * 5)]
                if running and g.props.get("on", True) and g.props.get("force", 0) > 0:
                    fl = 14 + 5 * math.sin(time.time() * 45) + g.props.get("force", 0) * 0.06
                    tail = (p[0] - ux * (10 + fl), p[1] - uy * (10 + fl))
                    fill_poly(s, ORANGE, [nozzle[1], nozzle[2], tail])
                    fill_poly(s, YELLOW, [(p[0] + nx * 3 - ux * 10, p[1] + ny * 3 - uy * 10),
                                          (p[0] - nx * 3 - ux * 10, p[1] - ny * 3 - uy * 10),
                                          (p[0] - ux * (10 + fl * 0.55), p[1] - uy * (10 + fl * 0.55))])
                fill_poly(s, (150, 158, 172), nozzle)
                outline_poly(s, UI["outline"], nozzle)
            elif g.kind == "laser":
                body = [(p[0] + nx * 6 - ux * 8, p[1] + ny * 6 - uy * 8), (p[0] + nx * 6 + ux * 8, p[1] + ny * 6 + uy * 8),
                        (p[0] - nx * 6 + ux * 8, p[1] - ny * 6 + uy * 8), (p[0] - nx * 6 - ux * 8, p[1] - ny * 6 - uy * 8)]
                fill_poly(s, (60, 66, 80), body)
                outline_poly(s, UI["outline"], body)
                draw_circle(s, col, (p[0] + ux * 8, p[1] + uy * 8), 2.5)
            if sel:
                draw_circle(s, None, p, 13, UI["sel"], 3)

    def draw_lasers(self, s, W, H):
        for g in self.world.gadgets:
            if g.kind != "laser":
                continue
            try:
                pts = self.world.trace_laser(g)
            except Exception:
                continue
            col = g.props.get("color", (240, 40, 40))
            glow = lerp_color(col, (255, 255, 255), 0.55)
            sp = [self.w2s(p) for p in pts]
            segs = []
            for i in range(len(sp) - 1):
                seg = clip_segment(sp[i], sp[i + 1], -20, -20, W + 20, H + 20)
                if seg:
                    segs.append(seg)
            for a, b in segs:
                draw_line(s, glow, a, b, 6.0)
            for a, b in segs:
                draw_line(s, col, a, b, 2.0)

    def draw_vectors(self, s):
        for o in self.world.objs:
            if o.fixed or o.kind == "plane":
                continue
            v = o.body.velocity
            sp = math.hypot(v[0], v[1])
            if sp < 3:
                continue
            a = self.w2s(o.pos())
            k = min(0.4 * self.zoom, 300.0 / sp)
            draw_arrow(s, UI["bad"], a, (a[0] + v[0] * k, a[1] + v[1] * k), 2.0, 9)

    # ------------------------------------------------------------------ previews
    def draw_dashed(self, s, col, a, b, dash=8, w=2.0):
        ln = math.hypot(b[0] - a[0], b[1] - a[1])
        if ln < 1:
            return
        n = int(ln // (dash * 2)) + 1
        for i in range(n):
            t0 = i * dash * 2 / ln
            t1 = min(1.0, (i * 2 + 1) * dash / ln)
            draw_line(s, col, (lerp(a[0], b[0], t0), lerp(a[1], b[1], t0)), (lerp(a[0], b[0], t1), lerp(a[1], b[1], t1)), w)

    def size_label(self, text):
        s = self.screen
        x, y = self.mouse[0] + 16, self.mouse[1] + 18
        wd = text_width(text, 12, True) + 14
        r = pygame.Rect(x, y, wd, 22)
        draw_panel(s, r, 6, (34, 42, 56), (34, 42, 56), shadow=False)
        draw_text(s, text, r.center, 12, (240, 244, 250), True, "mc")

    def draw_previews(self, s):
        acc = UI["accent"]
        d = self.drag
        z = self.zoom
        if d:
            t = d["tool"]
            if t == "move" and d.get("box"):
                r = pygame.Rect(d["p0"], (d["p1"][0] - d["p0"][0], d["p1"][1] - d["p0"][1]))
                r.normalize()
                if r.w > 1 and r.h > 1:
                    veil = pygame.Surface((r.w, r.h), pygame.SRCALPHA)
                    veil.fill((47, 128, 224, 38))
                    s.blit(veil, r.topleft)
                    pygame.draw.rect(s, acc, r, 1)
            elif t in ("box", "circle", "gear", "plane", "cut", "spring", "thruster", "laser"):
                p0, p1 = d["p0"], d["p1"]
                a, b = self.w2s(p0), self.w2s(p1)
                if t == "box":
                    dx, dy = p1[0] - p0[0], p1[1] - p0[1]
                    if self.shift_down():
                        m = max(abs(dx), abs(dy))
                        dx, dy = math.copysign(m, dx or 1), math.copysign(m, dy or 1)
                    q = self.w2s((p0[0] + dx, p0[1] + dy))
                    pts = [a, (q[0], a[1]), q, (a[0], q[1])]
                    outline_poly(s, acc, pts, 2)
                    self.size_label(f"{fmt_num(abs(dx) / M, 2)} x {fmt_num(abs(dy) / M, 2)} m")
                elif t in ("circle", "gear"):
                    r = vdist(p0, p1)
                    if t == "gear":
                        teeth = int(self.tool_opts["gear_teeth"]) or int(clamp(round(2 * math.pi * max(r, 6) / 24.0), 6, 48))
                        radius = max(r, 6)

                        if self.tool_opts["gear_internal"]:
                            outer = internal_gear_outer_outline(radius, teeth)
                            inner = internal_gear_inner_outline(radius, teeth)

                            outline_poly(
                                s, acc,
                                [(a[0] + x * z, a[1] + y * z) for x, y in outer],
                                2
                            )
                            outline_poly(
                                s, acc,
                                [(a[0] + x * z, a[1] + y * z) for x, y in inner],
                                2
                            )
                        else:
                            outline_poly(
                                s, acc,
                                [(a[0] + x * z, a[1] + y * z)
                                 for x, y in gear_outline(radius, teeth)],
                                2
                            )
                    else:
                        draw_circle(s, None, a, r * z, acc, 2)
                        draw_line(s, acc, a, b, 1.0)
                    self.size_label(f"r = {fmt_num(r / M, 2)} m")
                elif t == "plane":
                    draw_line(s, acc, a, b, 3.0)
                    ln = vdist(a, b)
                    if ln > 4:
                        nx, ny = -(b[1] - a[1]) / ln, (b[0] - a[0]) / ln
                        for i in range(int(ln // 14) + 1):
                            q = (lerp(a[0], b[0], min(1.0, i * 14 / ln)), lerp(a[1], b[1], min(1.0, i * 14 / ln)))
                            draw_line(s, acc, q, (q[0] + nx * 12 - (b[0] - a[0]) / ln * 8, q[1] + ny * 12 - (b[1] - a[1]) / ln * 8), 1.0)
                elif t == "cut":
                    self.draw_dashed(s, UI["bad"], a, b)
                elif t == "spring":
                    self.draw_spring(s, a, b)
                    self.size_label(f"{fmt_num(vdist(p0, p1) / M, 2)} m")
                else:
                    draw_arrow(s, acc if t == "thruster" else (240, 60, 60), a, b, 2.5, 11)
            elif t == "polygon":
                pts = [self.w2s(p) for p in d["pts"]]
                if len(pts) > 1:
                    draw_polyline(s, acc, pts, 2, True)
                    self.draw_dashed(s, acc, pts[-1], pts[0], 5, 1.0)
            elif t == "brush":
                pts = [self.w2s(p) for p in d["pts"]]
                draw_polyline(s, (170, 180, 198), pts, max(2.0, 2 * self.tool_opts["brush_r"] * z), True)
            elif t == "chain":
                preview_points = list(d["pts"])
                current = d.get("cur")

                if current is not None and vdist(preview_points[-1], current) > 1e-6:
                    preview_points.append(current)

                if len(preview_points) >= 2:
                    total = sum(
                        vdist(preview_points[i], preview_points[i + 1])
                        for i in range(len(preview_points) - 1)
                    )

                    spacing = max(
                        float(self.tool_opts["chain_len"]),
                        total / float(MAX_CHAIN_LINKS)
                    )

                    close_preview = (
                        len(preview_points) >= 3
                        and total >= self.tool_opts["chain_len"] * 1.5
                        and vdist(preview_points[0], preview_points[-1])
                            <= self._tol(14.0)
                    )

                    if close_preview:
                        preview_points[-1] = preview_points[0]

                    nodes = resample_path(preview_points, spacing)
                    endpoint = preview_points[-1]

                    if not nodes:
                        nodes = [preview_points[0]]

                    if vdist(nodes[-1], endpoint) <= spacing * 0.3:
                        nodes[-1] = endpoint
                    elif vdist(nodes[-1], endpoint) > 1e-6:
                        nodes.append(endpoint)

                    width = max(
                        2.0,
                        2.0 * self.tool_opts["chain_r"] * z
                    )
                    link_color = (92, 98, 110)
                    pin_radius = max(2.0, width * 0.38)

                    # Eslabones provisionales dibujados en pantalla.
                    # No crean objetos, cuerpos ni constraints físicos.
                    for i in range(len(nodes) - 1):
                        a = self.w2s(nodes[i])
                        b = self.w2s(nodes[i + 1])

                        draw_line(s, UI["outline"], a, b, width + 3)
                        draw_line(s, link_color, a, b, width)

                        draw_circle(
                            s, link_color, a, pin_radius, UI["outline"], 1
                        )
                        draw_circle(
                            s, link_color, b, pin_radius, UI["outline"], 1
                        )

                    if close_preview:
                        draw_circle(
                            s, None, self.w2s(preview_points[0]),
                            max(10, width), UI["good"], 3
                        )
        if self.poly_click:
            pts = [self.w2s(p) for p in self.poly_click]
            draw_polyline(s, acc, pts + [self.mouse], 2, True)
            for i, p in enumerate(pts):
                draw_circle(s, (255, 255, 255) if i else acc, p, 4, acc, 2)
            if len(pts) >= 3 and vdist(pts[0], self.mouse) < 10:
                draw_circle(s, None, pts[0], 9, UI["good"], 2)
        if (self.tool in POINT_TOOLS or self.tool in ("brush", "polygon", "box", "circle", "gear", "chain")) \
                and not d and self.mouse_in_canvas() and not self.overlay_open() and not self.poly_click:
            if self.tool == "brush":
                draw_circle(s, None, self.mouse, max(2.0, self.tool_opts["brush_r"] * z), (150, 160, 178), 1)
            else:
                draw_circle(s, None, self.mouse, 7, acc, 2)

    # ------------------------------------------------------------------ frame
    def draw_world(self, s, W, H):
        sel = set(id(o) for o in self.sel)
        for o in self.world.objs:
            self.draw_obj(s, o, id(o) in sel, W, H)
        self.draw_lasers(s, W, H)
        self.draw_joints(s)
        self.draw_gadgets(s)
        if self.show_vectors:
            self.draw_vectors(s)
        self.draw_previews(s)

    def render(self):
        surf = pygame.display.get_surface()
        if surf is not None:
            self.screen = surf
        s = self.screen
        W, H = s.get_size()
        self.hits = []
        self.hit_clip = None
        self.draw_background(W, H)
        self.draw_grid(W, H)
        self.draw_world(s, W, H)
        self.draw_scale_bar(W, H)
        self.update_menu_hover()
        self.draw_menubar(W)
        toolbar = self.draw_toolbar(H)
        bar = self.draw_bottombar(W, H)
        self.draw_side_panels(W, H, toolbar)
        self.draw_popup(W, H)
        self.draw_status(W, H, bar)
        self.draw_menus(W, H)
        if self.dialog:
            self.draw_dialog(W, H)
        self.draw_tooltip(W, H)
        self.update_cursor()
        pygame.display.flip()

    def run(self):
        acc = 0.0
        while self.running:
            frame = min(self.clock.tick(60) / 1000.0, 0.05)
            for e in pygame.event.get():
                self.handle_event(e)
            if not self.paused:
                acc += frame * self.world.speed
                steps = 0
                while acc >= FIXED_DT and steps < 8:
                    self.world.step(FIXED_DT)
                    acc -= FIXED_DT
                    steps += 1
                if steps == 8:
                    acc = 0.0
                self.world.sample_tracers()
                if self.world.cull():
                    self.prune_selection()
            else:
                acc = 0.0
            self.render()
        pygame.quit()


# -----------------------------------------------------------------------------
# Spanish translations
# -----------------------------------------------------------------------------
ES.update({
    # tools
    "Move": "Mover", "Drag": "Arrastrar", "Rotate": "Rotar", "Scale": "Escalar", "Cut": "Cortar",
    "Polygon": "Poligono", "Brush": "Pincel", "Box": "Caja", "Circle": "Circulo", "Gear": "Engranaje", "Internal gear": "Engranaje interno",
    "Plane": "Plano", "Chain": "Cadena", "Spring": "Resorte", "Fixate": "Fijar", "Hinge": "Bisagra",
    "Tracer": "Trazador", "Thruster": "Propulsor", "Laser pen": "Puntero laser",
    "Ellipse": "Elipse", "Chain link": "Eslabon", "Chain link joint": "Union de eslabon",
    "Move: click to select, drag to move, drag empty space to box-select (Shift adds).":
        "Mover: clic para seleccionar, arrastra para mover, arrastra en vacio para seleccionar con recuadro (Mayus anade).",
    "Drag: grab objects and pull them with a force while the simulation runs.":
        "Arrastrar: agarra objetos y tira de ellos con una fuerza mientras corre la simulacion.",
    "Rotate: drag an object around its centre (Shift snaps to 15 degrees).":
        "Rotar: arrastra un objeto alrededor de su centro (Mayus ajusta a 15 grados).",
    "Scale: drag an object to stretch it. Shift = proportional, Ctrl = whole multiples.":
        "Escalar: arrastra un objeto para estirarlo. Mayus = proporcional, Ctrl = multiplos enteros.",
    "Cut: draw a line completely through an object to split it.":
        "Cortar: traza una linea que atraviese por completo un objeto para dividirlo.",
    "Polygon: draw freehand and release to close. Hold Shift for straight edges (Enter closes).":
        "Poligono: dibuja a mano alzada y suelta para cerrar. Con Mayus, bordes rectos (Enter cierra).",
    "Brush: paint a solid stroke.": "Pincel: pinta un trazo solido.",
    "Box: drag from corner to corner. Hold Shift for a square.":
        "Caja: arrastra de esquina a esquina. Con Mayus, un cuadrado.",
    "Circle: drag out from the centre.": "Circulo: arrastra desde el centro.",
    "Gear: drag out from the centre. It gets an axle automatically.":
        "Engranaje: arrastra desde el centro. Recibe un eje automaticamente.",
    "Plane: drag a line; the solid side is on the right of the drag direction.":
        "Plano: arrastra una linea; el lado solido queda a la derecha del sentido del arrastre.",
    "Chain: draw a path. Ends attach to objects, or to the background if enabled.":
        "Cadena: dibuja un camino. Los extremos se unen a objetos, o al fondo si esta activado.",
    "Spring: press on one object (or the background), drag, release on another.":
        "Resorte: pulsa sobre un objeto (o el fondo), arrastra y suelta sobre otro.",
    "Fixate: click an object to weld it to the object behind it, or to the background.":
        "Fijar: clic en un objeto para soldarlo al que tiene detras, o al fondo.",
    "Hinge: click to pin an object to the one behind it, or to the background.":
        "Bisagra: clic para articular un objeto con el que tiene detras, o con el fondo.",
    "Tracer: click an object to draw the path of that point.":
        "Trazador: clic en un objeto para dibujar la trayectoria de ese punto.",
    "Thruster: press on an object and drag to set the push direction.":
        "Propulsor: pulsa sobre un objeto y arrastra para fijar la direccion del empuje.",
    "Laser pen: press and drag to aim. Set object light (mirror / refract) in the panel.":
        "Puntero laser: pulsa y arrastra para apuntar. Configura la luz del objeto (espejo / refraccion) en el panel.",
    # status / actions
    "Welcome! Press Space to run the physics. Ctrl+N starts an empty scene.":
        "Bienvenido. Pulsa Espacio para ejecutar la fisica. Ctrl+N empieza una escena vacia.",
    "Undo": "Deshacer", "Redo": "Rehacer",
    "Simulation running. Space pauses.": "Simulacion en marcha. Espacio la pausa.",
    "Paused: build and edit freely.": "En pausa: construye y edita con libertad.",
    "Nothing to reset: the scene was edited since the simulation started.":
        "Nada que reiniciar: la escena se edito despues de iniciar la simulacion.",
    "Scene reset to the moment you pressed play.": "Escena restaurada al momento en que pulsaste play.",
    "Save failed: {e}": "Error al guardar: {e}",
    "No saved scene yet. Press F5 to quick-save one first.": "Aun no hay escena guardada. Pulsa F5 para guardar una.",
    "Could not load scene: {e}": "No se pudo cargar la escena: {e}",
    "This file is not a Mecaniq 2.0 scene (old v1 scenes are not compatible).":
        "Este archivo no es una escena de Mecaniq 2.0 (las escenas v1 antiguas no son compatibles).",
    "Quick-saved to {p}": "Guardado rapido en {p}", "Quick-loaded.": "Carga rapida hecha.",
    "New empty scene. Ctrl+Z brings the old one back.": "Escena nueva y vacia. Ctrl+Z recupera la anterior.",
    "Save scene": "Guardar escena", "Open scene": "Abrir escena", "Saved: {n}": "Guardado: {n}",
    "Opened: {n}": "Abierto: {n}", "Copied {n} object(s).": "Copiados {n} objeto(s).",
    "Select an object first.": "Selecciona primero un objeto.", "Material: {m}": "Material: {m}",
    "Fixed in place.": "Fijado en su sitio.", "Released.": "Liberado.",
    "Planes and chain links cannot be scaled.": "Los planos y eslabones no se pueden escalar.",
    "Cut done.": "Corte hecho.",
    "Nothing was cut: draw the line completely through an object.":
        "No se corto nada: traza la linea atravesando por completo un objeto.",
    "The outline crosses itself.": "El contorno se cruza consigo mismo.",
    "Not enough points for a polygon.": "No hay puntos suficientes para un poligono.",
    "Chain made of {n} links.": "Cadena de {n} eslabones.",
    "A spring needs at least one object at an end.": "Un resorte necesita al menos un objeto en un extremo.",
    "Click on an object.": "Haz clic sobre un objeto.",
    "Both sides are immovable: nothing to connect.": "Ambos lados son inmoviles: no hay nada que conectar.",
    "A thruster must be attached to a movable object.": "Un propulsor debe ir unido a un objeto movil.",
    # context menu / edit
    "Clone": "Clonar", "Delete": "Eliminar", "Fixed in place": "Fijo en su sitio", "Material": "Material",
    "Bring to front": "Traer al frente", "Send to back": "Enviar al fondo", "Paste": "Pegar",
    "Select all": "Seleccionar todo", "Fit view": "Ajustar vista",
    # panels
    "{n} objects": "{n} objetos", "Mass": "Masa", "Speed": "Velocidad", "Color": "Color", "Hue": "Tono",
    "Default": "Normal", "Wood": "Madera", "Rubber": "Goma", "Ice": "Hielo", "Metal": "Metal",
    "Density (kg/m2)": "Densidad (kg/m2)", "Friction": "Rozamiento", "Bounciness": "Rebote",
    "Collide": "Colisionar", "Light": "Luz", "Absorb": "Absorber", "Refract": "Refractar", "Mirror": "Espejo",
    "Refraction index": "Indice de refraccion", "To front": "Al frente", "To back": "Al fondo",
    "Motor": "Motor", "Speed (rad/s)": "Velocidad (rad/s)", "Torque (N m)": "Par (N m)",
    "Gear motor": "Motor del engranaje", "Reverse motor": "Motor en reversa",
    "Revolutions (RPM)": "Revoluciones (RPM)", "This gear has no axle hinge.": "Este engranaje no tiene bisagra en su eje.",
    "Stiffness": "Rigidez", "Damping": "Amortiguacion", "Rest length (m)": "Longitud en reposo (m)",
    "Joint": "Union", "Welds two objects together (or one to the background).":
        "Suelda dos objetos entre si (o uno al fondo).",
    "Active": "Activo", "Force (N)": "Fuerza (N)", "Clear trail": "Borrar rastro",
    "Brush size (cm)": "Tamano del pincel (cm)", "Teeth (0 = auto)": "Dientes (0 = auto)", "Hollow gear (internal teeth)": "Engranaje hueco (dientes internos)", "auto": "auto",
    "Link length (cm)": "Longitud de eslabon (cm)", "Link thickness (cm)": "Grosor de eslabon (cm)",
    "Pin ends to background": "Anclar extremos al fondo", "Create as motor": "Crear como motor",
    "Gravity": "Gravedad", "Earth": "Tierra", "Moon": "Luna", "Mars": "Marte", "Zero": "Cero",
    "Strength (m/s2)": "Intensidad (m/s2)", "Direction (deg)": "Direccion (grados)",
    "Air and speed": "Aire y velocidad", "Air friction": "Rozamiento del aire", "Simulation speed": "Velocidad de simulacion",
    # menus
    "File": "Archivo", "Edit": "Editar", "View": "Ver", "Scene": "Escena", "Help": "Ayuda",
    "New scene": "Nueva escena", "Open...": "Abrir...", "Save": "Guardar", "Save as...": "Guardar como...",
    "Quick save": "Guardado rapido", "Quick load": "Carga rapida", "Exit": "Salir",
    "Copy": "Copiar", "Grid": "Cuadricula", "Velocity vectors": "Vectores de velocidad",
    "Tracer trails": "Rastros de trazadores", "Properties panel": "Panel de propiedades",
    "Reset zoom": "Zoom 100%", "Background": "Fondo", "Reset simulation": "Reiniciar simulacion",
    "Clear tracer trails": "Borrar rastros", "Day": "Dia", "Sunset": "Atardecer", "Night": "Noche", "Paper": "Papel",
    "Keyboard shortcuts": "Atajos de teclado", "Language": "Idioma", "About Mecaniq": "Acerca de Mecaniq",
    "A 2D physics sandbox in the spirit of Algodoo.": "Un laboratorio de fisica 2D inspirado en Algodoo.",
    "Built with Python, pygame-ce and Pymunk (Chipmunk2D).": "Hecho con Python, pygame-ce y Pymunk (Chipmunk2D).",
    "All code and artwork are original.": "Todo el codigo y las ilustraciones son originales.",
    "Paused": "Pausado", "Running": "En marcha", "Untitled": "Sin titulo",
    # bars / dialogs
    "Reset to the moment you pressed play": "Volver al momento en que pulsaste play",
    "Run / pause (Space)": "Ejecutar / pausar (Espacio)", "Undo (Ctrl+Z)": "Deshacer (Ctrl+Z)",
    "Redo (Ctrl+Y)": "Rehacer (Ctrl+Y)", "Zoom out": "Alejar", "Zoom in": "Acercar",
    "Fit view (Home)": "Ajustar vista (Inicio)", "Velocity vectors (I)": "Vectores de velocidad (I)",
    "Saved scenes": "Escenas guardadas", "No scenes saved yet.": "Aun no hay escenas guardadas.",
    "Open": "Abrir", "Close": "Cerrar", "Cancel": "Cancelar",
    # help text
    "Space: run / pause          Ctrl+Z / Ctrl+Y: undo / redo":
        "Espacio: ejecutar / pausar          Ctrl+Z / Ctrl+Y: deshacer / rehacer",
    "Tools: M move, D drag, E rotate, R scale, T cut, P polygon, B brush, X box, C circle,":
        "Herramientas: M mover, D arrastrar, E rotar, R escalar, T cortar, P poligono, B pincel, X caja, C circulo,",
    "       G gear, A plane, N chain, S spring, F fixate, H hinge, Q tracer, O thruster, L laser":
        "       G engranaje, A plano, N cadena, S resorte, F fijar, H bisagra, Q trazador, O propulsor, L laser",
    "Mouse wheel: zoom        Middle or right drag: pan        Right click: context menu":
        "Rueda: zoom        Arrastrar con boton central o derecho: desplazar        Clic derecho: menu contextual",
    "Shift + drag (Scale): proportional      Ctrl + drag (Scale): whole multiples":
        "Mayus + arrastrar (Escalar): proporcional      Ctrl + arrastrar (Escalar): multiplos enteros",
    "Shift + click (Polygon): straight edges, Enter closes      Shift + click: add to selection":
        "Mayus + clic (Poligono): bordes rectos, Enter cierra      Mayus + clic: anadir a la seleccion",
    "Ctrl+C / Ctrl+V / Ctrl+D: copy / paste / clone      Ctrl+A: select all      Del: delete":
        "Ctrl+C / Ctrl+V / Ctrl+D: copiar / pegar / clonar      Ctrl+A: seleccionar todo      Supr: eliminar",
    "K: fix / release the selection      0-4: materials      I: velocity vectors":
        "K: fijar / liberar la seleccion      0-4: materiales      I: vectores de velocidad",
    "[ and ]: gravity down / up      Tab: properties panel      Home: fit view":
        "[ y ]: bajar / subir gravedad      Tab: panel de propiedades      Inicio: ajustar vista",
    "Ctrl+N new, Ctrl+O open, Ctrl+S save, F5 quick save, F9 quick load, Ctrl+Q quit":
        "Ctrl+N nueva, Ctrl+O abrir, Ctrl+S guardar, F5 guardado rapido, F9 carga rapida, Ctrl+Q salir",
})


ES["Trail duration (s)"] = "Duración del rastro (s)"

def load_prefs():
    global LANG
    try:
        data = json.loads((DATA_DIR / "prefs.json").read_text())
        if data.get("lang") in ("es", "en"):
            LANG = data["lang"]
    except (OSError, ValueError):
        pass


def save_prefs():
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        (DATA_DIR / "prefs.json").write_text(json.dumps({"lang": LANG}))
    except OSError:
        pass


def main(argv=None):
    global LANG
    args = list(sys.argv[1:] if argv is None else argv)
    load_prefs()
    for i, a in enumerate(args):
        if a.startswith("--lang="):
            LANG = a.split("=", 1)[1]
        elif a in ("--lang", "-l") and i + 1 < len(args):
            LANG = args[i + 1]
    if LANG not in ("es", "en"):
        LANG = "es"
    Mecaniq().run()


if __name__ == "__main__":
    main()
