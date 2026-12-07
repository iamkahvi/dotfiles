#!/usr/bin/env python3
"""Build and verify a complete plywood project bundle from a JSON spec.

Outputs in --out-dir:
  1. <slug>-cuts.svg     Full-scale CNC closed profiles (96 SVG units per inch)
  2. <slug>-preview.svg  Labeled sheet nest, orthographic views, and assembly steps
  3. <slug>.html         Cut plan webpage with bird's-eye strip map and step diagrams
  4. <slug>-3d.html      Interactive 3D WebGL model with labels, explode, and build order
"""

from __future__ import annotations

import argparse
import html
import json
import math
import re
from itertools import combinations
from pathlib import Path

# Shared studio palette
C_BG = "#fffdf9"
C_WOOD = "#e9cfa5"
C_WOOD_STROKE = "#785939"
C_WOOD_PALE = "#f3e6cf"
C_WOOD_PALE_STROKE = "#a99272"
C_SCRAP = "#e7e1d7"
C_SCRAP_STROKE = "#aba295"
C_CAVITY = "#a98057"
C_TABLE = "#ded9cf"
C_TABLE_STROKE = "#8d867c"
C_SLOT = "#c7c1b6"
C_FENCE = "#3c3832"
C_SLED = "#f1e8d9"
C_SLED_FENCE = "#786248"
C_STOP = "#275b84"
C_BLADE = "#b3261e"
C_INK = "#232018"
C_MUTED = "#595246"


def check_ste100(text: str, max_words: int | None = None, context: str = "") -> None:
    assert "!" not in text, f"Exclamation mark in {context}: {text}"
    assert not re.search(r"\b\w+n't\b|\b\w+'re\b|\b\w+'ve\b|\b\w+'ll\b|\bit's\b", text, re.I), (
        f"Contraction in {context}: {text}"
    )
    ing = re.findall(r"\b[a-zA-Z]+ing\b", text)
    assert not ing, f"-ing word(s) {ing} in {context}: {text}"
    if max_words is not None:
        for sent in [s.strip() for s in text.split(".") if s.strip()]:
            words = sent.split()
            assert len(words) <= max_words, (
                f"Sentence exceeds {max_words} words ({len(words)}) in {context}: {sent}"
            )


def fmt_in(val: float) -> str:
    fracs = {0.25: "¼", 0.5: "½", 0.75: "¾", 0.125: "⅛", 0.375: "⅜", 0.625: "⅝", 0.875: "⅞"}
    whole = int(math.floor(val + 1e-9))
    rem = round(val - whole, 4)
    if rem == 0:
        return str(whole)
    if rem in fracs:
        return f"{whole}{fracs[rem]}" if whole else fracs[rem]
    return f"{val:g}"


def shelf_pack_cnc(parts: list[dict], sheet_w: float, sheet_l: float, margin: float, gap: float) -> list[tuple[dict, float, float, float, float]]:
    """Return [(part, x_in, y_in, w_in, h_in), ...] using explicit cnc_xy when given, else shelf pack."""
    if all("cnc_xy" in p for p in parts):
        placed = [(p, float(p["cnc_xy"][0]), float(p["cnc_xy"][1]), float(p["cut_w"]), float(p["cut_h"])) for p in parts]
    else:
        # Sort tallest first for clean shelf packing
        ordered = sorted(parts, key=lambda p: (-float(p["cut_h"]), -float(p["cut_w"])))
        placed = []
        cx, cy, row_h = margin, margin, 0.0
        for p in ordered:
            w, h = float(p["cut_w"]), float(p["cut_h"])
            if cx + w > sheet_w - margin + 1e-6:
                cx = margin
                cy += row_h + gap
                row_h = 0.0
            placed.append((p, cx, cy, w, h))
            cx += w + gap
            row_h = max(row_h, h)

    # Verify bounds and minimum bit clearance
    for p, x, y, w, h in placed:
        assert x >= margin - 1e-6 and y >= margin - 1e-6, f"CNC margin violated by {p['id']}"
        assert x + w <= sheet_w - margin + 1e-6, f"CNC width exceeded by {p['id']}"
        assert y + h <= sheet_l - margin + 1e-6, f"CNC length exceeded by {p['id']}"
    for (p1, x1, y1, w1, h1), (p2, x2, y2, w2, h2) in combinations(placed, 2):
        sep = max(x2 - (x1 + w1), x1 - (x2 + w2), y2 - (y1 + h1), y1 - (y2 + h2))
        assert sep >= gap - 1e-6, f"CNC gap too small ({sep:.3f} in) between {p1['id']} and {p2['id']}"
    return placed


def verify_spec(spec: dict) -> list[tuple[dict, float, float, float, float]]:
    stock = spec["stock"]
    overall = spec["overall"]
    t = float(stock["thickness"])
    kerf = float(stock["kerf"])
    sheet_w = float(stock["sheet_width"])
    sheet_l = float(stock["sheet_length"])
    parts = spec["parts"]
    assert parts, "Spec must contain at least one part"

    # 1. Verify 3D box dimensions, bounding box, and zero overlap
    dims_3d = []
    for p in parts:
        x0, x1, y0, y1, z0, z1 = map(float, p["box"])
        dx, dy, dz = x1 - x0, y1 - y0, z1 - z0
        axis_map = {"x": dx, "y": dy, "z": dz}
        assert abs(axis_map[p["thick_axis"]] - t) < 1e-6, f"{p['id']} thick_axis does not match thickness {t}"
        other = sorted(v for k, v in axis_map.items() if k != p["thick_axis"])
        cut_pair = sorted((float(p["cut_w"]), float(p["cut_h"])))
        assert abs(other[0] - cut_pair[0]) < 1e-6 and abs(other[1] - cut_pair[1]) < 1e-6, (
            f"{p['id']} 3D dims {other} != cut dims {cut_pair}"
        )
        assert -1e-6 <= x0 < x1 <= float(overall["width"]) + 1e-6, f"{p['id']} outside width"
        assert -1e-6 <= y0 < y1 <= float(overall["height"]) + 1e-6, f"{p['id']} outside height"
        assert -1e-6 <= z0 < z1 <= float(overall["depth"]) + 1e-6, f"{p['id']} outside depth"
        dims_3d.append((round(cut_pair[0], 4), round(cut_pair[1], 4)))
        check_ste100(p["fit"], max_words=25, context=f"part {p['id']} fit")

    eps = 1e-6
    for i in range(len(parts)):
        for j in range(i + 1, len(parts)):
            a, b = parts[i]["box"], parts[j]["box"]
            ox = min(a[1], b[1]) - max(a[0], b[0])
            oy = min(a[3], b[3]) - max(a[2], b[2])
            oz = min(a[5], b[5]) - max(a[4], b[4])
            assert not (ox > eps and oy > eps and oz > eps), (
                f"3D overlap between {parts[i]['id']} and {parts[j]['id']}"
            )

    # 2. Verify table saw strips & kerf fit
    ts = spec["table_saw"]
    active_len = float(ts["active_length"])
    assert active_len <= sheet_l + 1e-6
    strip_w_sum = 0.0
    dims_saw = []
    for st in ts["strips"]:
        sw = float(st["width"])
        strip_w_sum += sw + kerf
        used_l = 0.0
        for cut in st["cuts"]:
            cl = float(cut["length"])
            used_l += cl + kerf
            pair = sorted((sw, cl))
            dims_saw.append((round(pair[0], 4), round(pair[1], 4)))
        assert used_l <= active_len + 1e-6, f"Strip {st['id']} length {used_l:.3f} > {active_len}"
    assert strip_w_sum - kerf <= sheet_w + 1e-6, f"Total strip width {strip_w_sum:.3f} > {sheet_w}"
    assert sorted(dims_saw) == sorted(dims_3d), "Table saw strips do not match 3D/CNC part list 1-to-1"

    # 3. Verify ASD-STE100 copy across intro, safety, assembly steps, and table saw steps
    check_ste100(ts["intro"], max_words=25, context="table_saw.intro")
    check_ste100(ts["safety"], max_words=25, context="table_saw.safety")
    for line in spec.get("assembly_steps", []):
        check_ste100(line, max_words=20, context="assembly_steps")
    for fm in spec.get("face_markers", []):
        check_ste100(fm["text"], max_words=10, context="face_markers")
    for el in spec.get("elevations", []):
        check_ste100(el["title"], max_words=10, context="elevations")
    for step in ts["steps"]:
        check_ste100(step["title"], max_words=12, context=f"step {step['num']} title")
        check_ste100(step["yield"], max_words=25, context=f"step {step['num']} yield")
        for b in step["bullets"]:
            check_ste100(b, max_words=20, context=f"step {step['num']} bullet")

    # 4. Pack & verify CNC nest
    return shelf_pack_cnc(parts, sheet_w, sheet_l, float(stock["cnc_margin"]), float(stock["cnc_gap"]))


def dim_h(x1: float, x2: float, y: float, label: str, color: str = C_INK, above: bool = True) -> str:
    mid = (x1 + x2) / 2
    ty = y - 6 if above else y + 14
    return (
        f'<g stroke="{color}" stroke-width="1.2" fill="none">'
        f'<line x1="{x1:.1f}" y1="{y-4:.1f}" x2="{x1:.1f}" y2="{y+4:.1f}"/>'
        f'<line x1="{x2:.1f}" y1="{y-4:.1f}" x2="{x2:.1f}" y2="{y+4:.1f}"/>'
        f'<line x1="{x1:.1f}" y1="{y:.1f}" x2="{x2:.1f}" y2="{y:.1f}"/>'
        f'</g>'
        f'<text x="{mid:.1f}" y="{ty:.1f}" fill="{color}" font-size="11.5" font-weight="700" text-anchor="middle">{html.escape(label)}</text>'
    )


def arrow_up(x: float, y_bottom: float, y_top: float, color: str = C_INK) -> str:
    return (
        f'<g stroke="{color}" stroke-width="2" fill="none" stroke-linecap="round" stroke-linejoin="round">'
        f'<line x1="{x:.1f}" y1="{y_bottom:.1f}" x2="{x:.1f}" y2="{y_top+3:.1f}"/>'
        f'<path d="M {x-5:.1f} {y_top+8:.1f} L {x:.1f} {y_top:.1f} L {x+5:.1f} {y_top+8:.1f}"/>'
        f'</g>'
    )


def build_cuts_svg(spec: dict, placed: list[tuple[dict, float, float, float, float]]) -> str:
    sw = float(spec["stock"]["sheet_width"])
    sl = float(spec["stock"]["sheet_length"])
    vb_w, vb_h = int(round(sw * 96)), int(round(sl * 96))
    t = float(spec["stock"]["thickness"])
    ov = spec["overall"]
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{sw:g}in" height="{sl:g}in" viewBox="0 0 {vb_w} {vb_h}">',
        f'  <title>{html.escape(spec["title"])} — cut profiles</title>',
        (
            f'  <desc>{len(placed)} closed outside profiles for a '
            f'{fmt_in(ov["width"])} × {fmt_in(ov["depth"])} × {fmt_in(ov["height"])} in plywood build. '
            f'Stock: {sw:g} × {sl:g} × {t:.3f} in. One inch equals 96 SVG units. '
            f'Use outside tool compensation. There is no sheet outline.</desc>'
        ),
    ]
    for p, x, y, w, h in placed:
        x1, y1 = int(round(x * 96)), int(round(y * 96))
        x2, y2 = int(round((x + w) * 96)), int(round((y + h) * 96))
        lines.append(
            f'  <path id="{html.escape(p["id"])}" fill="none" stroke="#000" '
            f'd="M {x1} {y1} L {x2} {y1} L {x2} {y2} L {x1} {y2} Z"/>'
        )
    lines.append("</svg>\n")
    return "\n".join(lines)


def build_preview_svg(spec: dict, placed: list[tuple[dict, float, float, float, float]]) -> str:
    sw = float(spec["stock"]["sheet_width"])
    sl = float(spec["stock"]["sheet_length"])
    max_y_in = max(y + h for _, _, y, _, h in placed) + float(spec["stock"]["cnc_margin"])
    sheet_show_h = 48.0 if max_y_in <= 48.0 else sl

    # Left sheet panel: 576 px wide (12 px/in for 48 in sheet)
    sc = 576.0 / sw
    sheet_px_h = min(576.0, sheet_show_h * sc)
    if sheet_show_h * sc > 576.0:
        sc = 576.0 / sheet_show_h
    sheet_px_w = sw * sc
    sheet_px_h = sheet_show_h * sc
    ox, oy = 36.0, 84.0

    rects = []
    labels = []
    for p, x, y, w, h in placed:
        rx, ry, rw, rh = ox + x * sc, oy + y * sc, w * sc, h * sc
        rects.append(f'    <rect x="{rx:.1f}" y="{ry:.1f}" width="{rw:.1f}" height="{rh:.1f}"/>')
        cx, cy = rx + rw / 2, ry + rh / 2
        dim_short = f"{fmt_in(w)} × {fmt_in(h)}"
        if rh < 24:
            labels.append(f'    <text x="{cx:.1f}" y="{cy+4:.1f}" font-size="11">{html.escape(p["short"])} · {dim_short}</text>')
        elif rh < 44:
            labels.append(f'    <text x="{cx:.1f}" y="{cy+4:.1f}" font-size="12.5">{html.escape(p["short"])} · {dim_short}</text>')
        else:
            labels.append(f'    <text x="{cx:.1f}" y="{cy-5:.1f}" font-size="13.5">{html.escape(p["name"])}</text>')
            labels.append(f'    <text x="{cx:.1f}" y="{cy+15:.1f}" font-size="13">{dim_short}</text>')

    # Auto-projected orthographic elevations on right side
    ov = spec["overall"]
    el_svg = []
    elevs = spec.get("elevations", [])[:2]
    if elevs:
        max_h_px = 250.0
        max_w_px = 148.0
        for idx, ev in enumerate(elevs):
            axis = ev["axis"]  # "z" -> looking at +Z (X horizontal), "x" -> looking at +X (Z horizontal)
            span_u = float(ov["width"] if axis == "z" else ov["depth"])
            span_v = float(ov["height"])
            esc = min(max_w_px / span_u, max_h_px / span_v)
            ew, eh = span_u * esc, span_v * esc
            ex = 650.0 + idx * 196.0 + (max_w_px - ew) / 2
            ey = 107.0 + (max_h_px - eh) / 2
            el_svg.append(
                f'  <text x="{ex+ew/2:.1f}" y="91" fill="{C_INK}" font-size="13.5" font-weight="bold" text-anchor="middle">{html.escape(ev["title"])}</text>'
            )
            # Cavity background fill
            el_svg.append(
                f'  <rect x="{ex:.1f}" y="{ey:.1f}" width="{ew:.1f}" height="{eh:.1f}" fill="{C_CAVITY}" stroke="{C_WOOD_STROKE}" stroke-width="1.2"/>'
            )
            # Draw parts sorted back-to-front along view axis
            def depth_key(part: dict) -> float:
                b = part["box"]
                return (b[4] + b[5]) / 2 if axis == "z" else (b[0] + b[1]) / 2

            for part in sorted(spec["parts"], key=depth_key):
                x0, x1, y0, y1, z0, z1 = map(float, part["box"])
                # Skip deep interior backs when they would hide the cavity shade
                front_dist = (float(ov["depth"]) - z1) if axis == "z" else (float(ov["width"]) - x1)
                if front_dist > 1.0:
                    continue
                u0, u1 = (x0, x1) if axis == "z" else (float(ov["depth"]) - z1, float(ov["depth"]) - z0)
                px = ex + u0 * esc
                py = ey + (span_v - y1) * esc
                pw = (u1 - u0) * esc
                ph = (y1 - y0) * esc
                el_svg.append(
                    f'  <rect x="{px:.1f}" y="{py:.1f}" width="{pw:.1f}" height="{ph:.1f}" fill="{C_WOOD}" stroke="{C_WOOD_STROKE}" stroke-width="1.1"/>'
                )
            if ev.get("clear_label") and ev.get("clear_y"):
                cy0, cy1 = map(float, ev["clear_y"])
                ly = ey + (span_v - (cy0 + cy1) / 2) * esc + 5
                el_svg.append(
                    f'  <text x="{ex+ew/2:.1f}" y="{ly:.1f}" fill="{C_BG}" font-size="14" font-weight="bold" text-anchor="middle">{html.escape(ev["clear_label"])}</text>'
                )

    asm_lines = []
    for i, step_line in enumerate(spec.get("assembly_steps", [])):
        asm_lines.append(f'    <text x="646" y="{429 + i * 24}">{html.escape(step_line)}</text>')

    svg_h = max(716, 440 + len(asm_lines) * 24 + 28)
    footer_note = f"{fmt_in(sw)} × {fmt_in(sheet_show_h)} in of a {fmt_in(sw)} × {fmt_in(sl)} in plywood sheet. All dimensions are in inches."

    return f"""<?xml version="1.0" encoding="UTF-8"?>
<svg xmlns="http://www.w3.org/2000/svg" width="1060" height="{svg_h}" viewBox="0 0 1060 {svg_h}" role="img" aria-labelledby="title description" font-family="Arial, Helvetica, sans-serif">
  <title id="title">{html.escape(spec["title"])} — layout and assembly</title>
  <desc id="description">A labeled plywood cut layout and two elevations. This file is for reference, not for CAM.</desc>
  <rect width="1060" height="{svg_h}" fill="{C_BG}"/>
  <g fill="{C_INK}">
    <text x="36" y="38" font-size="26" font-weight="bold">{html.escape(spec["title"])}</text>
    <text x="36" y="63" font-size="15">{html.escape(spec["subtitle"])} · Reference only</text>
  </g>
  <rect x="{ox:.1f}" y="{oy:.1f}" width="{sheet_px_w:.1f}" height="{sheet_px_h:.1f}" fill="#f4efe6" stroke="#867866"/>
  <g fill="{C_WOOD}" stroke="{C_WOOD_STROKE}" stroke-width="1.2">
{chr(10).join(rects)}
  </g>
  <g fill="{C_INK}" text-anchor="middle">
{chr(10).join(labels)}
  </g>
  <text x="36" y="{oy + sheet_px_h + 26:.1f}" fill="#494238" font-size="14">{html.escape(footer_note)}</text>
{chr(10).join(el_svg)}
  <g fill="{C_INK}" font-size="14.5">
    <text x="646" y="400" font-size="18" font-weight="bold">Assembly</text>
{chr(10).join(asm_lines)}
  </g>
</svg>
"""


def build_strip_map_svg(spec: dict) -> str:
    stock = spec["stock"]
    ts = spec["table_saw"]
    sw = float(stock["sheet_width"])
    sl = float(stock["sheet_length"])
    kerf = float(stock["kerf"])
    active_len = float(ts["active_length"])
    has_spare = active_len < sl - 1.0

    # Uniform scale fitting 864 px max width and 432 px max height
    sc = min(864.0 / sl, 432.0 / sw)
    ox, oy = 70.0, 58.0
    sheet_px_w = sl * sc
    sheet_px_h = sw * sc
    act_px_w = active_len * sc

    out = [
        f'<rect x="{ox}" y="{oy}" width="{sheet_px_w:.1f}" height="{sheet_px_h:.1f}" fill="#f6f1e8" stroke="{C_WOOD_STROKE}" stroke-width="1.4"/>'
    ]
    if has_spare:
        out.append(
            f'<rect x="{ox+act_px_w:.1f}" y="{oy}" width="{sheet_px_w-act_px_w:.1f}" height="{sheet_px_h:.1f}" fill="#efe9de" stroke="{C_WOOD_PALE_STROKE}" stroke-width="1"/>'
        )

    y_in = 0.0
    narrow_callouts = []
    for st in ts["strips"]:
        w_in = float(st["width"])
        sy = oy + y_in * sc
        sh_px = w_in * sc
        w_lbl = st.get("width_label", f"{fmt_in(w_in)} in")
        if sh_px >= 34:
            out.append(f'<text x="{ox-10}" y="{sy+sh_px/2-2:.1f}" fill="{C_INK}" font-size="12" font-weight="700" text-anchor="end">Strip {html.escape(st["id"])}</text>')
            out.append(f'<text x="{ox-10}" y="{sy+sh_px/2+13:.1f}" fill="{C_MUTED}" font-size="11" text-anchor="end">{html.escape(w_lbl)}</text>')
        else:
            out.append(f'<text x="{ox-10}" y="{sy+sh_px/2+4:.1f}" fill="{C_INK}" font-size="11" font-weight="700" text-anchor="end">{html.escape(st["id"])} · {html.escape(w_lbl)}</text>')

        x_in = 0.0
        for cut in st["cuts"]:
            l_in = float(cut["length"])
            px = ox + x_in * sc
            pw = l_in * sc
            out.append(f'<rect x="{px:.1f}" y="{sy:.1f}" width="{pw:.1f}" height="{sh_px:.1f}" fill="{C_WOOD}" stroke="{C_WOOD_STROKE}" stroke-width="1"/>')
            cx, cy = px + pw / 2, sy + sh_px / 2
            if sh_px < 24:
                pass
            elif pw < 34:
                out.append(
                    f'<text x="{cx:.1f}" y="{cy:.1f}" fill="{C_INK}" font-size="10.5" font-weight="600" text-anchor="middle" dominant-baseline="middle" transform="rotate(-90 {cx:.1f} {cy:.1f})">{html.escape(cut["label"])} · {html.escape(cut["dim"])}</text>'
                )
            elif pw < 78:
                out.append(f'<text x="{cx:.1f}" y="{cy-6:.1f}" fill="{C_INK}" font-size="10.5" font-weight="600" text-anchor="middle">{html.escape(cut["label"])}</text>')
                out.append(f'<text x="{cx:.1f}" y="{cy+9:.1f}" fill="{C_MUTED}" font-size="10.5" text-anchor="middle">{html.escape(cut["dim"])}</text>')
            else:
                out.append(f'<text x="{cx:.1f}" y="{cy-5:.1f}" fill="{C_INK}" font-size="12" font-weight="600" text-anchor="middle">{html.escape(cut["label"])}</text>')
                out.append(f'<text x="{cx:.1f}" y="{cy+12:.1f}" fill="{C_MUTED}" font-size="11.5" text-anchor="middle">{html.escape(cut["dim"])}</text>')
            x_in += l_in + kerf

        if sh_px < 24:
            names = ", ".join(c["label"] for c in st["cuts"])
            narrow_callouts.append((sy + sh_px / 2, f"Strip {st['id']}: {names} ({st['cuts'][0]['dim']} in)"))

        if active_len - x_in > 0.25:
            tx = ox + x_in * sc
            tw = (active_len - x_in) * sc
            out.append(f'<rect x="{tx:.1f}" y="{sy:.1f}" width="{tw:.1f}" height="{sh_px:.1f}" fill="{C_SCRAP}" stroke="{C_SCRAP_STROKE}" stroke-width="0.9"/>')
            if sh_px >= 34 and tw >= 36:
                out.append(f'<text x="{tx+tw/2:.1f}" y="{sy+sh_px/2+4:.1f}" fill="{C_MUTED}" font-size="10" text-anchor="middle">Scrap</text>')

        cut_y = oy + (y_in + w_in + kerf / 2) * sc
        if cut_y < oy + sheet_px_h - 1:
            out.append(f'<line x1="{ox}" y1="{cut_y:.1f}" x2="{ox+act_px_w:.1f}" y2="{cut_y:.1f}" stroke="{C_BLADE}" stroke-width="1.3" stroke-dasharray="5 3"/>')
        y_in += w_in + kerf

    # Leftover width scrap strip
    rem_w = sw - y_in
    if rem_w > 0.25:
        gy = oy + y_in * sc
        gh = rem_w * sc
        out.append(f'<rect x="{ox}" y="{gy:.1f}" width="{act_px_w:.1f}" height="{gh:.1f}" fill="{C_SCRAP}" stroke="{C_SCRAP_STROKE}" stroke-width="0.9"/>')
        if gh >= 16:
            out.append(f'<text x="{ox+act_px_w/2:.1f}" y="{gy+gh/2+4:.1f}" fill="{C_MUTED}" font-size="10.5" text-anchor="middle">Scrap · {fmt_in(rem_w)} × {fmt_in(active_len)} in (save for glue blocks)</text>')
            out.append(f'<text x="{ox-10}" y="{gy+gh/2+4:.1f}" fill="{C_MUTED}" font-size="10.5" text-anchor="end">{fmt_in(rem_w)} in</text>')

    if has_spare:
        for mid_y, lbl in narrow_callouts:
            out.append(f'<line x1="{ox+act_px_w-2:.1f}" y1="{mid_y:.1f}" x2="{ox+act_px_w+24:.1f}" y2="{mid_y:.1f}" stroke="{C_INK}" stroke-width="1.2"/>')
            out.append(f'<text x="{ox+act_px_w+30:.1f}" y="{mid_y+4:.1f}" fill="{C_INK}" font-size="11.5" font-weight="600">{html.escape(lbl)}</text>')

        out.append(f'<line x1="{ox+act_px_w:.1f}" y1="{oy-14}" x2="{ox+act_px_w:.1f}" y2="{oy+sheet_px_h+10:.1f}" stroke="{C_BLADE}" stroke-width="2" stroke-dasharray="6 4"/>')
        out.append(f'<text x="{ox+act_px_w:.1f}" y="{oy-20}" fill="{C_BLADE}" font-size="11.5" font-weight="700" text-anchor="middle">{html.escape(ts.get("breakdown_label", f"Step 1 cut · {fmt_in(active_len)} in"))}</text>')
        out.append(dim_h(ox, ox + act_px_w, oy - 36, f"Active half · {fmt_in(active_len)} in", C_INK, True))
        out.append(dim_h(ox + act_px_w, ox + sheet_px_w, oy - 36, f"Spare · {fmt_in(sl - active_len)} in", C_MUTED, True))

        sx_c = ox + act_px_w + (sheet_px_w - act_px_w) / 2
        out.append(f'<text x="{sx_c:.1f}" y="{oy+124}" fill="{C_INK}" font-size="18" font-weight="700" text-anchor="middle">Spare plywood</text>')
        out.append(f'<text x="{sx_c:.1f}" y="{oy+148}" fill="{C_MUTED}" font-size="13" text-anchor="middle">{fmt_in(sw)} × {fmt_in(sl - active_len)} in left uncut</text>')
        out.append(f'<g stroke="{C_WOOD_STROKE}" stroke-width="1.6" fill="none"><line x1="{sx_c-70:.1f}" y1="{oy+188}" x2="{sx_c+70:.1f}" y2="{oy+188}"/><path d="M {sx_c+62:.1f} {oy+183} L {sx_c+70:.1f} {oy+188} L {sx_c+62:.1f} {oy+193}"/></g>')
        out.append(f'<text x="{sx_c:.1f}" y="{oy+209}" fill="{C_WOOD_STROKE}" font-size="12" font-weight="600" text-anchor="middle">Face grain direction ({fmt_in(sl)} in length)</text>')

        lx, ly = ox + act_px_w + 36, oy + 244
        if sheet_px_w - act_px_w >= 380:
            out.append(f'<rect x="{lx:.1f}" y="{ly:.1f}" width="356" height="114" rx="6" fill="{C_BG}" stroke="#cbc2b3" stroke-width="1"/>')
            out.append(f'<rect x="{lx+16:.1f}" y="{ly+16:.1f}" width="18" height="12" fill="{C_WOOD}" stroke="{C_WOOD_STROKE}"/>')
            out.append(f'<text x="{lx+44:.1f}" y="{ly+26:.1f}" fill="{C_INK}" font-size="12">Kept part ({len(spec["parts"])} total, {html.escape(stock["thickness_label"])} plywood)</text>')
            out.append(f'<rect x="{lx+16:.1f}" y="{ly+40:.1f}" width="18" height="12" fill="{C_SCRAP}" stroke="{C_SCRAP_STROKE}"/>')
            out.append(f'<text x="{lx+44:.1f}" y="{ly+50:.1f}" fill="{C_INK}" font-size="12">Scrap tail (holds the rough Step 1 cut edge)</text>')
            out.append(f'<line x1="{lx+16:.1f}" y1="{ly+70:.1f}" x2="{lx+34:.1f}" y2="{ly+70:.1f}" stroke="{C_BLADE}" stroke-width="1.8" stroke-dasharray="5 3"/>')
            out.append(f'<text x="{lx+44:.1f}" y="{ly+74:.1f}" fill="{C_INK}" font-size="12">Table saw kerf ({fmt_in(kerf)} in blade allowance)</text>')
            out.append(f'<text x="{lx+16:.1f}" y="{ly+98:.1f}" fill="{C_MUTED}" font-size="11.5">Left edge = factory short edge. Top edge = factory long edge.</text>')
    else:
        out.append(dim_h(ox, ox + sheet_px_w, oy - 36, f"Full sheet · {fmt_in(sl)} in (face grain →)", C_INK, True))

    out.append(f'<text x="{ox}" y="{oy+sheet_px_h+26:.1f}" fill="{C_MUTED}" font-size="12">Full plywood sheet: {fmt_in(sw)} × {fmt_in(sl)} in · Table saw strip map (differs from the CNC nest above).</text>')
    total_h = int(round(oy + sheet_px_h + 44))
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 960 {total_h}" width="960" height="{total_h}" role="img" aria-label="Bird\'s-eye strip map of the plywood sheet">{"".join(out)}</svg>'


def table_saw_base(blade_x: float = 240.0, show_rip_fence: bool = False, fence_x: float = 290.0, zoomed: bool = False, fence_label_y: float = 132.0) -> list[str]:
    el = [f'<rect width="460" height="280" fill="{C_BG}"/>']
    el.append(f'<text x="16" y="18" fill="{C_MUTED}" font-size="10.5" font-weight="600">Outfeed ↑</text>')
    el.append(f'<text x="444" y="18" fill="{C_MUTED}" font-size="10.5" text-anchor="end">{"Zoomed bird\'s-eye view" if zoomed else "Bird\'s-eye view"}</text>')
    el.append(f'<text x="16" y="268" fill="{C_MUTED}" font-size="10.5" font-weight="600">Operator</text>')
    tx, ty, tw, th = 48, 42, 364, 192
    el.append(f'<rect x="{tx}" y="{ty}" width="{tw}" height="{th}" rx="3" fill="{C_TABLE}" stroke="{C_TABLE_STROKE}" stroke-width="1.3"/>')
    for mx in (blade_x - 42, blade_x + 42):
        if tx + 10 < mx < tx + tw - 10:
            el.append(f'<rect x="{mx-3:.1f}" y="{ty+1}" width="6" height="{th-2}" fill="{C_SLOT}"/>')
    el.append(f'<rect x="{tx-8}" y="{ty-6}" width="{tw+16}" height="6" rx="1.5" fill="#635d54"/>')
    el.append(f'<rect x="{tx-8}" y="{ty+th}" width="{tw+16}" height="8" rx="1.5" fill="#4f4a43"/>')
    el.append(f'<rect x="{blade_x-11:.1f}" y="98" width="22" height="76" rx="10" fill="#c9c2b6" stroke="#8d867c" stroke-width="0.9"/>')
    el.append(f'<line x1="{blade_x:.1f}" y1="108" x2="{blade_x:.1f}" y2="164" stroke="{C_BLADE}" stroke-width="3.2" stroke-linecap="round"/>')
    if show_rip_fence:
        el.append(f'<rect x="{fence_x:.1f}" y="{ty-8}" width="14" height="{th+18}" rx="2" fill="{C_FENCE}"/>')
        el.append(f'<line x1="{fence_x+1:.1f}" y1="{ty-6}" x2="{fence_x+1:.1f}" y2="{ty+th+8}" stroke="#756e64" stroke-width="1.2"/>')
        el.append(f'<text x="{fence_x+21:.1f}" y="{fence_label_y:.1f}" fill="{C_FENCE}" font-size="11" font-weight="700">Rip</text>')
        el.append(f'<text x="{fence_x+21:.1f}" y="{fence_label_y+13:.1f}" fill="{C_FENCE}" font-size="11" font-weight="700">fence</text>')
    return el


def render_step_svg(step: dict, spec: dict) -> str:
    stype = step["type"]
    sw = float(spec["stock"]["sheet_width"])
    sl = float(spec["stock"]["sheet_length"])

    if stype == "breakdown":
        cut_at = float(step["cut_at"])
        el = [f'<rect width="460" height="280" fill="{C_BG}"/>']
        for sy in (84, 198):
            el.append(f'<rect x="24" y="{sy}" width="412" height="10" rx="2" fill="#d9d3c8" stroke="#b5ada0" stroke-width="0.8"/>')
        sc = min(360.0 / sl, 180.0 / sw)
        w_px, h_px = sl * sc, sw * sc
        sx = (460.0 - w_px) / 2
        sy = 56.0 + (180.0 - h_px) / 2
        cut_x = sx + cut_at * sc
        el.append(f'<rect x="{sx:.1f}" y="{sy:.1f}" width="{cut_x-sx:.1f}" height="{h_px:.1f}" fill="{C_WOOD}" stroke="{C_WOOD_STROKE}" stroke-width="1.3"/>')
        el.append(f'<rect x="{cut_x:.1f}" y="{sy:.1f}" width="{sx+w_px-cut_x:.1f}" height="{h_px:.1f}" fill="{C_WOOD_PALE}" stroke="{C_WOOD_PALE_STROKE}" stroke-width="1.1"/>')
        el.append(f'<text x="{(sx+cut_x)/2:.1f}" y="{sy+h_px/2-6:.1f}" fill="{C_INK}" font-size="13" font-weight="700" text-anchor="middle">Active sheet</text>')
        el.append(f'<text x="{(sx+cut_x)/2:.1f}" y="{sy+h_px/2+12:.1f}" fill="{C_MUTED}" font-size="11.5" text-anchor="middle">{fmt_in(sw)} × {fmt_in(cut_at)} in</text>')
        el.append(f'<text x="{(cut_x+sx+w_px)/2:.1f}" y="{sy+h_px/2-6:.1f}" fill="{C_INK}" font-size="13" font-weight="700" text-anchor="middle">Spare sheet</text>')
        el.append(f'<text x="{(cut_x+sx+w_px)/2:.1f}" y="{sy+h_px/2+12:.1f}" fill="{C_MUTED}" font-size="11.5" text-anchor="middle">{fmt_in(sw)} × {fmt_in(sl-cut_at)} in</text>')
        el.append(f'<text x="{sx-10:.1f}" y="{sy+h_px/2:.1f}" fill="{C_MUTED}" font-size="10.5" text-anchor="middle" transform="rotate(-90 {sx-10:.1f} {sy+h_px/2:.1f})">Factory short edge</text>')
        el.append(f'<text x="{(sx+cut_x)/2:.1f}" y="{sy+h_px+18:.1f}" fill="{C_MUTED}" font-size="10.5" text-anchor="middle">Factory long edge</text>')
        el.append(f'<line x1="{cut_x:.1f}" y1="{sy-10:.1f}" x2="{cut_x:.1f}" y2="{sy+h_px+10:.1f}" stroke="{C_BLADE}" stroke-width="2.2" stroke-dasharray="6 4"/>')

        if step.get("tool_mode") == "circular":
            el.append(f'<rect x="{cut_x-20:.1f}" y="{sy-10:.1f}" width="10" height="{h_px+20:.1f}" rx="2" fill="{C_FENCE}"/>')
            el.append(f'<rect x="{cut_x-24:.1f}" y="{sy-6:.1f}" width="18" height="8" rx="2" fill="{C_STOP}"/>')
            el.append(f'<rect x="{cut_x-24:.1f}" y="{sy+h_px-2:.1f}" width="18" height="8" rx="2" fill="{C_STOP}"/>')
            el.append(f'<rect x="{cut_x-10:.1f}" y="{sy+h_px-62:.1f}" width="32" height="44" rx="3" fill="#6b7280" fill-opacity="0.88" stroke="{C_INK}" stroke-width="1.2"/>')
            el.append(f'<rect x="{cut_x+4:.1f}" y="{sy+h_px-52:.1f}" width="22" height="22" rx="3" fill="#374151" stroke="{C_INK}" stroke-width="1"/>')
            el.append(f'<line x1="{cut_x:.1f}" y1="{sy+h_px-58:.1f}" x2="{cut_x:.1f}" y2="{sy+h_px-22:.1f}" stroke="{C_BLADE}" stroke-width="2.5"/>')
            el.append(f'<text x="{cut_x+32:.1f}" y="{sy+h_px-36:.1f}" fill="{C_INK}" font-size="10.5" font-weight="700">Circular saw</text>')
            el.append(arrow_up(cut_x + 12, sy + h_px - 72, sy + h_px - 116, C_INK))
            el.append(f'<text x="{cut_x+22:.1f}" y="{sy+h_px+24:.1f}" fill="{C_FENCE}" font-size="10.5" font-weight="600">Clamped straightedge</text>')
        else:
            note = step.get("note", "Rough cut · lands in scrap tails")
            el.append(f'<rect x="190" y="250" width="224" height="20" rx="4" fill="#fbf3ef" stroke="#e4c5be" stroke-width="0.9"/>')
            el.append(f'<text x="302" y="264" fill="{C_BLADE}" font-size="10.5" font-weight="600" text-anchor="middle">{html.escape(note)}</text>')

        el.append(dim_h(sx, cut_x, sy - 20, f"{fmt_in(cut_at)} in", C_INK, True))
        el.append(f'<text x="444" y="18" fill="{C_MUTED}" font-size="10.5" text-anchor="end">Bird\'s-eye view</text>')
        return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 460 280" width="460" height="280" role="img" aria-label="Bird\'s-eye view of sheet breakdown cut">{"".join(el)}</svg>'

    if stype == "rip":
        pw_in = float(step["panel_width"])
        pl_in = float(step["panel_length"])
        rw_in = float(step["rip_width"])
        passes = int(step.get("passes", 1))
        narrow = bool(step.get("push_block", rw_in <= 2.25))
        if narrow:
            bx = 236.0
            w_strip = max(16.0, min(28.0, rw_in * 14.0))
            w_left = max(24.0, min(42.0, (pw_in - rw_in) * 12.0))
            fx = bx + w_strip
            el = table_saw_base(blade_x=bx, show_rip_fence=True, fence_x=fx, zoomed=True, fence_label_y=130)
            py, ph = 52.0, 174.0
            el.append(f'<rect x="{bx-w_left:.1f}" y="{py:.1f}" width="{w_left:.1f}" height="{ph:.1f}" fill="{C_SCRAP}" stroke="{C_SCRAP_STROKE}" stroke-width="1.1"/>')
            el.append(f'<rect x="{bx:.1f}" y="{py:.1f}" width="{w_strip:.1f}" height="{ph:.1f}" fill="{C_WOOD}" stroke="{C_WOOD_STROKE}" stroke-width="1.3"/>')
            el.append(f'<line x1="{bx}" y1="{py-4}" x2="{bx}" y2="{py+ph+4}" stroke="{C_BLADE}" stroke-width="1.8" stroke-dasharray="4 3"/>')
            el.append(f'<line x1="{bx}" y1="108" x2="{bx}" y2="164" stroke="{C_BLADE}" stroke-width="3.2" stroke-linecap="round"/>')
            el.append(f'<rect x="{bx+2}" y="176" width="24" height="40" rx="3" fill="{C_STOP}" fill-opacity="0.92" stroke="{C_INK}" stroke-width="1.1"/>')
            el.append(f'<rect x="{bx+10}" y="182" width="8" height="28" rx="2" fill="#e6eff7"/>')
            el.append(f'<line x1="{bx-w_left/2:.1f}" y1="130" x2="174" y2="130" stroke="{C_MUTED}" stroke-width="1.1"/>')
            el.append(f'<text x="168" y="127" fill="{C_INK}" font-size="11" font-weight="600" text-anchor="end">{html.escape(step.get("leftover_label", "Scrap"))}</text>')
            if step.get("leftover_sub"):
                el.append(f'<text x="168" y="141" fill="{C_MUTED}" font-size="10" text-anchor="end">{html.escape(step["leftover_sub"])}</text>')
            s_lbl = step["strip_labels"][0]
            el.append(f'<line x1="{bx+w_strip/2:.1f}" y1="78" x2="314" y2="78" stroke="{C_INK}" stroke-width="1.1"/>')
            el.append(f'<text x="320" y="75" fill="{C_INK}" font-size="11.5" font-weight="700">{html.escape(s_lbl)}</text>')
            el.append(f'<text x="320" y="89" fill="{C_MUTED}" font-size="10.5">{html.escape(step["rip_label"])} × {fmt_in(pl_in)} in</text>')
            el.append(f'<line x1="{bx+26}" y1="196" x2="314" y2="196" stroke="{C_STOP}" stroke-width="1.2"/>')
            el.append(f'<text x="320" y="193" fill="{C_STOP}" font-size="11" font-weight="700">Push block</text>')
            el.append(f'<text x="320" y="207" fill="{C_MUTED}" font-size="10">Keep fingers clear</text>')
            el.append(arrow_up(bx + w_strip / 2, 166, 128, C_INK))
            el.append(dim_h(bx, fx, 24, step["rip_label"], C_INK, True))
        else:
            sc = min(168.0 / max(pw_in, pl_in), 58.0 / rw_in)
            bx = 244.0
            w_strip = rw_in * sc
            fx = bx + w_strip
            el = table_saw_base(blade_x=bx, show_rip_fence=True, fence_x=fx)
            ph = min(172.0, pl_in * sc)
            py = 42.0 + (192.0 - ph) / 2
            pw_px = pw_in * sc
            left_x = fx - pw_px
            if passes >= 2:
                w_rem = pw_px - 2 * w_strip
                if w_rem > 4:
                    el.append(f'<rect x="{left_x:.1f}" y="{py:.1f}" width="{w_rem:.1f}" height="{ph:.1f}" fill="{C_WOOD_PALE}" stroke="{C_WOOD_PALE_STROKE}" stroke-width="1"/>')
                    el.append(f'<text x="{left_x+w_rem/2:.1f}" y="{py+ph/2-4:.1f}" fill="{C_MUTED}" font-size="10" text-anchor="middle">{html.escape(step.get("leftover_label", ""))}</text>')
                    if step.get("leftover_sub"):
                        el.append(f'<text x="{left_x+w_rem/2:.1f}" y="{py+ph/2+9:.1f}" fill="{C_MUTED}" font-size="9.5" text-anchor="middle">{html.escape(step["leftover_sub"])}</text>')
                el.append(f'<rect x="{bx-w_strip:.1f}" y="{py:.1f}" width="{w_strip:.1f}" height="{ph:.1f}" fill="#eed9b7" stroke="{C_WOOD_STROKE}" stroke-width="1" stroke-dasharray="4 2"/>')
                el.append(f'<text x="{bx-w_strip/2:.1f}" y="{py+ph/2-12:.1f}" fill="{C_INK}" font-size="11" font-weight="600" text-anchor="middle">{html.escape(step["strip_labels"][1])}</text>')
                el.append(f'<text x="{bx-w_strip/2:.1f}" y="{py+ph/2+3:.1f}" fill="{C_MUTED}" font-size="10" text-anchor="middle">Pass 2</text>')
            else:
                w_off = pw_px - w_strip
                if w_off > 2:
                    el.append(f'<rect x="{bx-w_off:.1f}" y="{py:.1f}" width="{w_off:.1f}" height="{ph:.1f}" fill="{C_WOOD_PALE}" stroke="{C_WOOD_PALE_STROKE}" stroke-width="1"/>')
                    el.append(f'<line x1="{bx-w_off/2:.1f}" y1="140" x2="180" y2="140" stroke="{C_MUTED}" stroke-width="1.1"/>')
                    el.append(f'<text x="174" y="137" fill="{C_INK}" font-size="11" font-weight="600" text-anchor="end">{html.escape(step.get("leftover_label", ""))}</text>')
                    if step.get("leftover_sub"):
                        el.append(f'<text x="174" y="151" fill="{C_MUTED}" font-size="10" text-anchor="end">{html.escape(step["leftover_sub"])}</text>')
            el.append(f'<rect x="{bx:.1f}" y="{py:.1f}" width="{w_strip:.1f}" height="{ph:.1f}" fill="{C_WOOD}" stroke="{C_WOOD_STROKE}" stroke-width="1.3"/>')
            el.append(f'<line x1="{bx}" y1="{py-6:.1f}" x2="{bx}" y2="{py+ph+6:.1f}" stroke="{C_BLADE}" stroke-width="1.8" stroke-dasharray="4 3"/>')
            el.append(f'<line x1="{bx}" y1="108" x2="{bx}" y2="164" stroke="{C_BLADE}" stroke-width="3.2" stroke-linecap="round"/>')
            el.append(f'<text x="{bx+w_strip/2:.1f}" y="{py+ph/2-12:.1f}" fill="{C_INK}" font-size="11.5" font-weight="700" text-anchor="middle">{html.escape(step["strip_labels"][0])}</text>')
            sub_lbl = "Pass 1" if passes >= 2 else f"{step['rip_label']} × {fmt_in(pl_in)} in"
            el.append(f'<text x="{bx+w_strip/2:.1f}" y="{py+ph/2+3:.1f}" fill="{C_MUTED}" font-size="10" text-anchor="middle">{html.escape(sub_lbl)}</text>')
            el.append(arrow_up(bx + w_strip / 2, py + ph - 12, py + ph - 48, C_INK))
            el.append(dim_h(bx, fx, 24, step["rip_label"], C_INK, True))
        if step.get("footer"):
            el.append(f'<text x="444" y="268" fill="{C_MUTED}" font-size="10.5" text-anchor="end">{html.escape(step["footer"])}</text>')
        return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 460 280" width="460" height="280" role="img" aria-label="Bird\'s-eye view of rip cut at {html.escape(step["rip_label"])}">{"".join(el)}</svg>'

    # Crosscut on sled with stop block
    cut_l = float(step["cut_length"])
    sw_in = float(step["strip_width"])
    rem_r = float(step["rem_right"])
    is_scrap = bool(step.get("is_final_scrap", False))

    bx = 240.0
    sl_x, sl_y, sl_w, sl_h = 74.0, 62.0, 314.0, 152.0
    fence_y = sl_y + sl_h - 18.0
    # Uniform scale fitting both cut_length (max 130 px left of blade) and strip_width (max 112 px height)
    sc = min(6.5, 128.0 / max(cut_l, 1.0), 110.0 / max(sw_in, 1.0))

    el = table_saw_base(blade_x=bx, show_rip_fence=False)
    el.append(f'<rect x="{sl_x}" y="{sl_y}" width="{sl_w}" height="{sl_h}" rx="3" fill="{C_SLED}" stroke="#8d7c66" stroke-width="1.2"/>')
    el.append(f'<rect x="{sl_x}" y="{sl_y}" width="{sl_w}" height="9" fill="#b7a489" stroke="#8d7c66" stroke-width="0.9"/>')
    el.append(f'<rect x="{sl_x}" y="{fence_y}" width="{sl_w}" height="18" fill="{C_SLED_FENCE}" stroke="#4f3f2c" stroke-width="1.1"/>')
    el.append(f'<text x="{sl_x+sl_w-8}" y="{fence_y+12.5}" fill="{C_BG}" font-size="10" font-weight="600" text-anchor="end">Sled fence</text>')
    el.append(f'<line x1="{bx}" y1="{sl_y}" x2="{bx}" y2="{sl_y+sl_h}" stroke="{C_BLADE}" stroke-width="1.5" stroke-dasharray="4 3"/>')
    el.append(f'<line x1="{bx}" y1="108" x2="{bx}" y2="162" stroke="{C_BLADE}" stroke-width="3.2" stroke-linecap="round"/>')

    kept_w = cut_l * sc
    strip_h = sw_in * sc
    py = fence_y - strip_h
    kept_x = bx - kept_w

    sb_w = 14.0
    sb_x = kept_x - sb_w
    el.append(f'<rect x="{sb_x:.1f}" y="{fence_y-16:.1f}" width="{sb_w}" height="34" rx="2" fill="{C_STOP}" stroke="{C_INK}" stroke-width="1"/>')
    el.append(f'<text x="{sb_x-5:.1f}" y="{fence_y-4:.1f}" fill="{C_STOP}" font-size="10.5" font-weight="700" text-anchor="end">Stop</text>')
    el.append(f'<rect x="{kept_x:.1f}" y="{py:.1f}" width="{kept_w:.1f}" height="{strip_h:.1f}" fill="{C_WOOD}" stroke="{C_WOOD_STROKE}" stroke-width="1.3"/>')

    max_r = 186.0
    actual_r = rem_r * sc
    draw_r = min(actual_r, max_r)
    r_fill = C_SCRAP if is_scrap else C_WOOD_PALE
    r_stroke = C_SCRAP_STROKE if is_scrap else C_WOOD_PALE_STROKE
    el.append(f'<rect x="{bx:.1f}" y="{py:.1f}" width="{draw_r:.1f}" height="{strip_h:.1f}" fill="{r_fill}" stroke="{r_stroke}" stroke-width="1.1"/>')
    if actual_r > max_r:
        rx = bx + draw_r
        el.append(f'<line x1="{rx:.1f}" y1="{py:.1f}" x2="{rx:.1f}" y2="{py+strip_h:.1f}" stroke="{C_BG}" stroke-width="2.5"/>')
        el.append(f'<path d="M {rx:.1f} {py:.1f} L {rx-4:.1f} {py+strip_h*0.33:.1f} L {rx+3:.1f} {py+strip_h*0.66:.1f} L {rx:.1f} {py+strip_h:.1f}" fill="none" stroke="{r_stroke}" stroke-width="1.2"/>')

    el.append(f'<line x1="{bx}" y1="{py-4:.1f}" x2="{bx}" y2="{fence_y+2:.1f}" stroke="{C_BLADE}" stroke-width="2" stroke-dasharray="4 3"/>')
    el.append(f'<line x1="{bx}" y1="{max(py+4, 108):.1f}" x2="{bx}" y2="{min(fence_y-4, 162):.1f}" stroke="{C_BLADE}" stroke-width="3.2" stroke-linecap="round"/>')

    p_lbl = step["part_label"]
    d_lbl = step["dim_label"]
    if strip_h >= 40 and kept_w >= 72:
        el.append(f'<text x="{kept_x+kept_w/2:.1f}" y="{py+strip_h/2-4:.1f}" fill="{C_INK}" font-size="11.5" font-weight="700" text-anchor="middle">{html.escape(p_lbl)}</text>')
        el.append(f'<text x="{kept_x+kept_w/2:.1f}" y="{py+strip_h/2+11:.1f}" fill="{C_MUTED}" font-size="10.5" text-anchor="middle">{html.escape(d_lbl)}</text>')
    elif strip_h < 20:
        el.append(f'<text x="{kept_x+kept_w/2:.1f}" y="{py-18:.1f}" fill="{C_INK}" font-size="11.5" font-weight="700" text-anchor="middle">{html.escape(p_lbl)}</text>')
        el.append(f'<text x="{kept_x+kept_w/2:.1f}" y="{py-5:.1f}" fill="{C_MUTED}" font-size="10.5" text-anchor="middle">{html.escape(d_lbl)}</text>')
    else:
        lx_end = kept_x - 16
        el.append(f'<line x1="{kept_x+kept_w/2:.1f}" y1="{py+strip_h/2-6:.1f}" x2="{lx_end:.1f}" y2="{py+strip_h/2-6:.1f}" stroke="{C_INK}" stroke-width="1.1"/>')
        el.append(f'<text x="{lx_end-6:.1f}" y="{py+strip_h/2-9:.1f}" fill="{C_INK}" font-size="11.5" font-weight="700" text-anchor="end">{html.escape(p_lbl)}</text>')
        el.append(f'<text x="{lx_end-6:.1f}" y="{py+strip_h/2+5:.1f}" fill="{C_MUTED}" font-size="10.5" text-anchor="end">{html.escape(d_lbl)}</text>')

    r_mid = bx + draw_r / 2
    if is_scrap and strip_h >= 40:
        if draw_r >= 42:
            el.append(f'<text x="{r_mid:.1f}" y="{py+strip_h/2+4:.1f}" fill="{C_MUTED}" font-size="10.5" text-anchor="middle">Scrap</text>')
        else:
            el.append(f'<line x1="{r_mid:.1f}" y1="{py+strip_h/2:.1f}" x2="{bx+draw_r+14:.1f}" y2="{py+strip_h/2:.1f}" stroke="{C_MUTED}" stroke-width="1"/>')
            el.append(f'<text x="{bx+draw_r+18:.1f}" y="{py+strip_h/2+4:.1f}" fill="{C_MUTED}" font-size="10.5">Scrap</text>')
    elif not is_scrap and strip_h >= 40 and draw_r >= 60:
        el.append(f'<text x="{r_mid:.1f}" y="{py+strip_h/2+4:.1f}" fill="{C_MUTED}" font-size="10.5" text-anchor="middle">Rest of strip</text>')
    elif strip_h < 20:
        el.append(f'<text x="{r_mid:.1f}" y="{py-6:.1f}" fill="{C_MUTED}" font-size="10" text-anchor="middle">Rest of strip</text>')

    el.append(arrow_up(100, 248, 218, C_INK))
    el.append(arrow_up(356, 248, 218, C_INK))
    el.append(dim_h(kept_x, bx, 24, step["stop_label"], C_INK, True))
    el.append(f'<line x1="{kept_x:.1f}" y1="28" x2="{kept_x:.1f}" y2="{py:.1f}" stroke="{C_MUTED}" stroke-width="0.8" stroke-dasharray="2 2"/>')
    el.append(f'<text x="444" y="268" fill="{C_MUTED}" font-size="10.5" font-weight="600" text-anchor="end">{html.escape(step.get("badge", ""))}</text>')
    el.append(f'<text x="16" y="253" fill="{C_MUTED}" font-size="9.5">Rip fence off</text>')
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 460 280" width="460" height="280" role="img" aria-label="Bird\'s-eye view of crosscut sled set to {html.escape(step["stop_label"])}">{"".join(el)}</svg>'


def build_cut_plan_html(spec: dict) -> str:
    slug = spec["slug"]
    ts = spec["table_saw"]
    cards = []
    for st in ts["steps"]:
        bullets = "\n".join(f"            <li>{html.escape(b)}</li>" for b in st["bullets"])
        cards.append(f"""        <article class="step-card">
          <div class="step-head">
            <h3><span class="step-num">Step {st['num']}</span> {html.escape(st['title'])}</h3>
            <span class="pill">{html.escape(st['setup'])}</span>
          </div>
          <div class="birdseye">
            {render_step_svg(st, spec)}
          </div>
          <ul class="step-list">
{bullets}
          </ul>
          <p class="yield"><strong>Parts:</strong> {html.escape(st['yield'])}</p>
        </article>""")

    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{html.escape(spec['title'])} · Cut plan</title>
  <style>
    :root {{ color-scheme: light; font-family: system-ui, -apple-system, sans-serif; color: #232018; background: #f4efe6; }}
    * {{ box-sizing: border-box; }}
    body {{ margin: 0; line-height: 1.45; }}
    main {{ max-width: 1080px; margin: auto; padding: clamp(14px, 3.5vw, 40px); }}
    header {{ display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 12px 24px; padding-bottom: 18px; }}
    h1 {{ margin: 0; font-size: 1.6rem; }}
    h2 {{ margin: 0 0 10px; font-size: 1.35rem; }}
    h3 {{ margin: 0; font-size: 1.02rem; line-height: 1.3; }}
    nav {{ display: flex; flex-wrap: wrap; gap: 8px; }}
    a {{ display: inline-block; padding: 8px 12px; border: 1px solid #785939; border-radius: 6px; color: #503721; text-decoration: none; font-size: 0.92rem; font-weight: 500; }}
    a:hover {{ background: #ece4d6; }}
    a[download] {{ color: #fffdf9; background: #503721; }}
    a[download]:hover {{ background: #3c2918; }}
    a:focus-visible {{ outline: 3px solid #232018; outline-offset: 2px; }}
    figure {{ margin: 0; }}
    .drawing {{ overflow-x: auto; border: 1px solid #b4a48f; border-radius: 8px; background: #fffdf9; }}
    .drawing img, .drawing svg {{ display: block; width: 100%; min-width: 700px; height: auto; }}
    figcaption {{ margin-top: 10px; color: #494238; font-size: 0.95rem; }}
    .section {{ margin-top: 44px; padding-top: 28px; border-top: 1px solid #cfc4b2; }}
    .lead {{ margin: 0 0 14px; max-width: 78ch; color: #363026; }}
    .safety {{ margin: 0 0 22px; padding: 12px 16px; border-left: 4px solid #b3261e; border-radius: 6px; background: #fbf3ef; color: #2b1d18; font-size: 0.94rem; }}
    .map-wrap {{ margin-bottom: 24px; }}
    .steps-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(430px, 1fr)); gap: 18px; }}
    @media (max-width: 520px) {{ .steps-grid {{ grid-template-columns: 1fr; }} }}
    .step-card {{ display: flex; flex-direction: column; gap: 10px; padding: 16px; border: 1px solid #c4b7a3; border-radius: 10px; background: #fffdf9; }}
    .step-head {{ display: flex; flex-wrap: wrap; align-items: baseline; justify-content: space-between; gap: 6px 10px; }}
    .step-num {{ display: inline-block; margin-right: 4px; padding: 2px 7px; border-radius: 4px; background: #503721; color: #fffdf9; font-size: 0.78rem; font-weight: 700; vertical-align: 1px; }}
    .pill {{ padding: 2px 8px; border: 1px solid #c9bba6; border-radius: 999px; background: #f4efe6; color: #503721; font-size: 0.8rem; font-weight: 600; white-space: nowrap; }}
    .birdseye {{ border: 1px solid #dfd6c7; border-radius: 6px; overflow: hidden; background: #fffdf9; }}
    .birdseye svg {{ display: block; width: 100%; height: auto; }}
    .step-list {{ margin: 2px 0 0; padding-left: 18px; font-size: 0.92rem; color: #2b261d; }}
    .step-list li + li {{ margin-top: 4px; }}
    .yield {{ margin: auto 0 0; padding-top: 8px; border-top: 1px solid #ece4d6; font-size: 0.86rem; color: #494238; }}
  </style>
</head>
<body>
  <main>
    <header>
      <h1>Cut plan</h1>
      <nav aria-label="Page sections and files">
        <a href="#table-saw">Table saw order</a>
        <a href="{html.escape(slug)}-3d.html">3D model</a>
        <a href="{html.escape(slug)}-preview.svg">Open preview SVG</a>
        <a href="{html.escape(slug)}-cuts.svg" download>Save cut SVG</a>
      </nav>
    </header>

    <figure>
      <div class="drawing" tabindex="0" role="region" aria-label="CNC cut layout and assembly diagram">
        <img src="{html.escape(slug)}-preview.svg" alt="Labeled plywood cut layout and orthographic views.">
      </div>
      <figcaption>Use the cut SVG for CAM. The preview shows the part sizes and assembly steps.</figcaption>
    </figure>

    <section id="table-saw" class="section" aria-labelledby="table-saw-heading">
      <h2 id="table-saw-heading">Table saw cut order</h2>
      <p class="lead">{html.escape(ts['intro'])}</p>
      <p class="safety"><strong>Safety:</strong> {html.escape(ts['safety'])}</p>

      <figure class="map-wrap">
        <div class="drawing" tabindex="0" role="region" aria-label="Bird's-eye strip map for the table saw">
          {build_strip_map_svg(spec)}
        </div>
        <figcaption>Bird's-eye strip map on one {fmt_in(spec['stock']['sheet_width'])} × {fmt_in(spec['stock']['sheet_length'])} in plywood sheet.</figcaption>
      </figure>

      <div class="steps-grid">
{chr(10).join(cards)}
      </div>
    </section>
  </main>
</body>
</html>
"""


def build_3d_html(spec: dict) -> str:
    slug = spec["slug"]
    ov = spec["overall"]
    w, d, h = float(ov["width"]), float(ov["depth"]), float(ov["height"])
    cx, cy, cz = w / 2.0, h / 2.0, d / 2.0
    max_span = max(w, d, h)
    base_dist = round(max_span * 2.5, 1)
    grid_half = int(math.ceil(max(w, d) * 1.2 / 6.0) * 6)

    parts_3d = [
        {
            "id": p["id"],
            "name": p["name"],
            "short": p["short"],
            "group": p["group"],
            "strip": p["strip"],
            "dim": p["dim_label"],
            "box": p["box"],
            "explode": p["explode"],
            "fit": p["fit"],
            "thickAxis": p["thick_axis"],
        }
        for p in spec["parts"]
    ]
    groups = spec.get("groups") or list(dict.fromkeys(p["group"] for p in parts_3d))
    face_markers = spec.get("face_markers", [])
    n_parts = len(parts_3d)
    dim_summary = f"{fmt_in(w)} × {fmt_in(d)} × {fmt_in(h)} in"

    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{html.escape(spec['title'])} · 3D model</title>
  <style>
    :root {{ color-scheme: light; font-family: system-ui, -apple-system, sans-serif; color: #232018; background: #f4efe6; }}
    * {{ box-sizing: border-box; }}
    body {{ margin: 0; line-height: 1.4; }}
    main {{ max-width: 1220px; margin: auto; padding: clamp(12px, 2.5vw, 28px); }}
    header {{ display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 10px 20px; padding-bottom: 14px; }}
    h1 {{ margin: 0; font-size: 1.5rem; }}
    .sub {{ margin: 2px 0 0; font-size: 0.9rem; color: #595246; }}
    nav {{ display: flex; flex-wrap: wrap; gap: 8px; }}
    a {{ display: inline-block; padding: 7px 12px; border: 1px solid #785939; border-radius: 6px; color: #503721; text-decoration: none; font-size: 0.9rem; font-weight: 500; }}
    a:hover {{ background: #ece4d6; }}
    a[download] {{ color: #fffdf9; background: #503721; }}
    a[download]:hover {{ background: #3c2918; }}
    a:focus-visible, button:focus-visible, input:focus-visible {{ outline: 3px solid #232018; outline-offset: 2px; }}

    .workspace {{ display: grid; grid-template-columns: minmax(0, 1fr) 310px; gap: 16px; align-items: start; }}
    @media (max-width: 900px) {{ .workspace {{ grid-template-columns: 1fr; }} }}

    .stage-card {{ border: 1px solid #b4a48f; border-radius: 10px; background: #fffdf9; overflow: hidden; display: flex; flex-direction: column; }}
    .toolbar {{ display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 10px 16px; padding: 10px 14px; border-bottom: 1px solid #e3dacb; background: #faf6ee; }}
    .views {{ display: flex; flex-wrap: wrap; gap: 6px; }}
    button.vbtn {{ padding: 5px 10px; border: 1px solid #c5b8a4; border-radius: 6px; background: #fffdf9; color: #363026; font-size: 0.83rem; font-weight: 600; cursor: pointer; }}
    button.vbtn:hover {{ background: #efe8da; }}
    button.vbtn.active {{ background: #503721; color: #fffdf9; border-color: #503721; }}
    .toggles {{ display: flex; flex-wrap: wrap; align-items: center; gap: 12px; font-size: 0.85rem; color: #363026; }}
    .toggles label {{ display: inline-flex; align-items: center; gap: 5px; cursor: pointer; font-weight: 500; }}

    .viewport {{ position: relative; width: 100%; height: min(68vh, 620px); min-height: 440px; background: radial-gradient(circle at 50% 42%, #fffdf9 0%, #f1eadf 100%); cursor: grab; touch-action: none; user-select: none; overflow: hidden; }}
    .viewport:active {{ cursor: grabbing; }}
    canvas {{ display: block; width: 100%; height: 100%; }}
    .leaders-svg {{ position: absolute; inset: 0; width: 100%; height: 100%; pointer-events: none; }}
    .labels-layer {{ position: absolute; inset: 0; pointer-events: none; overflow: hidden; }}
    .label-tag {{ position: absolute; transform: translate(-50%, -50%); padding: 3px 7px; border-radius: 5px; border: 1px solid #8a7254; background: rgba(255, 253, 249, 0.94); color: #232018; font-size: 11.5px; font-weight: 600; white-space: nowrap; pointer-events: auto; cursor: pointer; box-shadow: 0 1px 4px rgba(35,32,24,0.14); transition: opacity 0.15s, background 0.15s, border-color 0.15s; }}
    .label-tag:hover {{ border-color: #275b84; background: #eef5fb; z-index: 20 !important; }}
    .label-tag.selected {{ border-color: #275b84; background: #275b84; color: #fffdf9; z-index: 30 !important; }}
    .label-tag.dim {{ opacity: 0.28; }}
    .label-tag .sz {{ font-weight: 400; opacity: 0.78; margin-left: 4px; font-size: 10.5px; }}
    .face-badge {{ position: absolute; transform: translate(-50%, -50%); padding: 3px 8px; border-radius: 999px; background: rgba(80, 55, 33, 0.86); color: #fffdf9; font-size: 10.5px; font-weight: 700; letter-spacing: 0.02em; pointer-events: none; white-space: nowrap; }}

    .sliders {{ display: grid; grid-template-columns: 1fr 1fr; gap: 14px; padding: 12px 14px; border-top: 1px solid #e3dacb; background: #faf6ee; }}
    @media (max-width: 620px) {{ .sliders {{ grid-template-columns: 1fr; }} }}
    .slider-row {{ display: flex; flex-direction: column; gap: 4px; }}
    .slider-head {{ display: flex; justify-content: space-between; font-size: 0.85rem; font-weight: 600; color: #363026; }}
    .slider-head span.val {{ color: #503721; font-variant-numeric: tabular-nums; }}
    input[type="range"] {{ width: 100%; accent-color: #503721; cursor: pointer; }}

    .hint-bar {{ padding: 9px 14px; border-top: 1px solid #ebe3d6; font-size: 0.86rem; color: #494238; display: flex; justify-content: space-between; flex-wrap: wrap; gap: 6px; }}
    .fit-box {{ padding: 12px 14px; border-bottom: 1px solid #e3dacb; background: #f6f0e4; min-height: 78px; }}
    .fit-title {{ font-size: 0.92rem; font-weight: 700; color: #232018; margin: 0 0 3px; display: flex; justify-content: space-between; gap: 8px; }}
    .fit-meta {{ font-size: 0.78rem; font-weight: 600; color: #275b84; }}
    .fit-desc {{ margin: 0; font-size: 0.85rem; color: #363026; }}

    .sidebar {{ border: 1px solid #b4a48f; border-radius: 10px; background: #fffdf9; overflow: hidden; }}
    .parts-scroll {{ max-height: min(62vh, 560px); overflow-y: auto; padding: 8px; }}
    .group-label {{ font-size: 0.75rem; font-weight: 700; text-transform: uppercase; letter-spacing: 0.05em; color: #786a58; padding: 8px 8px 4px; }}
    button.part-btn {{ width: 100%; display: flex; align-items: center; justify-content: space-between; gap: 8px; text-align: left; padding: 7px 9px; margin-bottom: 2px; border: 1px solid transparent; border-radius: 6px; background: transparent; color: #232018; font-size: 0.86rem; cursor: pointer; }}
    button.part-btn:hover {{ background: #f4efe6; }}
    button.part-btn.selected {{ background: #e8f1f8; border-color: #275b84; color: #163752; font-weight: 600; }}
    button.part-btn.hidden-step {{ opacity: 0.4; }}
    .p-left {{ display: flex; align-items: center; gap: 7px; min-width: 0; }}
    .p-num {{ width: 19px; height: 19px; border-radius: 4px; background: #efe7d8; color: #503721; font-size: 0.74rem; font-weight: 700; display: inline-flex; align-items: center; justify-content: center; flex-shrink: 0; }}
    button.part-btn.selected .p-num {{ background: #275b84; color: #fffdf9; }}
    .p-dim {{ font-size: 0.79rem; color: #595246; white-space: nowrap; font-variant-numeric: tabular-nums; }}
    .clear-btn {{ margin-top: 6px; padding: 4px 8px; border: 1px solid #c5b8a4; border-radius: 5px; background: #fffdf9; color: #503721; font-size: 0.78rem; font-weight: 600; cursor: pointer; }}
    .clear-btn:hover {{ background: #efe8da; }}
    .no-webgl {{ position: absolute; inset: 0; display: grid; place-items: center; padding: 24px; text-align: center; color: #595246; }}
  </style>
</head>
<body>
  <main>
    <header>
      <div>
        <h1>{html.escape(spec['title'])} · 3D model</h1>
        <p class="sub">{html.escape(spec['subtitle'])} · {n_parts} parts</p>
      </div>
      <nav aria-label="Related pages and files">
        <a href="{html.escape(slug)}.html">Cut plan &amp; table saw</a>
        <a href="{html.escape(slug)}-cuts.svg" download>Save cut SVG</a>
      </nav>
    </header>

    <section class="workspace" aria-label="Interactive 3D viewer and part list">
      <div class="stage-card">
        <div class="toolbar">
          <div class="views" role="group" aria-label="Camera views">
            <button class="vbtn active" data-view="photo" type="button">Photo angle</button>
            <button class="vbtn" data-view="faceA" type="button">Face A</button>
            <button class="vbtn" data-view="faceB" type="button">Face B</button>
            <button class="vbtn" data-view="back" type="button">Back</button>
            <button class="vbtn" data-view="bottom" type="button">Underside</button>
            <button class="vbtn" id="quick-explode" type="button">Exploded view</button>
          </div>
          <div class="toggles">
            <label><input id="toggle-labels" type="checkbox" checked> Labels</label>
            <label><input id="toggle-faces" type="checkbox" checked> Face markers</label>
          </div>
        </div>

        <div class="viewport" id="viewport">
          <canvas id="glcanvas" aria-label="Interactive 3D plywood model"></canvas>
          <svg class="leaders-svg" id="leaders-svg" aria-hidden="true"></svg>
          <div class="labels-layer" id="labels-layer"></div>
        </div>

        <div class="sliders">
          <div class="slider-row">
            <div class="slider-head">
              <label for="explode-range">Explode parts</label>
              <span class="val" id="explode-val">0%</span>
            </div>
            <input id="explode-range" type="range" min="0" max="100" value="0">
          </div>
          <div class="slider-row">
            <div class="slider-head">
              <label for="step-range">Assembly order</label>
              <span class="val" id="step-val">{n_parts} of {n_parts} parts</span>
            </div>
            <input id="step-range" type="range" min="1" max="{n_parts}" value="{n_parts}">
          </div>
        </div>

        <div class="hint-bar">
          <span>Drag to orbit, scroll to zoom, and click any part to see how it fits.</span>
          <span>Use Explode to inspect hidden cleats and butt joints.</span>
        </div>
      </div>

      <aside class="sidebar" aria-label="Parts list">
        <div class="fit-box" id="fit-box">
          <p class="fit-title"><span>All {n_parts} parts</span><span class="fit-meta">{dim_summary}</span></p>
          <p class="fit-desc">Click a part below or tap a label in 3D to inspect its joint.</p>
        </div>
        <div class="parts-scroll" id="parts-list"></div>
      </aside>
    </section>
  </main>

  <script>
  (() => {{
    const PARTS = {json.dumps(parts_3d, ensure_ascii=False)};
    const GROUPS = {json.dumps(groups, ensure_ascii=False)};
    const FACE_MARKERS = {json.dumps(face_markers, ensure_ascii=False)};
    const CX = {cx:.4f}, CY = {cy:.4f}, CZ = {cz:.4f};
    const BASE_DIST = {base_dist:.1f};
    const GRID_HALF = {grid_half};
    const DIM_SUMMARY = {json.dumps(dim_summary)};

    const canvas = document.getElementById("glcanvas");
    const viewport = document.getElementById("viewport");
    const leadersSvg = document.getElementById("leaders-svg");
    const labelsLayer = document.getElementById("labels-layer");
    const partsListEl = document.getElementById("parts-list");
    const fitBox = document.getElementById("fit-box");
    const explodeRange = document.getElementById("explode-range");
    const explodeVal = document.getElementById("explode-val");
    const stepRange = document.getElementById("step-range");
    const stepVal = document.getElementById("step-val");
    const toggleLabels = document.getElementById("toggle-labels");
    const toggleFaces = document.getElementById("toggle-faces");
    const quickExplodeBtn = document.getElementById("quick-explode");

    const gl = canvas.getContext("webgl", {{ antialias: true, alpha: true, preserveDrawingBuffer: true }});
    if (!gl) {{
      viewport.innerHTML = '<div class="no-webgl">WebGL is off in this browser. Enable hardware acceleration to inspect the 3D model.</div>';
      return;
    }}

    const state = {{
      yaw: 0.68, pitch: 0.24, dist: BASE_DIST,
      targetYaw: 0.68, targetPitch: 0.24, targetDist: BASE_DIST,
      explode: 0.0, targetExplode: 0.0,
      stepCount: PARTS.length,
      selectedId: null, hoverId: null,
      showLabels: true, showFaces: true,
    }};

    function mat4Identity() {{ const m = new Float32Array(16); m[0]=m[5]=m[10]=m[15]=1; return m; }}
    function mat4Mul(a, b) {{
      const o = new Float32Array(16);
      for (let c = 0; c < 4; c++)
        for (let r = 0; r < 4; r++)
          o[c*4+r] = a[r]*b[c*4] + a[4+r]*b[c*4+1] + a[8+r]*b[c*4+2] + a[12+r]*b[c*4+3];
      return o;
    }}
    function mat4Perspective(fovRad, aspect, near, far) {{
      const f = 1.0 / Math.tan(fovRad / 2), nf = 1 / (near - far);
      const m = new Float32Array(16);
      m[0] = f / aspect; m[5] = f; m[10] = (far + near) * nf; m[11] = -1; m[14] = (2 * far * near) * nf;
      return m;
    }}
    function mat4LookAt(eye, target, up) {{
      let zx = eye[0]-target[0], zy = eye[1]-target[1], zz = eye[2]-target[2];
      let zl = Math.hypot(zx, zy, zz); zx/=zl; zy/=zl; zz/=zl;
      let xx = up[1]*zz - up[2]*zy, xy = up[2]*zx - up[0]*zz, xz = up[0]*zy - up[1]*zx;
      let xl = Math.hypot(xx, xy, xz); xx/=xl; xy/=xl; xz/=xl;
      const yx = zy*xz - zz*xy, yy = zz*xx - zx*xz, yz = zx*xy - zy*xx;
      const m = mat4Identity();
      m[0]=xx; m[4]=xy; m[8]=xz;  m[12]=-(xx*eye[0]+xy*eye[1]+xz*eye[2]);
      m[1]=yx; m[5]=yy; m[9]=yz;  m[13]=-(yx*eye[0]+yy*eye[1]+yz*eye[2]);
      m[2]=zx; m[6]=zy; m[10]=zz; m[14]=-(zx*eye[0]+zy*eye[1]+zz*eye[2]);
      return m;
    }}
    function projectPoint(pt, mvp, w, h) {{
      const [x, y, z] = pt;
      const cx = mvp[0]*x + mvp[4]*y + mvp[8]*z + mvp[12];
      const cy = mvp[1]*x + mvp[5]*y + mvp[9]*z + mvp[13];
      const cz = mvp[2]*x + mvp[6]*y + mvp[10]*z + mvp[14];
      const cw = mvp[3]*x + mvp[7]*y + mvp[11]*z + mvp[15];
      if (cw <= 0.001) return null;
      return {{ x: ((cx/cw)*0.5 + 0.5)*w, y: (1 - ((cy/cw)*0.5 + 0.5))*h, z: cz/cw }};
    }}

    function compile(type, src) {{
      const s = gl.createShader(type); gl.shaderSource(s, src); gl.compileShader(s);
      if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(s));
      return s;
    }}
    function makeProg(vs, fs) {{
      const p = gl.createProgram();
      gl.attachShader(p, compile(gl.VERTEX_SHADER, vs));
      gl.attachShader(p, compile(gl.FRAGMENT_SHADER, fs));
      gl.linkProgram(p);
      if (!gl.getProgramParameter(p, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(p));
      return p;
    }}

    const solidProg = makeProg(
      `attribute vec3 aPos; attribute vec3 aNorm; attribute vec2 aUv; attribute float aIsEdge;
       uniform mat4 uMvp; uniform vec3 uOffset;
       varying vec3 vNorm; varying vec2 vUv; varying float vIsEdge;
       void main() {{ vNorm = aNorm; vUv = aUv; vIsEdge = aIsEdge; gl_Position = uMvp * vec4(aPos + uOffset, 1.0); }}`,
      `precision mediump float;
       varying vec3 vNorm; varying vec2 vUv; varying float vIsEdge;
       uniform sampler2D uFaceTex; uniform sampler2D uEdgeTex; uniform vec3 uTint; uniform float uAlpha;
       void main() {{
         vec3 n = normalize(vNorm);
         float d1 = max(dot(n, normalize(vec3(0.55, 0.82, 0.65))), 0.0);
         float d2 = max(dot(n, normalize(vec3(-0.65, 0.35, -0.55))), 0.0);
         float shade = 0.50 + 0.40 * d1 + 0.16 * d2;
         vec3 tex = vIsEdge > 0.5 ? texture2D(uEdgeTex, vUv).rgb : texture2D(uFaceTex, vUv).rgb;
         gl_FragColor = vec4(tex * uTint * shade, uAlpha);
       }}`
    );
    const lineProg = makeProg(
      `attribute vec3 aPos; uniform mat4 uMvp; uniform vec3 uOffset;
       void main() {{ gl_Position = uMvp * vec4(aPos + uOffset, 1.0); }}`,
      `precision mediump float; uniform vec4 uColor; void main() {{ gl_FragColor = uColor; }}`
    );

    function makeTex(drawFn, w, h) {{
      const c = document.createElement("canvas"); c.width = w; c.height = h;
      drawFn(c.getContext("2d"), w, h);
      const tex = gl.createTexture(); gl.bindTexture(gl.TEXTURE_2D, tex);
      gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, c);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.REPEAT);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.REPEAT);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
      gl.generateMipmap(gl.TEXTURE_2D);
      return tex;
    }}

    const faceTex = makeTex((ctx, w, h) => {{
      ctx.fillStyle = "#e8d2ad"; ctx.fillRect(0, 0, w, h);
      for (let i = 0; i < 90; i++) {{
        const x = (i / 90) * w;
        ctx.strokeStyle = i % 3 === 0 ? "rgba(166,130,86,0.16)" : "rgba(255,248,232,0.18)";
        ctx.lineWidth = 1.5 + (i % 4);
        ctx.beginPath();
        for (let y = 0; y <= h; y += 16) {{
          const dx = Math.sin((y / h) * Math.PI * 2 + i * 0.45) * 4.5;
          if (y === 0) ctx.moveTo(x + dx, y); else ctx.lineTo(x + dx, y);
        }}
        ctx.stroke();
      }}
    }}, 256, 256);

    const edgeTex = makeTex((ctx, w, h) => {{
      const bands = [
        [0.00, 0.14, "#dfcaa2"], [0.14, 0.24, "#8e6a43"], [0.24, 0.42, "#d8bd91"],
        [0.42, 0.58, "#7e5a36"], [0.58, 0.76, "#d8bd91"], [0.76, 0.86, "#8e6a43"], [0.86, 1.00, "#dfcaa2"],
      ];
      for (const [a, b, col] of bands) {{ ctx.fillStyle = col; ctx.fillRect(a * w, 0, (b - a) * w + 1, h); }}
    }}, 128, 64);

    function buildBoxBuffers(part) {{
      const [x0, x1, y0, y1, z0, z1] = part.box;
      const ax0 = x0-CX, ax1 = x1-CX, ay0 = y0-CY, ay1 = y1-CY, az0 = z0-CZ, az1 = z1-CZ;
      const ta = part.thickAxis;
      const faces = [
        {{ n:[ 1,0,0], axis:"x", v:[[ax1,ay0,az1],[ax1,ay0,az0],[ax1,ay1,az0],[ax1,ay1,az1]], uSpan:z1-z0, vSpan:y1-y0, uIsThick:ta==="z" }},
        {{ n:[-1,0,0], axis:"x", v:[[ax0,ay0,az0],[ax0,ay0,az1],[ax0,ay1,az1],[ax0,ay1,az0]], uSpan:z1-z0, vSpan:y1-y0, uIsThick:ta==="z" }},
        {{ n:[ 0,1,0], axis:"y", v:[[ax0,ay1,az1],[ax1,ay1,az1],[ax1,ay1,az0],[ax0,ay1,az0]], uSpan:x1-x0, vSpan:z1-z0, uIsThick:ta==="x" }},
        {{ n:[ 0,-1,0], axis:"y", v:[[ax0,ay0,az0],[ax1,ay0,az0],[ax1,ay0,az1],[ax0,ay0,az1]], uSpan:x1-x0, vSpan:z1-z0, uIsThick:ta==="x" }},
        {{ n:[ 0,0,1], axis:"z", v:[[ax0,ay0,az1],[ax1,ay0,az1],[ax1,ay1,az1],[ax0,ay1,az1]], uSpan:x1-x0, vSpan:y1-y0, uIsThick:ta==="x" }},
        {{ n:[ 0,0,-1], axis:"z", v:[[ax1,ay0,az0],[ax0,ay0,az0],[ax0,ay1,az0],[ax1,ay1,az0]], uSpan:x1-x0, vSpan:y1-y0, uIsThick:ta==="x" }},
      ];
      const verts = [];
      for (const f of faces) {{
        const isEdge = f.axis !== ta ? 1.0 : 0.0;
        const uvs = isEdge > 0.5
          ? (f.uIsThick ? [[0,0],[1,0],[1,1],[0,1]] : [[0,0],[0,1],[1,1],[1,0]])
          : [[0,0],[f.uSpan/18,0],[f.uSpan/18,f.vSpan/18],[0,f.vSpan/18]];
        for (const k of [0,1,2,0,2,3])
          verts.push(f.v[k][0], f.v[k][1], f.v[k][2], f.n[0], f.n[1], f.n[2], uvs[k][0], uvs[k][1], isEdge);
      }}
      const triBuf = gl.createBuffer();
      gl.bindBuffer(gl.ARRAY_BUFFER, triBuf);
      gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(verts), gl.STATIC_DRAW);

      const c = [[ax0,ay0,az0],[ax1,ay0,az0],[ax1,ay1,az0],[ax0,ay1,az0],[ax0,ay0,az1],[ax1,ay0,az1],[ax1,ay1,az1],[ax0,ay1,az1]];
      const lineVerts = [];
      for (const idx of [0,1,1,2,2,3,3,0,4,5,5,6,6,7,7,4,0,4,1,5,2,6,3,7]) lineVerts.push(...c[idx]);
      const lineBuf = gl.createBuffer();
      gl.bindBuffer(gl.ARRAY_BUFFER, lineBuf);
      gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(lineVerts), gl.STATIC_DRAW);
      return {{ triBuf, lineBuf, center: [(ax0+ax1)/2, (ay0+ay1)/2, (az0+az1)/2] }};
    }}

    const meshes = PARTS.map(p => ({{ part: p, ...buildBoxBuffers(p) }}));
    const floorVerts = [];
    const fy = -CY - 0.04;
    for (let i = -GRID_HALF; i <= GRID_HALF; i += 6) {{
      floorVerts.push(i, fy, -GRID_HALF, i, fy, GRID_HALF);
      floorVerts.push(-GRID_HALF, fy, i, GRID_HALF, fy, i);
    }}
    const floorBuf = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, floorBuf);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(floorVerts), gl.STATIC_DRAW);

    const partButtons = new Map(), labelEls = new Map();
    for (const g of GROUPS) {{
      const h = document.createElement("div"); h.className = "group-label"; h.textContent = g;
      partsListEl.appendChild(h);
      PARTS.forEach((p, idx) => {{
        if (p.group !== g) return;
        const btn = document.createElement("button"); btn.type = "button"; btn.className = "part-btn";
        btn.innerHTML = `<span class="p-left"><span class="p-num">${{idx+1}}</span><span>${{p.name}}</span></span><span class="p-dim">${{p.dim}}</span>`;
        btn.addEventListener("click", () => selectPart(state.selectedId === p.id ? null : p.id));
        btn.addEventListener("mouseenter", () => {{ state.hoverId = p.id; }});
        btn.addEventListener("mouseleave", () => {{ if (state.hoverId === p.id) state.hoverId = null; }});
        partsListEl.appendChild(btn);
        partButtons.set(p.id, btn);
      }});
    }}

    PARTS.forEach((p, idx) => {{
      const tag = document.createElement("button"); tag.type = "button"; tag.className = "label-tag";
      tag.innerHTML = `${{idx+1}}. ${{p.short}}<span class="sz">${{p.dim}}</span>`;
      tag.addEventListener("click", (e) => {{ e.stopPropagation(); selectPart(state.selectedId === p.id ? null : p.id); }});
      tag.addEventListener("mouseenter", () => {{ state.hoverId = p.id; }});
      tag.addEventListener("mouseleave", () => {{ if (state.hoverId === p.id) state.hoverId = null; }});
      labelsLayer.appendChild(tag);
      labelEls.set(p.id, tag);
    }});

    const faceBadges = FACE_MARKERS.map(b => {{
      const el = document.createElement("div"); el.className = "face-badge"; el.textContent = b.text;
      labelsLayer.appendChild(el);
      return {{ ...b, el }};
    }});

    function selectPart(id) {{
      state.selectedId = id;
      for (const [pid, btn] of partButtons) btn.classList.toggle("selected", pid === id);
      if (!id) {{
        fitBox.innerHTML = `<p class="fit-title"><span>All ${{PARTS.length}} parts</span><span class="fit-meta">${{DIM_SUMMARY}}</span></p><p class="fit-desc">Click a part below or tap a label in 3D to inspect its joint.</p>`;
      }} else {{
        const p = PARTS.find(x => x.id === id);
        fitBox.innerHTML = `<p class="fit-title"><span>${{p.name}}</span><span class="fit-meta">${{p.dim}} · ${{p.strip}}</span></p><p class="fit-desc">${{p.fit}}</p><button class="clear-btn" type="button" id="clear-sel">Show all parts</button>`;
        document.getElementById("clear-sel").addEventListener("click", () => selectPart(null));
      }}
    }}

    const VIEWS = {{
      photo:  {{ yaw: 0.68, pitch: 0.24, dist: BASE_DIST }},
      faceA:  {{ yaw: 0.04, pitch: 0.14, dist: BASE_DIST * 0.95 }},
      faceB:  {{ yaw: 1.53, pitch: 0.14, dist: BASE_DIST * 0.95 }},
      back:   {{ yaw: -2.42, pitch: 0.28, dist: BASE_DIST * 1.02 }},
      bottom: {{ yaw: 0.72, pitch: -0.58, dist: BASE_DIST }},
    }};
    const viewButtons = Array.from(document.querySelectorAll("button.vbtn[data-view]"));
    viewButtons.forEach(btn => {{
      btn.addEventListener("click", () => {{
        const v = VIEWS[btn.dataset.view];
        state.targetYaw = v.yaw; state.targetPitch = v.pitch; state.targetDist = v.dist;
        viewButtons.forEach(b => b.classList.toggle("active", b === btn));
      }});
    }});

    let dragging = false, lastX = 0, lastY = 0;
    viewport.addEventListener("pointerdown", (e) => {{
      if (e.target.closest(".label-tag")) return;
      dragging = true; lastX = e.clientX; lastY = e.clientY;
      viewport.setPointerCapture(e.pointerId);
      viewButtons.forEach(b => b.classList.remove("active"));
    }});
    viewport.addEventListener("pointermove", (e) => {{
      if (!dragging) return;
      const dx = e.clientX - lastX, dy = e.clientY - lastY;
      lastX = e.clientX; lastY = e.clientY;
      state.targetYaw -= dx * 0.0085;
      state.targetPitch = Math.max(-1.25, Math.min(1.25, state.targetPitch + dy * 0.0075));
      state.yaw = state.targetYaw; state.pitch = state.targetPitch;
    }});
    viewport.addEventListener("pointerup", () => {{ dragging = false; }});
    viewport.addEventListener("pointercancel", () => {{ dragging = false; }});
    viewport.addEventListener("wheel", (e) => {{
      e.preventDefault();
      state.targetDist = Math.max(BASE_DIST * 0.45, Math.min(BASE_DIST * 2.0, state.targetDist + e.deltaY * 0.045));
      state.dist = state.targetDist;
    }}, {{ passive: false }});

    explodeRange.addEventListener("input", () => {{
      state.targetExplode = Number(explodeRange.value) / 100;
      state.explode = state.targetExplode;
      explodeVal.textContent = `${{explodeRange.value}}%`;
      quickExplodeBtn.classList.toggle("active", state.targetExplode >= 0.4);
    }});
    quickExplodeBtn.addEventListener("click", () => {{
      const next = state.targetExplode < 0.4 ? 0.65 : 0.0;
      state.targetExplode = next;
      explodeRange.value = String(Math.round(next * 100));
      explodeVal.textContent = `${{Math.round(next * 100)}}%`;
      quickExplodeBtn.classList.toggle("active", next >= 0.4);
    }});
    stepRange.addEventListener("input", () => {{
      state.stepCount = Number(stepRange.value);
      stepVal.textContent = `${{state.stepCount}} of ${{PARTS.length}} parts`;
      PARTS.forEach((p, idx) => partButtons.get(p.id).classList.toggle("hidden-step", idx >= state.stepCount));
    }});
    toggleLabels.addEventListener("change", () => {{ state.showLabels = toggleLabels.checked; }});
    toggleFaces.addEventListener("change", () => {{ state.showFaces = toggleFaces.checked; }});

    function resize() {{
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      const w = viewport.clientWidth, h = viewport.clientHeight;
      if (canvas.width !== Math.round(w*dpr) || canvas.height !== Math.round(h*dpr)) {{
        canvas.width = Math.round(w*dpr); canvas.height = Math.round(h*dpr);
      }}
      gl.viewport(0, 0, canvas.width, canvas.height);
    }}
    window.addEventListener("resize", resize);
    resize();

    const sLoc = {{
      aPos: gl.getAttribLocation(solidProg, "aPos"), aNorm: gl.getAttribLocation(solidProg, "aNorm"),
      aUv: gl.getAttribLocation(solidProg, "aUv"), aIsEdge: gl.getAttribLocation(solidProg, "aIsEdge"),
      uMvp: gl.getUniformLocation(solidProg, "uMvp"), uOffset: gl.getUniformLocation(solidProg, "uOffset"),
      uFaceTex: gl.getUniformLocation(solidProg, "uFaceTex"), uEdgeTex: gl.getUniformLocation(solidProg, "uEdgeTex"),
      uTint: gl.getUniformLocation(solidProg, "uTint"), uAlpha: gl.getUniformLocation(solidProg, "uAlpha"),
    }};
    const lLoc = {{
      aPos: gl.getAttribLocation(lineProg, "aPos"), uMvp: gl.getUniformLocation(lineProg, "uMvp"),
      uOffset: gl.getUniformLocation(lineProg, "uOffset"), uColor: gl.getUniformLocation(lineProg, "uColor"),
    }};

    function render() {{
      resize();
      state.yaw += (state.targetYaw - state.yaw) * 0.14;
      state.pitch += (state.targetPitch - state.pitch) * 0.14;
      state.dist += (state.targetDist - state.dist) * 0.14;
      state.explode += (state.targetExplode - state.explode) * 0.16;

      const w = viewport.clientWidth, h = viewport.clientHeight;
      const effDist = state.dist + state.explode * (BASE_DIST * 0.30);
      const eye = [
        Math.sin(state.yaw) * Math.cos(state.pitch) * effDist,
        Math.sin(state.pitch) * effDist,
        Math.cos(state.yaw) * Math.cos(state.pitch) * effDist,
      ];
      const proj = mat4Perspective(Math.PI / 5.2, w / Math.max(h, 1), 1.0, BASE_DIST * 6.0);
      const view = mat4LookAt(eye, [0, 0.5, 0], [0, 1, 0]);
      const mvp = mat4Mul(proj, view);

      gl.clearColor(0, 0, 0, 0);
      gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
      gl.enable(gl.DEPTH_TEST);
      gl.enable(gl.BLEND);
      gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);

      gl.useProgram(lineProg);
      gl.uniformMatrix4fv(lLoc.uMvp, false, mvp);
      gl.uniform3f(lLoc.uOffset, 0, 0, 0);
      gl.uniform4f(lLoc.uColor, 0.52, 0.46, 0.39, 0.25);
      gl.bindBuffer(gl.ARRAY_BUFFER, floorBuf);
      gl.enableVertexAttribArray(lLoc.aPos);
      gl.vertexAttribPointer(lLoc.aPos, 3, gl.FLOAT, false, 0, 0);
      gl.drawArrays(gl.LINES, 0, floorVerts.length / 3);

      const focusId = state.selectedId || state.hoverId;
      const activeMeshes = meshes.slice(0, state.stepCount);

      gl.useProgram(solidProg);
      gl.uniformMatrix4fv(sLoc.uMvp, false, mvp);
      gl.activeTexture(gl.TEXTURE0); gl.bindTexture(gl.TEXTURE_2D, faceTex); gl.uniform1i(sLoc.uFaceTex, 0);
      gl.activeTexture(gl.TEXTURE1); gl.bindTexture(gl.TEXTURE_2D, edgeTex); gl.uniform1i(sLoc.uEdgeTex, 1);
      gl.enableVertexAttribArray(sLoc.aPos); gl.enableVertexAttribArray(sLoc.aNorm);
      gl.enableVertexAttribArray(sLoc.aUv); gl.enableVertexAttribArray(sLoc.aIsEdge);

      const drawMesh = (m, isFocused, isDim) => {{
        gl.uniform3f(sLoc.uOffset, m.part.explode[0]*state.explode, m.part.explode[1]*state.explode, m.part.explode[2]*state.explode);
        if (isFocused) {{ gl.uniform3f(sLoc.uTint, 0.55, 0.80, 1.05); gl.uniform1f(sLoc.uAlpha, 1.0); }}
        else if (isDim) {{ gl.uniform3f(sLoc.uTint, 0.86, 0.82, 0.76); gl.uniform1f(sLoc.uAlpha, 0.45); }}
        else {{ gl.uniform3f(sLoc.uTint, 1.0, 1.0, 1.0); gl.uniform1f(sLoc.uAlpha, 1.0); }}
        gl.bindBuffer(gl.ARRAY_BUFFER, m.triBuf);
        gl.vertexAttribPointer(sLoc.aPos, 3, gl.FLOAT, false, 36, 0);
        gl.vertexAttribPointer(sLoc.aNorm, 3, gl.FLOAT, false, 36, 12);
        gl.vertexAttribPointer(sLoc.aUv, 2, gl.FLOAT, false, 36, 24);
        gl.vertexAttribPointer(sLoc.aIsEdge, 1, gl.FLOAT, false, 36, 32);
        gl.drawArrays(gl.TRIANGLES, 0, 36);
      }};

      gl.depthMask(true);
      for (const m of activeMeshes) {{
        const isFoc = focusId === m.part.id;
        if (!focusId || isFoc) drawMesh(m, isFoc, false);
      }}
      if (focusId) {{
        gl.depthMask(false);
        for (const m of activeMeshes) if (m.part.id !== focusId) drawMesh(m, false, true);
        gl.depthMask(true);
      }}

      gl.useProgram(lineProg);
      gl.uniformMatrix4fv(lLoc.uMvp, false, mvp);
      gl.enableVertexAttribArray(lLoc.aPos);
      for (const m of activeMeshes) {{
        const isFoc = focusId === m.part.id, isDim = !!focusId && !isFoc;
        gl.uniform3f(lLoc.uOffset, m.part.explode[0]*state.explode, m.part.explode[1]*state.explode, m.part.explode[2]*state.explode);
        if (isFoc) gl.uniform4f(lLoc.uColor, 0.15, 0.36, 0.52, 1.0);
        else if (isDim) gl.uniform4f(lLoc.uColor, 0.42, 0.33, 0.23, 0.42);
        else gl.uniform4f(lLoc.uColor, 0.35, 0.26, 0.17, 0.65);
        gl.bindBuffer(gl.ARRAY_BUFFER, m.lineBuf);
        gl.vertexAttribPointer(lLoc.aPos, 3, gl.FLOAT, false, 0, 0);
        gl.drawArrays(gl.LINES, 0, 24);
      }}

      const leftItems = [], rightItems = [];
      PARTS.forEach((p, idx) => {{
        const tag = labelEls.get(p.id);
        if (!state.showLabels || idx >= state.stepCount) {{ tag.style.display = "none"; return; }}
        const m = meshes[idx];
        const s = projectPoint([
          m.center[0] + p.explode[0]*state.explode,
          m.center[1] + p.explode[1]*state.explode,
          m.center[2] + p.explode[2]*state.explode,
        ], mvp, w, h);
        if (!s || s.z > 1.0) {{ tag.style.display = "none"; return; }}
        tag.style.display = "";
        (s.x < w * 0.5 ? leftItems : rightItems).push({{ tag, p, ax: s.x, ay: s.y, y: s.y }});
      }});

      function layoutCol(items, isLeft) {{
        items.sort((a, b) => a.ay - b.ay);
        const minGap = 28, padTop = 20, padBot = h - 22;
        for (let i = 0; i < items.length; i++) {{
          items[i].y = Math.max(padTop, Math.min(padBot, items[i].ay));
          if (i > 0 && items[i].y < items[i-1].y + minGap) items[i].y = items[i-1].y + minGap;
        }}
        if (items.length && items[items.length-1].y > padBot) {{
          items[items.length-1].y = padBot;
          for (let i = items.length - 2; i >= 0; i--)
            if (items[i].y > items[i+1].y - minGap) items[i].y = Math.max(padTop, items[i+1].y - minGap);
        }}
        for (const item of items) {{
          const tw = item.tag.offsetWidth || 130;
          const x = isLeft ? Math.max(10 + tw/2, Math.min(w*0.22, 16 + tw/2)) : Math.min(w - 10 - tw/2, Math.max(w*0.78, w - 16 - tw/2));
          item.anchorEdgeX = isLeft ? x + tw/2 : x - tw/2;
          item.tag.style.left = `${{x.toFixed(1)}}px`;
          item.tag.style.top = `${{item.y.toFixed(1)}}px`;
          item.tag.style.zIndex = String(focusId === item.p.id ? 40 : 10);
          item.tag.classList.toggle("selected", state.selectedId === item.p.id);
          item.tag.classList.toggle("dim", !!focusId && focusId !== item.p.id);
        }}
      }}
      layoutCol(leftItems, true);
      layoutCol(rightItems, false);

      leadersSvg.innerHTML = leftItems.concat(rightItems).map(item => {{
        const isFoc = focusId === item.p.id, isDim = !!focusId && !isFoc;
        const col = isFoc ? "#275b84" : "#785939";
        const op = isDim ? "0.22" : (isFoc ? "0.95" : "0.58");
        const sw = isFoc ? "1.8" : "1.1";
        return `<line x1="${{item.anchorEdgeX.toFixed(1)}}" y1="${{item.y.toFixed(1)}}" x2="${{item.ax.toFixed(1)}}" y2="${{item.ay.toFixed(1)}}" stroke="${{col}}" stroke-opacity="${{op}}" stroke-width="${{sw}}"/><circle cx="${{item.ax.toFixed(1)}}" cy="${{item.ay.toFixed(1)}}" r="${{isFoc ? 3.5 : 2.6}}" fill="${{col}}" fill-opacity="${{op}}"/>`;
      }}).join("");

      for (const b of faceBadges) {{
        if (!state.showFaces) {{ b.el.style.display = "none"; continue; }}
        const s = projectPoint(b.pos, mvp, w, h);
        if (!s || s.z > 1.0) b.el.style.display = "none";
        else {{
          b.el.style.display = "";
          b.el.style.left = `${{Math.max(82, Math.min(w-82, s.x)).toFixed(1)}}px`;
          b.el.style.top = `${{Math.max(16, Math.min(h-16, s.y)).toFixed(1)}}px`;
        }}
      }}
      requestAnimationFrame(render);
    }}
    requestAnimationFrame(render);
  }})();
  </script>
</body>
</html>
"""


def main() -> None:
    parser = argparse.ArgumentParser(description="Build verified plywood CNC, preview, cut-order, and 3D model files.")
    parser.add_argument("spec", type=Path, help="Path to JSON project spec")
    parser.add_argument("--out-dir", type=Path, default=Path("/Users/iamkahvi/Downloads"), help="Output directory")
    args = parser.parse_args()

    spec = json.loads(args.spec.read_text(encoding="utf-8"))
    placed = verify_spec(spec)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    slug = spec["slug"]

    cuts_path = args.out_dir / f"{slug}-cuts.svg"
    preview_path = args.out_dir / f"{slug}-preview.svg"
    plan_path = args.out_dir / f"{slug}.html"
    model_path = args.out_dir / f"{slug}-3d.html"

    cuts_path.write_text(build_cuts_svg(spec, placed), encoding="utf-8")
    preview_path.write_text(build_preview_svg(spec, placed), encoding="utf-8")
    plan_path.write_text(build_cut_plan_html(spec), encoding="utf-8")
    model_path.write_text(build_3d_html(spec), encoding="utf-8")

    print(f"Verified {len(placed)} parts (CNC, table saw strips, 3D geometry, and ASD-STE100 copy).")
    for p in (cuts_path, preview_path, plan_path, model_path):
        print(f"  {p}")


if __name__ == "__main__":
    main()
