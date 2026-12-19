"""Version-agnostic PNG map & battle-overlay renderer for LLM visual inspection.

Renders clean, high-contrast tactical maps using Pillow (PIL):
  1. Static map reconnaissance (`render_map_png`):
     - Distinct path colors with directional arrows, 25%/50%/75% progress ticks,
       Start (S1/S2) and Exit (E) badges, shared-road highlights, and large slot IDs.
  2. Post-mortem battle overlay (`render_battle_overlay_png`):
     - Built towers colored by family (Archer/Barrack/Mage/Artillery) with level badges,
       semi-transparent range circles exposing crossfire & blind spots, and leak path alerts.

Also provides structured text reading guides paired with each PNG so multimodal LLMs
combine spatial intuition from the image with exact slot_id / progress_pct anchors.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

from .catalog.base import tower_family
from .observation import level_mode_name

# High-contrast dark tactical theme
BG_COLOR = (22, 26, 35, 255)
PANEL_COLOR = (30, 36, 48, 255)
GRID_COLOR = (36, 43, 56, 255)
ROAD_BASE_COLOR = (46, 54, 68, 255)
SHARED_GLOW_COLOR = (232, 121, 249, 130)
BLIND_GLOW_COLOR = (239, 68, 68, 125)

PATH_PALETTE: list[tuple[int, int, int]] = [
    (56, 189, 248),   # P1: sky blue
    (251, 146, 60),   # P2: amber orange
    (74, 222, 128),   # P3: emerald green
    (232, 121, 249),  # P4: fuchsia
    (250, 204, 21),   # P5: yellow
    (248, 113, 113),  # P6: coral red
]
PATH_COLOR_NAMES: list[str] = ["SkyBlue", "Orange", "Green", "Fuchsia", "Yellow", "Coral"]

TOWER_FAMILY_STYLES: dict[str, tuple[str, tuple[int, int, int]]] = {
    "archer": ("A", (34, 197, 94)),     # Green
    "barrack": ("B", (59, 130, 246)),   # Blue
    "mage": ("M", (168, 85, 247)),      # Purple
    "artillery": ("T", (249, 115, 22)),  # Orange-red
}


def _load_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = (
        [
            "C:/Windows/Fonts/segoeuib.ttf",
            "C:/Windows/Fonts/arialbd.ttf",
            "C:/Windows/Fonts/calibrib.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        ]
        if bold
        else [
            "C:/Windows/Fonts/segoeui.ttf",
            "C:/Windows/Fonts/arial.ttf",
            "C:/Windows/Fonts/calibri.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        ]
    )
    for path in candidates:
        if Path(path).is_file():
            try:
                return ImageFont.truetype(path, size=size)
            except Exception:
                pass
    return ImageFont.load_default()


def _path_color(pid: int) -> tuple[int, int, int]:
    return PATH_PALETTE[(max(1, pid) - 1) % len(PATH_PALETTE)]


def _path_color_name(pid: int) -> str:
    return PATH_COLOR_NAMES[(max(1, pid) - 1) % len(PATH_COLOR_NAMES)]


def _tower_family(tower: dict[str, Any]) -> str:
    """Canonical family (archer|barrack|mage|artillery) for overlay styles.

    Delegates to the shared classifier so KR1 and KR3 tower types
    (rock_thrower/druid/entwood, arcane/silver, blade/forest,
    wild_magus/high_elven, faerie_dragon/pixie, ...) never fall through.
    """
    return tower_family(tower)


def _draw_centered_pill(
    draw: ImageDraw.ImageDraw,
    cx: float,
    cy: float,
    text: str,
    font: Any,
    *,
    fill: tuple[int, int, int, int],
    outline: tuple[int, int, int, int] | None = None,
    text_color: tuple[int, int, int, int] = (255, 255, 255, 255),
    pad_x: int = 5,
    pad_y: int = 2,
    radius: int = 4,
) -> None:
    bbox = draw.textbbox((0, 0), text, font=font)
    tw = bbox[2] - bbox[0]
    th = bbox[3] - bbox[1]
    x0 = int(round(cx - tw / 2 - pad_x))
    y0 = int(round(cy - th / 2 - pad_y))
    x1 = int(round(cx + tw / 2 + pad_x))
    y1 = int(round(cy + th / 2 + pad_y))
    draw.rounded_rectangle([x0, y0, x1, y1], radius=radius, fill=fill, outline=outline, width=1)
    draw.text((cx - tw / 2 - bbox[0], cy - th / 2 - bbox[1]), text, font=font, fill=text_color)


def _draw_arrow(
    draw: ImageDraw.ImageDraw,
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    color: tuple[int, int, int, int],
    size: float = 9.0,
) -> None:
    dx, dy = x1 - x0, y1 - y0
    length = math.hypot(dx, dy)
    if length < 1e-3:
        return
    ux, uy = dx / length, dy / length
    px, py = -uy, ux
    tip = (x1, y1)
    left = (x1 - ux * size + px * size * 0.55, y1 - uy * size + py * size * 0.55)
    right = (x1 - ux * size - px * size * 0.55, y1 - uy * size - py * size * 0.55)
    draw.polygon([tip, left, right], fill=color, outline=(15, 20, 28, 255))


def _draw_dashed_line(
    draw: ImageDraw.ImageDraw,
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    color: tuple[int, int, int, int],
    dash: float = 6.0,
    gap: float = 4.0,
    width: int = 2,
) -> None:
    dx, dy = x1 - x0, y1 - y0
    dist = math.hypot(dx, dy)
    if dist < 1e-3:
        return
    ux, uy = dx / dist, dy / dist
    pos = 0.0
    while pos < dist:
        end = min(dist, pos + dash)
        draw.line(
            [(x0 + ux * pos, y0 + uy * pos), (x0 + ux * end, y0 + uy * end)],
            fill=color,
            width=width,
        )
        pos += dash + gap


def _compute_transform(
    paths_pts: dict[int, list[tuple[float, float, float]]],
    slots: dict[str, dict[str, Any]],
    *,
    width: int,
    height: int,
    top_bar: int,
    bottom_bar: int,
    margin: int = 46,
) -> tuple[float, float, float, float, float]:
    xs: list[float] = []
    ys: list[float] = []
    for pts in paths_pts.values():
        for x, y, _ in pts:
            xs.append(x)
            ys.append(y)
    for sl in slots.values():
        xs.append(float(sl["x"]))
        ys.append(float(sl["y"]))

    if not xs or not ys:
        return 0.0, 0.0, 1.0, float(margin), float(top_bar + margin)

    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)
    span_x = max(1.0, max_x - min_x)
    span_y = max(1.0, max_y - min_y)

    usable_w = max(100, width - 2 * margin)
    usable_h = max(100, height - top_bar - bottom_bar - 2 * margin)
    scale = min(usable_w / span_x, usable_h / span_y)

    drawn_w = span_x * scale
    drawn_h = span_y * scale
    offset_x = (width - drawn_w) * 0.5
    offset_y = top_bar + (height - top_bar - bottom_bar - drawn_h) * 0.5
    return min_x, max_y, scale, offset_x, offset_y


def _render_tactical_png(
    analyzer: Any,
    out_path: str | Path,
    *,
    towers_by_slot: dict[str, dict[str, Any]] | None = None,
    defense_coverage: dict[str, Any] | None = None,
    leak_breakdown: dict[str, Any] | None = None,
    barrack_telemetry: dict[str, Any] | None = None,
    hero_telemetry: dict[str, Any] | None = None,
    title_extra: str = "",
    width: int = 960,
    height: int = 580,
) -> Path:
    """Core renderer shared by static map view and post-mortem battle overlay."""
    out_file = Path(out_path)
    out_file.parent.mkdir(parents=True, exist_ok=True)

    summary = analyzer.build_summary()
    top_bar = 38
    bottom_bar = 54

    paths_pts: dict[int, list[tuple[float, float, float]]] = {
        pid: analyzer.paths[pid].sample_points() for pid in sorted(analyzer.paths.keys())
    }
    min_x, max_y, scale, off_x, off_y = _compute_transform(
        paths_pts, analyzer.slots, width=width, height=height, top_bar=top_bar, bottom_bar=bottom_bar
    )

    def to_px(x: float, y: float) -> tuple[float, float]:
        # World Y increases upward -> flip Y to match on-screen orientation
        return off_x + (x - min_x) * scale, off_y + (max_y - y) * scale

    img = Image.new("RGBA", (width, height), BG_COLOR)
    overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    odraw = ImageDraw.Draw(overlay)

    font_title = _load_font(16, bold=True)
    font_badge = _load_font(12, bold=True)
    font_small = _load_font(10, bold=True)
    font_legend = _load_font(12, bold=False)

    # Subtle background grid
    for gx in range(40, width, 60):
        draw.line([(gx, top_bar), (gx, height - bottom_bar)], fill=GRID_COLOR, width=1)
    for gy in range(top_bar + 40, height - bottom_bar, 60):
        draw.line([(0, gy), (width, gy)], fill=GRID_COLOR, width=1)

    # 1. Semi-transparent tower range circles (battle overlay mode)
    if towers_by_slot:
        for sid, tower in towers_by_slot.items():
            sl = analyzer.slots.get(sid)
            if not sl:
                continue
            fam = _tower_family(tower)
            _, fam_rgb = TOWER_FAMILY_STYLES[fam]
            cx = float(sl["x"]) + float(sl.get("range_offset_x", 0.0))
            cy = float(sl["y"]) + float(sl.get("range_offset_y", 12.0))
            raw_range = tower.get("range")
            if raw_range and float(raw_range) > 20:
                world_r = float(raw_range)
            else:
                lvl = int(tower.get("level", 1))
                world_r = float(analyzer.long_range if lvl >= 2 else analyzer.standard_range)
            px, py = to_px(cx, cy)
            pr = world_r * scale
            odraw.ellipse(
                [px - pr, py - pr, px + pr, py + pr],
                fill=(fam_rgb[0], fam_rgb[1], fam_rgb[2], 34),
                outline=(fam_rgb[0], fam_rgb[1], fam_rgb[2], 120),
                width=2,
            )

    # 2. Road base & blind-spot / shared-segment glow
    for pid, pts in paths_pts.items():
        if len(pts) < 2:
            continue
        poly = [to_px(x, y) for x, y, _ in pts]
        draw.line(poly, fill=ROAD_BASE_COLOR, width=16, joint="curve")

    # Highlight shared segments with a soft purple glow
    for seg in summary.get("shared_segments", []):
        pa = int(seg["path_a"])
        a0, a1 = float(seg["range_a"][0]), float(seg["range_a"][1])
        pts = paths_pts.get(pa, [])
        seg_pts = [to_px(x, y) for x, y, pct in pts if a0 <= pct <= a1]
        if len(seg_pts) >= 2:
            odraw.line(seg_pts, fill=SHARED_GLOW_COLOR, width=20, joint="curve")

    # Highlight defense blind spots in battle overlay mode
    if defense_coverage:
        for pid_raw, spots in defense_coverage.get("blind_spots", {}).items():
            pid = int(pid_raw)
            pts = paths_pts.get(pid, [])
            for sp in spots:
                try:
                    p0_s, p1_s = sp.replace("%", "").split("-")
                    p0, p1 = float(p0_s), float(p1_s)
                except Exception:
                    continue
                b_pts = [to_px(x, y) for x, y, pct in pts if p0 <= pct <= p1]
                if len(b_pts) >= 2:
                    odraw.line(b_pts, fill=BLIND_GLOW_COLOR, width=22, joint="curve")

    img = Image.alpha_composite(img, overlay)
    draw = ImageDraw.Draw(img)

    # 3. Colored paths + direction arrows + 25/50/75% ticks
    pids = sorted(paths_pts.keys())
    for idx, pid in enumerate(pids):
        pts = paths_pts[pid]
        if len(pts) < 2:
            continue
        rgb = _path_color(pid)
        rgba = (rgb[0], rgb[1], rgb[2], 255)
        # Slight perpendicular offset if multiple paths exist so overlapping paths remain distinct
        offset_px = (idx - (len(pids) - 1) * 0.5) * 3.0 if len(pids) > 1 else 0.0
        poly: list[tuple[float, float]] = []
        for k, (x, y, _) in enumerate(pts):
            px, py = to_px(x, y)
            if offset_px != 0.0:
                nx, ny = to_px(pts[min(k + 1, len(pts) - 1)][0], pts[min(k + 1, len(pts) - 1)][1])
                bx, by = to_px(pts[max(k - 1, 0)][0], pts[max(k - 1, 0)][1])
                tx, ty = nx - bx, ny - by
                tl = math.hypot(tx, ty)
                if tl > 1e-3:
                    px += (-ty / tl) * offset_px
                    py += (tx / tl) * offset_px
            poly.append((px, py))

        draw.line(poly, fill=rgba, width=5, joint="curve")

        # Directional arrows at 15%, 35%, 55%, 75%, 90%
        for target_pct in (15.0, 35.0, 55.0, 75.0, 90.0):
            best_i = min(range(len(pts)), key=lambda i: abs(pts[i][2] - target_pct))
            if best_i + 1 < len(poly):
                _draw_arrow(draw, poly[best_i][0], poly[best_i][1], poly[best_i + 1][0], poly[best_i + 1][1], rgba, size=10.0)

        # Progress ticks at 25%, 50%, 75%
        for tick_pct in (25.0, 50.0, 75.0):
            best_i = min(range(len(pts)), key=lambda i: abs(pts[i][2] - tick_pct))
            tx, ty = poly[best_i]
            draw.ellipse([tx - 3.5, ty - 3.5, tx + 3.5, ty + 3.5], fill=(255, 255, 255, 255), outline=rgba, width=2)
            label_y = ty - 14 if idx % 2 == 0 else ty + 14
            _draw_centered_pill(
                draw,
                tx,
                label_y,
                f"P{pid}:{int(tick_pct)}%",
                font_small,
                fill=(20, 24, 34, 220),
                outline=rgba,
                text_color=rgba,
                pad_x=3,
                pad_y=1,
                radius=3,
            )

    # 4. Start (S1/S2) and Exit (E) badges + leak alerts
    leak_by_path: dict[int, int] = {}
    if leak_breakdown:
        for k, v in leak_breakdown.get("by_path", {}).items():
            leak_by_path[int(k)] = int(v)

    start_groups: list[tuple[float, float, list[int]]] = []
    exit_groups: list[tuple[float, float, list[int]]] = []
    for pid in pids:
        pts = paths_pts[pid]
        if not pts:
            continue
        sx, sy = to_px(pts[0][0], pts[0][1])
        s_merged = False
        for gx, gy, gpids in start_groups:
            if math.hypot(sx - gx, sy - gy) <= 28.0:
                gpids.append(pid)
                s_merged = True
                break
        if not s_merged:
            start_groups.append((sx, sy, [pid]))

        ex, ey = to_px(pts[-1][0], pts[-1][1])
        merged = False
        for gx, gy, gpids in exit_groups:
            if math.hypot(ex - gx, ey - gy) <= 28.0:
                gpids.append(pid)
                merged = True
                break
        if not merged:
            exit_groups.append((ex, ey, [pid]))

    for sx, sy, gpids in start_groups:
        s_label = "S" + "/".join(str(p) for p in gpids)
        rgb = _path_color(gpids[0]) if len(gpids) == 1 else (255, 255, 255)
        _draw_centered_pill(
            draw,
            sx,
            sy,
            s_label,
            font_badge,
            fill=(220, 38, 38, 255),
            outline=(rgb[0], rgb[1], rgb[2], 255),
            text_color=(255, 255, 255, 255),
            pad_x=6,
            pad_y=3,
            radius=6,
        )

    for ex, ey, gpids in exit_groups:
        e_label = "EXIT" if len(gpids) == len(pids) else "E" + "/".join(str(p) for p in gpids)
        _draw_centered_pill(
            draw,
            ex,
            ey,
            e_label,
            font_badge,
            fill=(22, 163, 74, 255),
            outline=(255, 255, 255, 255),
            text_color=(255, 255, 255, 255),
            pad_x=6,
            pad_y=3,
            radius=6,
        )
        # Leak alert badge next to exit if any path here leaked
        leak_parts = [f"P{p}:-{leak_by_path[p]}" for p in gpids if leak_by_path.get(p, 0) > 0]
        if leak_parts:
            _draw_centered_pill(
                draw,
                ex,
                ey - 24,
                "LEAK " + " ".join(leak_parts),
                font_small,
                fill=(185, 28, 28, 245),
                outline=(254, 202, 202, 255),
                text_color=(255, 255, 255, 255),
                pad_x=5,
                pad_y=2,
                radius=4,
            )

    # 5. Build slots / built towers
    top_kz_ids = {k["slot_id"] for k in summary.get("top_kill_zone_slots", [])[:3]}
    slot_ids = sorted(analyzer.slots.keys(), key=lambda s: (0, int(s)) if s.isdigit() else (1, s))

    for sid in slot_ids:
        sl = analyzer.slots[sid]
        sx, sy = to_px(float(sl["x"]), float(sl["y"]))
        blocked = bool(sl.get("blocked", False))

        if towers_by_slot is not None:
            tower = towers_by_slot.get(sid)
            if tower:
                fam = _tower_family(tower)
                letter, rgb = TOWER_FAMILY_STYLES[fam]
                lvl = int(tower.get("level", 1))
                r = 15
                # Red warning ring if barrack was frequently wiped out
                b_stat = (barrack_telemetry or {}).get(sid)
                if b_stat and float(b_stat.get("wiped_out_pct", 0.0)) >= 20.0:
                    draw.ellipse([sx - r - 4, sy - r - 4, sx + r + 4, sy + r + 4], outline=(239, 68, 68, 255), width=3)
                draw.ellipse(
                    [sx - r, sy - r, sx + r, sy + r],
                    fill=(rgb[0], rgb[1], rgb[2], 245),
                    outline=(255, 255, 255, 255),
                    width=2,
                )
                txt = f"{letter}{lvl}"
                bbox = draw.textbbox((0, 0), txt, font=font_badge)
                draw.text(
                    (sx - (bbox[2] - bbox[0]) / 2 - bbox[0], sy - (bbox[3] - bbox[1]) / 2 - bbox[1]),
                    txt,
                    font=font_badge,
                    fill=(255, 255, 255, 255),
                )
                _draw_centered_pill(
                    draw,
                    sx,
                    sy + r + 10,
                    f"s{sid}",
                    font_small,
                    fill=(15, 20, 28, 230),
                    outline=(rgb[0], rgb[1], rgb[2], 220),
                    text_color=(241, 245, 249, 255),
                    pad_x=4,
                    pad_y=1,
                    radius=3,
                )
            else:
                r = 10
                draw.ellipse(
                    [sx - r, sy - r, sx + r, sy + r],
                    fill=(30, 36, 48, 210),
                    outline=(100, 116, 139, 220),
                    width=2,
                )
                _draw_centered_pill(
                    draw,
                    sx,
                    sy + r + 9,
                    f"s{sid}",
                    font_small,
                    fill=(22, 26, 35, 200),
                    outline=(71, 85, 105, 180),
                    text_color=(148, 163, 184, 255),
                    pad_x=3,
                    pad_y=1,
                    radius=3,
                )
        else:
            # Static map reconnaissance mode: put slot ID directly inside the circle to avoid overlaps
            is_kz = sid in top_kz_ids
            r = 16 if is_kz else 14
            if is_kz:
                draw.ellipse([sx - r - 4, sy - r - 4, sx + r + 4, sy + r + 4], outline=(250, 204, 21, 240), width=2)
            fill_c = (42, 52, 68, 245) if not blocked else (127, 29, 29, 245)
            out_c = (250, 204, 21, 255) if is_kz else (226, 232, 240, 255)
            draw.ellipse([sx - r, sy - r, sx + r, sy + r], fill=fill_c, outline=out_c, width=2)
            txt = f"s{sid}"
            bbox = draw.textbbox((0, 0), txt, font=font_small)
            draw.text(
                (sx - (bbox[2] - bbox[0]) / 2 - bbox[0], sy - (bbox[3] - bbox[1]) / 2 - bbox[1]),
                txt,
                font=font_small,
                fill=(250, 204, 21, 255) if is_kz else (248, 250, 252, 255),
            )

    # 5b. Draw barrack rally point dashed lines & flags (post-mortem overlay mode)
    if towers_by_slot:
        for sid, tower in towers_by_slot.items():
            rally = tower.get("rally")
            if not rally or sid not in analyzer.slots:
                continue
            sl = analyzer.slots[sid]
            sx, sy = to_px(float(sl["x"]), float(sl["y"]))
            rpid = int(rally.get("path_id", 1))
            rpct = float(rally.get("progress_pct", 50.0))
            try:
                wx, wy = analyzer.progress_to_world(rpid, rpct)
            except Exception:
                continue
            rx, ry = to_px(wx, wy)
            _draw_dashed_line(draw, sx, sy, rx, ry, (125, 211, 252, 235), dash=5.0, gap=4.0, width=2)
            # Diamond rally marker
            d = 6
            draw.polygon(
                [(rx, ry - d), (rx + d, ry), (rx, ry + d), (rx - d, ry)],
                fill=(250, 204, 21, 255),
                outline=(15, 20, 28, 255),
            )
            _draw_centered_pill(
                draw,
                rx,
                ry - 15,
                f"R:P{rpid}@{rpct:.0f}%",
                font_small,
                fill=(15, 23, 42, 235),
                outline=(250, 204, 21, 255),
                text_color=(250, 204, 21, 255),
                pad_x=3,
                pad_y=1,
                radius=3,
            )

    # 5c. Hero final position marker (teal badge)
    if hero_telemetry and hero_telemetry.get("final_pos"):
        hpos = hero_telemetry["final_pos"]
        hpid = int(hpos.get("path_id", 1))
        hpct = float(hpos.get("progress_pct", 50.0))
        try:
            hwx, hwy = analyzer.progress_to_world(hpid, hpct)
            hx, hy = to_px(hwx, hwy)
            hr = 13
            draw.ellipse(
                [hx - hr, hy - hr, hx + hr, hy + hr],
                fill=(20, 184, 166, 245),
                outline=(255, 255, 255, 255),
                width=2,
            )
            hlv = int(hero_telemetry.get("end_level", 1))
            htxt = f"H{hlv}"
            bbox = draw.textbbox((0, 0), htxt, font=font_small)
            draw.text(
                (hx - (bbox[2] - bbox[0]) / 2, hy - (bbox[3] - bbox[1]) / 2 - 1),
                htxt,
                font=font_small,
                fill=(255, 255, 255, 255),
            )
            hname = str(hero_telemetry.get("template", "hero")).replace("hero_", "")
            _draw_centered_pill(
                draw,
                hx,
                hy + hr + 9,
                f"{hname}:P{hpid}@{hpct:.0f}%",
                font_small,
                fill=(15, 23, 42, 235),
                outline=(45, 212, 191, 255),
                text_color=(94, 234, 212, 255),
                pad_x=3,
                pad_y=1,
                radius=3,
            )
        except Exception:
            pass

    # 6. Top title bar
    draw.rectangle([0, 0, width, top_bar], fill=PANEL_COLOR)
    mode_tag = "POST-MORTEM BATTLE OVERLAY" if towers_by_slot is not None else "STATIC MAP TOPOLOGY"
    mode_label = summary.get("level_mode_name") or level_mode_name(summary.get("level_mode", 1))
    title = (
        f"L{int(summary.get('level_idx', 0)):02d} {mode_label}: {summary.get('level_name', '')}"
        f"  |  {mode_tag}"
    )
    if title_extra:
        title += f"  |  {title_extra}"
    title_font = font_title
    for size in (16, 13, 11):
        title_font = _load_font(size, bold=True)
        tb = draw.textbbox((0, 0), title, font=title_font)
        if tb[2] - tb[0] <= width - 32:
            break
    draw.text((16, 9), title, font=title_font, fill=(248, 250, 252, 255))

    # 7. Bottom legend bar
    draw.rectangle([0, height - bottom_bar, width, height], fill=PANEL_COLOR)
    lx = 16
    ly1 = height - bottom_bar + 8
    ly2 = height - bottom_bar + 30

    # Row 1: Paths
    for pid in pids:
        rgb = _path_color(pid)
        draw.rectangle([lx, ly1 + 3, lx + 14, ly1 + 13], fill=(rgb[0], rgb[1], rgb[2], 255))
        lbl = f"Path {pid}"
        draw.text((lx + 18, ly1), lbl, font=font_legend, fill=(226, 232, 240, 255))
        lx += 78
    draw.rectangle([lx, ly1 + 3, lx + 14, ly1 + 13], fill=(232, 121, 249, 200))
    draw.text((lx + 18, ly1), "Shared Road", font=font_legend, fill=(226, 232, 240, 255))
    lx += 116
    draw.text((lx, ly1), "S#=Spawn   EXIT=Goal   Arrows=Flow   P#:25/50/75%=Progress", font=font_legend, fill=(148, 163, 184, 255))

    # Row 2: Slots / Towers
    lx2 = 16
    if towers_by_slot is not None:
        for fam, (letter, rgb) in TOWER_FAMILY_STYLES.items():
            draw.ellipse([lx2, ly2 + 1, lx2 + 14, ly2 + 15], fill=(rgb[0], rgb[1], rgb[2], 255), outline=(255, 255, 255, 255))
            name = {"archer": "Archer(A)", "barrack": "Barrack(B)", "mage": "Mage(M)", "artillery": "Arty(T)"}[fam]
            draw.text((lx2 + 18, ly2), name, font=font_legend, fill=(226, 232, 240, 255))
            lx2 += 108
        draw.rectangle([lx2, ly2 + 3, lx2 + 14, ly2 + 13], fill=(239, 68, 68, 200))
        draw.text((lx2 + 18, ly2), "Red=Blind   Diamond=Rally   Teal(H#)=Hero   Circles=Range", font=font_legend, fill=(148, 163, 184, 255))
    else:
        draw.ellipse([lx2, ly2 + 1, lx2 + 14, ly2 + 15], fill=(71, 85, 105, 255), outline=(250, 204, 21, 255), width=2)
        draw.text((lx2 + 18, ly2), "Gold Ring (sXX*)=Top Kill Zone", font=font_legend, fill=(250, 204, 21, 255))
        lx2 += 225
        draw.ellipse([lx2, ly2 + 1, lx2 + 14, ly2 + 15], fill=(71, 85, 105, 255), outline=(226, 232, 240, 255))
        draw.text((lx2 + 18, ly2), "Standard Build Slot (sXX)", font=font_legend, fill=(226, 232, 240, 255))

    img.convert("RGB").save(out_file, format="PNG")
    return out_file


def render_map_png(analyzer: Any, out_path: str | Path) -> Path:
    """Render static map reconnaissance PNG (paths, arrows, progress ticks, build slots)."""
    return _render_tactical_png(analyzer, out_path, towers_by_slot=None)


def render_battle_overlay_png(
    analyzer: Any,
    out_path: str | Path,
    *,
    towers_by_slot: dict[str, dict[str, Any]],
    defense_coverage: dict[str, Any] | None = None,
    leak_breakdown: dict[str, Any] | None = None,
    barrack_telemetry: dict[str, Any] | None = None,
    hero_telemetry: dict[str, Any] | None = None,
    title_extra: str = "",
) -> Path:
    """Render post-mortem battle overlay PNG (towers, ranges, blind spots, leak badges, hero)."""
    return _render_tactical_png(
        analyzer,
        out_path,
        towers_by_slot=towers_by_slot,
        defense_coverage=defense_coverage,
        leak_breakdown=leak_breakdown,
        barrack_telemetry=barrack_telemetry,
        hero_telemetry=hero_telemetry,
        title_extra=title_extra,
    )


def _guide_slot_dist_list(items: list[dict[str, Any]], max_items: int = 4) -> str:
    """Compact ``s12@88`` style list for the static map reading guide."""
    if not items:
        return "-"
    parts: list[str] = []
    for item in items[:max_items]:
        sid = item.get("slot_id", "?")
        try:
            parts.append(f"s{sid}@{float(item.get('distance_px', 0.0)):.0f}")
        except (TypeError, ValueError):
            parts.append(f"s{sid}")
    if len(items) > max_items:
        parts.append(f"+{len(items) - max_items}")
    return ",".join(parts)


def _render_map_geometry_sections(summary: dict[str, Any]) -> list[str]:
    """Render the P1 geometry fields in a compact, bounded-length form."""
    lines: list[str] = []

    equivalences = summary.get("shared_path_equivalences")
    if equivalences is not None:
        lines.append("Shared Path Equivalences (points <=25px apart; exact samples in JSON):")
        if equivalences:
            for seg in equivalences:
                label = seg.get("label")
                if not label:
                    ra = seg.get("range_a", [0, 0])
                    rb = seg.get("range_b", [0, 0])
                    label = (
                        f"P{seg.get('path_a', '?')}@{float(ra[0]):.0f}-{float(ra[1]):.0f}% ≈ "
                        f"P{seg.get('path_b', '?')}@{float(rb[0]):.0f}-{float(rb[1]):.0f}%"
                    )
                lines.append(f"  - {label}")
        else:
            lines.append("  - (none)")

    matrix = summary.get("slot_coverage_matrix")
    if matrix is not None:
        lines.append(
            "Slot Coverage Matrix (C=slot center, R=default rally/nearest path point; "
            "ids@distance px; 160=standard, +180=long-only slots; first 4/list, full in JSON):"
        )
        if matrix:
            for row in matrix:
                sid = row.get("slot_id", "?")
                center = row.get("center") or {}
                rally = row.get("rally") or {}
                c_std = center.get("covered_std_160") or []
                c_long = center.get("covered_long_180") or []
                c_std_ids = {str(it.get("slot_id")) for it in c_std}
                c_add = [it for it in c_long if str(it.get("slot_id")) not in c_std_ids]
                r_std = rally.get("covered_std_160") or []
                r_long = rally.get("covered_long_180") or []
                r_std_ids = {str(it.get("slot_id")) for it in r_std}
                r_add = [it for it in r_long if str(it.get("slot_id")) not in r_std_ids]
                try:
                    rpct = float(rally.get("progress_pct", 0.0))
                except (TypeError, ValueError):
                    rpct = 0.0
                lines.append(
                    f"  - s{sid} C160:[{_guide_slot_dist_list(c_std)}] "
                    f"+180:[{_guide_slot_dist_list(c_add)}] | "
                    f"R@P{rally.get('path_id', '?')}@{rpct:.0f}% 160:[{_guide_slot_dist_list(r_std)}] "
                    f"+180:[{_guide_slot_dist_list(r_add)}]"
                )
        else:
            lines.append("  - (none)")

    density = summary.get("segment_slot_density")
    if density is not None:
        lines.append(
            "Segment Slot Density (std160 slots per 10% road bucket; *=HIGH overlap >=4; [slot ids]):"
        )
        if density:
            grouped: dict[Any, list[dict[str, Any]]] = {}
            for row in density:
                grouped.setdefault(row.get("path_id"), []).append(row)
            for pid in sorted(grouped, key=lambda x: (int(x) if str(x).isdigit() else 999, str(x))):
                rows = sorted(grouped[pid], key=lambda r: float(r.get("start_pct", 0.0)))
                bucket_parts: list[str] = []
                for row in rows:
                    ids = row.get("slot_ids") or []
                    cnt = int(row.get("slot_count", len(ids)) or 0)
                    mark = "*" if row.get("density") == "HIGH" or row.get("high_overlap") or cnt >= 4 else ""
                    id_str = ",".join(f"s{x}" for x in ids) if ids else "-"
                    start = int(float(row.get("start_pct", 0.0)))
                    end = int(float(row.get("end_pct", 0.0)))
                    bucket_parts.append(f"{start}-{end}:{cnt}{mark}[{id_str}]")
                lines.append(f"  - P{pid}: " + " ".join(bucket_parts))
        else:
            lines.append("  - (none)")
    return lines


def render_map_reading_guide(summary: dict[str, Any], image_path: str | Path) -> str:
    """Structured text reading guide paired with `map_LXX.png` for LLM inspection."""
    paths = summary.get("paths", [])
    color_map = ", ".join(
        f"Path {p['path_id']}={_path_color_name(int(p['path_id']))} ({p['length_px']:.0f}px)"
        for p in paths
    )
    top_kz = ", ".join(
        f"s{k['slot_id']}(score={k['score']},paths={k['paths_covered']})"
        for k in summary.get("top_kill_zone_slots", [])
    )
    level_mode = summary.get("level_mode", 1)
    try:
        level_mode = int(level_mode)
    except (TypeError, ValueError):
        level_mode = 1
    mode_name = summary.get("level_mode_name") or level_mode_name(level_mode)
    locked_hero = bool(summary.get("locked_hero", False))
    locked_towers = summary.get("locked_towers") or []
    prebuilt = summary.get("prebuilt_towers") or []
    max_up_lv = summary.get("max_upgrade_level", 5)
    pb_brief = ", ".join(
        f"s{pb.get('slot_id')}={pb.get('template_name')}(L{pb.get('level', 1)})"
        for pb in prebuilt
    ) or "[]"
    lines = [
        f"Map Image: {image_path}",
        f"*** MODE & RULES: {mode_name} (mode={level_mode}) | initial_lives={summary.get('initial_lives', '?')} | "
        f"wave_total={summary.get('wave_total', '?')} | max_upgrade_level={max_up_lv} | "
        f"locked_hero={locked_hero} ***",
    ]
    if locked_towers or prebuilt or level_mode != 1:
        lines.append(f"  - locked_towers: {locked_towers}")
        lines.append(f"  - prebuilt_towers: {pb_brief}")
    lines.extend([
        "How to read this PNG:",
        f"  - Roads: {color_map}; solid triangles show enemy travel direction (S# -> EXIT).",
        "  - Purple road glow = shared/merged road where multiple paths overlap.",
        "  - White dots on roads mark 25% / 50% / 75% progress_pct (matches API progress_pct).",
        "  - Circles = build slots (`sXX`); Gold ring (`sXX*`) = Top 3 Kill Zones.",
        f"  - Note: Barrack rally radius is {summary.get('barrack_rally_range', 145):.0f}px (use `coverage_rally` in JSON to avoid OUT_OF_RANGE).",
        f"  - Level Limits: max_upgrade_level={max_up_lv}, locked_towers={locked_towers}, locked_hero={locked_hero}",
    ])
    if prebuilt:
        pb_parts = []
        for pb in prebuilt:
            opts = [
                f"{o.get('result_template', o.get('action_arg'))}({o.get('price', 0)}g)"
                for o in (pb.get("upgrade_options") or [])
            ]
            pb_parts.append(
                f"s{pb['slot_id']}={pb.get('template_name')}(type={pb.get('tower_type')}, lv={pb.get('level', 1)}, "
                f"sellable={pb.get('can_be_sold', False)}, upgrades={opts})"
            )
        lines.append("  - Pre-built / Special Towers: " + "; ".join(pb_parts))
    lines.extend([
        "Road Flow & Slot Order (exact ID anchors):",
        summary.get("flow_summary", ""),
        f"Top Kill Zones: {top_kz}",
    ])
    lines.extend(_render_map_geometry_sections(summary))
    return "\n".join(lines)


def render_battle_reading_guide(
    image_path: str | Path,
    *,
    defense_coverage: dict[str, Any] | None = None,
    leak_breakdown: dict[str, Any] | None = None,
) -> str:
    """Concise text guide paired with `battle_overlay.png` in RunReport."""
    lines = [
        f"- **Battle Map PNG**: `{image_path}` (inspect visually with `read_file`)",
        "  - Legend: Colored circles = built towers (`A`=Archer/Green, `B`=Barrack/Blue, `M`=Mage/Purple, `T`=Artillery/Orange + level), translucent rings = attack range, yellow diamond + dashed line = barrack rally point (`R:P#@#%`), gray dots = empty slots, red road glow = 0-tower blind spots, red EXIT badge = leaked paths.",
    ]
    if defense_coverage:
        blinds = defense_coverage.get("blind_spots", {})
        if blinds:
            lines.append(f"  - Blind Spots (red road glow): {blinds}")
    if leak_breakdown and leak_breakdown.get("by_path"):
        lines.append(f"  - Lives Lost by Path: {leak_breakdown['by_path']}")
    return "\n".join(lines)
