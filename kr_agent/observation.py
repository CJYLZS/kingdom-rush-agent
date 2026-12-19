"""Version-agnostic Observation Abstraction Layer.

Pure Python geometry & aggregation engine that transforms RawStaticMap and
RawBattleState (from any GameAdapter) into compact, LLM-friendly structured
observations:
  - 0% ~ 100% arc-length normalized path coordinate system
  - Precomputed slot coverage intervals, neighbor graph, and kill-zone scores
  - Clustered enemy summaries + high-threat highlights (Boss, Flying, >70%)
  - Next-wave preview enriched with resistance/trait tags
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

from .catalog.base import GameCatalog, tower_family


def _round1(val: float) -> float:
    return round(float(val), 1)


_LEVEL_MODE_NAMES: dict[int, str] = {
    1: "Campaign",
    2: "Heroic",
    3: "Iron",
    4: "Endless",
}


def level_mode_name(level_mode: int | str | None) -> str:
    """Human-readable name for a Kingdom Rush level mode (1..4)."""
    try:
        mode = int(level_mode) if level_mode is not None else 1
    except (TypeError, ValueError):
        mode = 1
    return _LEVEL_MODE_NAMES.get(mode, f"Mode{mode}")


def _inside_ellipse(px: float, py: float, cx: float, cy: float, radius: float, aspect: float) -> bool:
    if radius <= 0:
        return False
    dx = (px - cx) / radius
    dy = (py - cy) / (radius * aspect)
    return (dx * dx + dy * dy) <= 1.0


@dataclass
class NormalizedPath:
    """Arc-length normalized representation of a single game path."""

    path_id: int
    active: bool
    start_node: int  # 1-based inclusive
    end_node: int    # 1-based inclusive
    nodes: list[tuple[float, float]]  # full 1-based node list (index i-1)
    connected_to: int | None = None

    # Precomputed cumulative arc lengths for indices [start_node..end_node]
    _cum_dist: list[float] = field(default_factory=list, init=False)
    total_length: float = field(default=0.0, init=False)

    def __post_init__(self) -> None:
        if not self.nodes:
            self._cum_dist = [0.0]
            self.total_length = 0.0
            return
        s = max(1, min(self.start_node, len(self.nodes)))
        e = max(s, min(self.end_node, len(self.nodes)))
        self.start_node = s
        self.end_node = e

        cum = [0.0]
        acc = 0.0
        for idx in range(s, e):
            x0, y0 = self.nodes[idx - 1]
            x1, y1 = self.nodes[idx]
            acc += math.hypot(x1 - x0, y1 - y0)
            cum.append(acc)
        self._cum_dist = cum
        self.total_length = acc

    def node_to_progress(self, node_idx: int) -> float:
        """Convert 1-based game node_idx to normalized progress in [0.0, 100.0]."""
        if self.total_length <= 1e-6 or not self._cum_dist:
            return 0.0
        clamped = max(self.start_node, min(self.end_node, int(node_idx)))
        rel = clamped - self.start_node
        return (self._cum_dist[rel] / self.total_length) * 100.0

    def progress_to_world(self, progress_pct: float) -> tuple[float, float]:
        """Convert normalized progress [0.0, 100.0] to world (x, y) coordinates."""
        if not self.nodes:
            return (0.0, 0.0)
        pct = max(0.0, min(100.0, float(progress_pct)))
        target_d = (pct / 100.0) * self.total_length
        # Binary search in _cum_dist
        lo, hi = 0, len(self._cum_dist) - 1
        while lo < hi:
            mid = (lo + hi) // 2
            if self._cum_dist[mid] < target_d:
                lo = mid + 1
            else:
                hi = mid
        if lo == 0:
            return self.nodes[self.start_node - 1]
        d0 = self._cum_dist[lo - 1]
        d1 = self._cum_dist[lo]
        t = 0.0 if (d1 - d0) <= 1e-6 else (target_d - d0) / (d1 - d0)
        x0, y0 = self.nodes[self.start_node - 1 + lo - 1]
        x1, y1 = self.nodes[self.start_node - 1 + lo]
        return (x0 + (x1 - x0) * t, y0 + (y1 - y0) * t)

    def sample_points(self) -> list[tuple[float, float, float]]:
        """Return list of (x, y, progress_pct) for every node in [start_node..end_node]."""
        pts: list[tuple[float, float, float]] = []
        if not self.nodes or self.total_length <= 1e-6:
            return pts
        for rel, dist in enumerate(self._cum_dist):
            x, y = self.nodes[self.start_node - 1 + rel]
            pts.append((x, y, (dist / self.total_length) * 100.0))
        return pts


class StaticMapAnalyzer:
    """Processes RawStaticMap once per level into normalized paths and slot topology."""

    def __init__(
        self,
        raw_map: dict[str, Any],
        *,
        standard_range: float = 160.0,
        long_range: float = 220.0,
        neighbor_dist: float = 220.0,
    ) -> None:
        self.raw_map = raw_map
        self.game_version: str = raw_map.get("game_version", "unknown")
        self.level_idx: int = int(raw_map.get("level_idx", 0))
        self.level_name: str = str(raw_map.get("level_name", ""))
        self.level_mode: int = int(raw_map.get("level_mode", 1))
        self.level_difficulty: int = int(raw_map.get("level_difficulty", 2))
        self.range_aspect: float = float(raw_map.get("range_aspect", 0.7))
        self.rally_range: float = float(raw_map.get("barrack_rally_range", 145.0))
        self.max_upgrade_level: int = int(raw_map.get("max_upgrade_level", 5))
        self.locked_towers: list[str] = [str(x) for x in (raw_map.get("locked_towers") or [])]
        self.locked_hero: bool = bool(raw_map.get("locked_hero", False))
        self.prebuilt_towers: list[dict[str, Any]] = list(raw_map.get("prebuilt_towers") or [])
        self.upgrades: dict[str, int] = {
            str(k): int(v) for k, v in (raw_map.get("upgrades") or {}).items()
        }
        self.standard_range = standard_range
        self.long_range = long_range
        self.neighbor_dist = neighbor_dist

        self.paths: dict[int, NormalizedPath] = {}
        for p in raw_map.get("paths", []):
            np = NormalizedPath(
                path_id=int(p["id"]),
                active=bool(p.get("active", True)),
                start_node=int(p.get("start_node", 1)),
                end_node=int(p.get("end_node", len(p.get("nodes", [])))),
                nodes=[(float(pt[0]), float(pt[1])) for pt in p.get("nodes", [])],
                connected_to=p.get("connected_to"),
            )
            self.paths[np.path_id] = np

        self.slots: dict[str, dict[str, Any]] = {}
        for s in raw_map.get("slots", []):
            sid = str(s["slot_id"])
            self.slots[sid] = dict(s)

        self._summary_cache: dict[str, Any] | None = None

    def node_to_progress(self, path_id: int, node_idx: int) -> float:
        p = self.paths.get(int(path_id))
        if not p:
            return 0.0
        return p.node_to_progress(node_idx)

    def progress_to_world(self, path_id: int, progress_pct: float) -> tuple[float, float]:
        p = self.paths.get(int(path_id))
        if not p:
            raise ValueError(f"Unknown path_id: {path_id}")
        return p.progress_to_world(progress_pct)

    def world_to_nearest_progress(self, x: float, y: float) -> tuple[int, float, float]:
        """Project a world (x, y) point onto the nearest path node -> (path_id, progress_pct, dist)."""
        best_pid = 1
        best_pct = 0.0
        best_dist = float("inf")
        for pid, p in self.paths.items():
            for nx, ny, pct in p.sample_points():
                d = math.hypot(nx - x, ny - y)
                if d < best_dist:
                    best_dist = d
                    best_pid = pid
                    best_pct = pct
        return best_pid, _round1(best_pct), _round1(best_dist)

    def compute_coverage(self, cx: float, cy: float, radius: float) -> list[dict[str, Any]]:
        """Compute contiguous (path_id, start_pct, end_pct) intervals covered by an ellipse."""
        intervals: list[dict[str, Any]] = []
        for pid in sorted(self.paths.keys()):
            p = self.paths[pid]
            in_span = False
            span_start = 0.0
            last_pct = 0.0
            for nx, ny, pct in p.sample_points():
                inside = _inside_ellipse(nx, ny, cx, cy, radius, self.range_aspect)
                if inside and not in_span:
                    in_span = True
                    span_start = pct
                    last_pct = pct
                elif inside and in_span:
                    last_pct = pct
                elif not inside and in_span:
                    in_span = False
                    if last_pct - span_start >= 1.0:
                        intervals.append({
                            "path_id": pid,
                            "start_pct": _round1(span_start),
                            "end_pct": _round1(last_pct),
                        })
            if in_span and last_pct - span_start >= 1.0:
                intervals.append({
                    "path_id": pid,
                    "start_pct": _round1(span_start),
                    "end_pct": _round1(last_pct),
                })
        return intervals

    @staticmethod
    def _intervals_overlap(a: list[dict[str, Any]], b: list[dict[str, Any]]) -> bool:
        for ia in a:
            for ib in b:
                if ia["path_id"] == ib["path_id"]:
                    if min(ia["end_pct"], ib["end_pct"]) - max(ia["start_pct"], ib["start_pct"]) >= 2.0:
                        return True
        return False

    def compute_shared_segments(self, dist_threshold: float = 48.0) -> list[dict[str, Any]]:
        """Detect road segments where two paths physically overlap (shared start, mid, or merge)."""
        pids = sorted(self.paths.keys())
        if len(pids) < 2:
            return []

        sampled = {pid: self.paths[pid].sample_points() for pid in pids}
        segments: list[dict[str, Any]] = []

        for i in range(len(pids)):
            for j in range(i + 1, len(pids)):
                pa, pb = pids[i], pids[j]
                pts_a, pts_b = sampled[pa], sampled[pb]
                if not pts_a or not pts_b:
                    continue

                in_span = False
                a_start = a_end = 0.0
                b_pcts: list[float] = []

                for ax, ay, apct in pts_a:
                    best_d = float("inf")
                    best_bpct = 0.0
                    for bx, by, bpct in pts_b:
                        d = math.hypot(ax - bx, ay - by)
                        if d < best_d:
                            best_d = d
                            best_bpct = bpct
                    if best_d <= dist_threshold:
                        if not in_span:
                            in_span = True
                            a_start = apct
                            b_pcts = []
                        a_end = apct
                        b_pcts.append(best_bpct)
                    elif in_span:
                        in_span = False
                        if a_end - a_start >= 4.0 and b_pcts:
                            segments.append(self._make_shared_seg(pa, a_start, a_end, pb, min(b_pcts), max(b_pcts)))
                if in_span and a_end - a_start >= 4.0 and b_pcts:
                    segments.append(self._make_shared_seg(pa, a_start, a_end, pb, min(b_pcts), max(b_pcts)))
        return segments

    @staticmethod
    def _make_shared_seg(
        pa: int, a0: float, a1: float, pb: int, b0: float, b1: float
    ) -> dict[str, Any]:
        if a0 <= 8.0 and b0 <= 8.0:
            kind = "SHARED_START"
        elif a1 >= 88.0 and b1 >= 88.0:
            kind = "SHARED_MERGE"
        else:
            kind = "SHARED_MID"
        return {
            "path_a": pa,
            "range_a": [_round1(a0), _round1(a1)],
            "path_b": pb,
            "range_b": [_round1(b0), _round1(b1)],
            "kind": kind,
        }

    def project_to_nearest_path_point(
        self, x: float, y: float
    ) -> tuple[int, float, float, tuple[float, float]]:
        """Project a world point onto the nearest polyline segment of any path.

        Returns ``(path_id, progress_pct, distance_px, (nearest_x, nearest_y))``.
        Unlike :meth:`world_to_nearest_progress` this is continuous along each
        path segment (not limited to map waypoint nodes), so it can be used for
        arbitrary rally/cast points.
        """
        best_pid = 1
        best_pct = 0.0
        best_dist = float("inf")
        best_xy = (float(x), float(y))
        for pid in sorted(self.paths.keys()):
            p = self.paths[pid]
            if p.total_length <= 1e-6 or len(p.nodes) < p.start_node:
                continue
            first = p.start_node - 1
            for rel in range(max(0, p.end_node - p.start_node)):
                ax, ay = p.nodes[first + rel]
                bx, by = p.nodes[first + rel + 1]
                dx, dy = bx - ax, by - ay
                seg2 = dx * dx + dy * dy
                if seg2 <= 1e-9:
                    continue
                t = ((x - ax) * dx + (y - ay) * dy) / seg2
                t = max(0.0, min(1.0, t))
                px, py = ax + dx * t, ay + dy * t
                dist = math.hypot(px - x, py - y)
                if dist < best_dist:
                    best_dist = dist
                    best_pid = pid
                    cum0 = p._cum_dist[rel]
                    cum1 = p._cum_dist[rel + 1]
                    best_pct = ((cum0 + (cum1 - cum0) * t) / p.total_length) * 100.0
                    best_xy = (px, py)
        return best_pid, _round1(best_pct), _round1(best_dist), best_xy

    def compute_shared_path_equivalences(
        self,
        dist_threshold: float = 25.0,
        step_pct: float = 2.0,
        dense_step_pct: float = 1.0,
    ) -> list[dict[str, Any]]:
        """Pair up progress coordinates on physically shared road stretches.

        Two sampled points are considered shared when their world-space
        Euclidean distance is ``<= dist_threshold`` (default 25px).  Each
        returned equivalence contains both progress ranges, compact matched
        samples and a human-readable ``label`` such as
        ``P1@0-50% ≈ P2@0-42% (e.g. P1@25% ≈ P2@21%)``.
        """
        pids = sorted(self.paths.keys())
        if len(pids) < 2:
            return []

        def _sample(pid: int, step: float) -> list[tuple[float, float, float]]:
            p = self.paths[pid]
            if p.total_length <= 1e-6:
                return []
            step = max(0.1, float(step))
            n = max(1, int(math.floor(100.0 / step)))
            pcts = sorted({min(100.0, round(i * step, 4)) for i in range(n + 1)} | {0.0, 100.0})
            out: list[tuple[float, float, float]] = []
            for pct in pcts:
                wx, wy = p.progress_to_world(pct)
                out.append((pct, wx, wy))
            return out

        coarse = {pid: _sample(pid, step_pct) for pid in pids}
        dense = {pid: _sample(pid, dense_step_pct) for pid in pids}
        equivalents: list[dict[str, Any]] = []

        def _kind(a0: float, a1: float, b0: float, b1: float) -> str:
            if a0 <= 8.0 and b0 <= 8.0:
                return "SHARED_START"
            if a1 >= 88.0 and b1 >= 88.0:
                return "SHARED_MERGE"
            return "SHARED_MID"

        for i in range(len(pids)):
            for j in range(i + 1, len(pids)):
                pa, pb = pids[i], pids[j]
                pts_a, pts_b = coarse[pa], dense[pb]
                if not pts_a or not pts_b:
                    continue
                matches: list[tuple[int, float, float, float]] = []
                for idx, (ap, ax, ay) in enumerate(pts_a):
                    best_bp = 0.0
                    best_d = float("inf")
                    for bp, bx, by in pts_b:
                        d = math.hypot(ax - bx, ay - by)
                        if d < best_d:
                            best_d = d
                            best_bp = bp
                    if best_d <= float(dist_threshold):
                        matches.append((idx, ap, best_bp, best_d))
                if not matches:
                    continue

                groups: list[list[tuple[int, float, float, float]]] = []
                for match in matches:
                    if not groups or match[0] != groups[-1][-1][0] + 1:
                        groups.append([match])
                    else:
                        groups[-1].append(match)

                for group in groups:
                    if len(group) < 2:
                        continue
                    a0, a1 = group[0][1], group[-1][1]
                    bvals = [m[2] for m in group]
                    b0, b1 = min(bvals), max(bvals)
                    # Keep up to five representative matched pairs (first,
                    # last, middle and two evenly-spaced interior points).
                    n_grp = len(group)
                    picks: list[int] = []
                    if n_grp <= 5:
                        picks = list(range(n_grp))
                    else:
                        for frac in (0.0, 0.25, 0.5, 0.75, 1.0):
                            picks.append(int(round(frac * (n_grp - 1))))
                        picks = sorted(set(picks))
                    samples = [
                        {
                            "path_a": pa,
                            "a_progress": _round1(group[k][1]),
                            "path_b": pb,
                            "b_progress": _round1(group[k][2]),
                            "distance_px": _round1(group[k][3]),
                        }
                        for k in picks
                    ]
                    mid = group[picks[len(picks) // 2]]
                    label = (
                        f"P{pa}@{a0:.0f}-{a1:.0f}% ≈ P{pb}@{b0:.0f}-{b1:.0f}% "
                        f"(e.g. P{pa}@{mid[1]:.0f}% ≈ P{pb}@{mid[2]:.0f}%)"
                    )
                    equivalents.append({
                        "path_a": pa,
                        "range_a": [_round1(a0), _round1(a1)],
                        "path_b": pb,
                        "range_b": [_round1(b0), _round1(b1)],
                        "kind": _kind(a0, a1, b0, b1),
                        "max_distance_px": _round1(max(m[3] for m in group)),
                        "samples": samples,
                        "label": label,
                    })
        return equivalents

    def compute_slot_coverage_matrix(self) -> list[dict[str, Any]]:
        """For every slot, list who covers its own center and default rally point.

        Coverage is reported separately for the standard 160px range and the
        180px L2 archer long range, using the same range ellipse aspect as the
        regular slot coverage fields.  Each entry has ``slot_id`` and
        Euclidean ``distance_px`` from the covering slot's range center.
        """
        slot_ids = sorted(self.slots.keys(), key=lambda s: (0, int(s)) if s.isdigit() else (1, s))
        std_range = float(self.standard_range)
        long_range = 180.0
        matrix: list[dict[str, Any]] = []

        def _covered(tx: float, ty: float, radius: float) -> list[dict[str, Any]]:
            items: list[dict[str, Any]] = []
            for other in slot_ids:
                os_ = self.slots[other]
                ocx = float(os_["x"]) + float(os_.get("range_offset_x", 0.0))
                ocy = float(os_["y"]) + float(os_.get("range_offset_y", 12.0))
                if not _inside_ellipse(tx, ty, ocx, ocy, radius, self.range_aspect):
                    continue
                dist = math.hypot(tx - ocx, ty - ocy)
                items.append({"slot_id": other, "distance_px": _round1(dist)})

            def _sort_key(item: dict[str, Any]) -> tuple[Any, ...]:
                sid = str(item["slot_id"])
                return (
                    float(item["distance_px"]),
                    (0, int(sid)) if sid.isdigit() else (1, sid),
                )

            items.sort(key=_sort_key)
            return items

        for sid in slot_ids:
            s = self.slots[sid]
            cx, cy = float(s["x"]), float(s["y"])
            drp = s.get("default_rally_pos")
            if drp:
                rx, ry = float(drp[0]), float(drp[1])
                rpid, rpct, _, _ = self.project_to_nearest_path_point(rx, ry)
                rsource = "default_rally_pos"
                rxy = [_round1(rx), _round1(ry)]
            else:
                rpid, rpct, _, rxy_raw = self.project_to_nearest_path_point(cx, cy)
                rsource = "nearest_path_point"
                rxy = [_round1(rxy_raw[0]), _round1(rxy_raw[1])]
            matrix.append({
                "slot_id": sid,
                "center": {
                    "xy": [_round1(cx), _round1(cy)],
                    "covered_std_160": _covered(cx, cy, std_range),
                    "covered_long_180": _covered(cx, cy, long_range),
                },
                "rally": {
                    "xy": rxy,
                    "path_id": rpid,
                    "progress_pct": rpct,
                    "source": rsource,
                    "covered_std_160": _covered(rxy[0], rxy[1], std_range),
                    "covered_long_180": _covered(rxy[0], rxy[1], long_range),
                },
            })
        return matrix

    def compute_segment_slot_density(
        self,
        coverage_std: dict[str, list[dict[str, Any]]] | None = None,
        coverage_long_180: dict[str, list[dict[str, Any]]] | None = None,
    ) -> list[dict[str, Any]]:
        """Per path / 10%-segment count of slots whose range intersects it.

        Primary ``slot_count``/``slot_ids`` use the standard 160px range;
        ``long_slot_count``/``long_slot_ids`` use the 180px L2-archer long
        range.  ``density`` is HIGH at >=4 slots, MEDIUM at >=2, LOW at 1.
        """
        slot_ids = sorted(self.slots.keys(), key=lambda s: (0, int(s)) if s.isdigit() else (1, s))
        if coverage_std is None or coverage_long_180 is None:
            std_cov: dict[str, list[dict[str, Any]]] = {}
            long_cov: dict[str, list[dict[str, Any]]] = {}
            for sid in slot_ids:
                s = self.slots[sid]
                cx = float(s["x"]) + float(s.get("range_offset_x", 0.0))
                cy = float(s["y"]) + float(s.get("range_offset_y", 12.0))
                std_cov[sid] = self.compute_coverage(cx, cy, float(self.standard_range))
                long_cov[sid] = self.compute_coverage(cx, cy, 180.0)
            coverage_std = std_cov
            coverage_long_180 = long_cov

        density_rows: list[dict[str, Any]] = []
        for pid in sorted(self.paths.keys()):
            for bucket in range(10):
                start = float(bucket * 10)
                end = float((bucket + 1) * 10)

                def _ids_for(cov: dict[str, list[dict[str, Any]]]) -> list[str]:
                    ids: list[str] = []
                    for sid in slot_ids:
                        for iv in cov.get(sid, []):
                            if int(iv["path_id"]) != pid:
                                continue
                            overlap = min(float(iv["end_pct"]), end) - max(float(iv["start_pct"]), start)
                            if overlap > 1e-6:
                                ids.append(sid)
                                break
                    return ids

                ids_std = _ids_for(coverage_std)
                ids_long = _ids_for(coverage_long_180)
                count = len(ids_std)
                density = "HIGH" if count >= 4 else ("MEDIUM" if count >= 2 else ("LOW" if count == 1 else "NONE"))
                density_rows.append({
                    "path_id": pid,
                    "segment": f"{bucket * 10}-{(bucket + 1) * 10}%",
                    "start_pct": start,
                    "end_pct": end,
                    "slot_count": count,
                    "slot_ids": ids_std,
                    "long_slot_count": len(ids_long),
                    "long_slot_ids": ids_long,
                    "density": density,
                    "high_overlap": count >= 4,
                })
        return density_rows

    def render_flow_summary(self, summary: dict[str, Any] | None = None) -> str:
        """Render a concise text topology showing splits, merges, and slot order along each path."""
        s = summary or self.build_summary()
        lines: list[str] = []
        shared = s.get("shared_segments", [])
        if shared:
            for seg in shared:
                cov_slots = seg.get("slots_covering", [])
                slot_str = ", ".join(f"s{sid}" for sid in cov_slots) if cov_slots else "none"
                lines.append(
                    f"[{seg['kind']}] P{seg['path_a']}({seg['range_a'][0]:.0f}-{seg['range_a'][1]:.0f}%) == "
                    f"P{seg['path_b']}({seg['range_b'][0]:.0f}-{seg['range_b'][1]:.0f}%) | slots: {slot_str}"
                )
        for p in s.get("paths", []):
            pid = int(p["path_id"])
            on_path: list[tuple[float, str, float, float]] = []
            for sl in s.get("slots", []):
                ivs = [iv for iv in sl.get("coverage_std", []) if int(iv["path_id"]) == pid]
                if not ivs:
                    continue
                lo = min(float(iv["start_pct"]) for iv in ivs)
                hi = max(float(iv["end_pct"]) for iv in ivs)
                mid = (lo + hi) * 0.5
                on_path.append((mid, sl["slot_id"], lo, hi))
            on_path.sort(key=lambda x: x[0])
            chain = " -> ".join(f"s{sid}({lo:.0f}-{hi:.0f}%)" for _, sid, lo, hi in on_path)
            lines.append(f"Path {pid} ({p['length_px']:.0f}px): {chain or '(no std-range slots)'}")
        return "\n".join(lines)

    def compute_defense_coverage(self, towers_by_slot: dict[str, dict[str, Any]]) -> dict[str, Any]:
        """Compute per-path 10%-bucket tower coverage counts and identify blind spots (0 towers)."""
        summary = self.build_summary()
        slot_meta = {s["slot_id"]: s for s in summary.get("slots", [])}

        by_path: dict[int, list[int]] = {pid: [0] * 10 for pid in sorted(self.paths.keys())}
        buildable_by_path: dict[int, list[bool]] = {pid: [False] * 10 for pid in sorted(self.paths.keys())}
        for meta in slot_meta.values():
            for iv in meta.get("coverage_long", []) or meta.get("coverage_std", []):
                pid = int(iv["path_id"])
                if pid not in buildable_by_path:
                    continue
                b0 = max(0, min(9, int(float(iv["start_pct"]) // 10)))
                b1 = max(0, min(9, int(float(iv["end_pct"]) // 10)))
                for b in range(b0, b1 + 1):
                    buildable_by_path[pid][b] = True

        for sid, t in towers_by_slot.items():
            meta = slot_meta.get(sid)
            if not meta:
                continue
            lvl = int(t.get("level", 1))
            cov = meta.get("coverage_long", []) if lvl >= 2 else meta.get("coverage_std", [])
            for iv in cov:
                pid = int(iv["path_id"])
                if pid not in by_path:
                    continue
                b0 = max(0, min(9, int(float(iv["start_pct"]) // 10)))
                b1 = max(0, min(9, int(float(iv["end_pct"]) // 10)))
                for b in range(b0, b1 + 1):
                    by_path[pid][b] += 1

        def _extract_spans(flags: list[bool]) -> list[str]:
            spans: list[str] = []
            start = None
            for idx, flag in enumerate(flags):
                if flag and start is None:
                    start = idx
                elif not flag and start is not None:
                    spans.append(f"{start * 10}-{idx * 10}%")
                    start = None
            if start is not None:
                spans.append(f"{start * 10}-100%")
            return spans

        blind_spots: dict[int, list[str]] = {}
        fixable_blind_spots: dict[int, list[str]] = {}
        unbuildable_blind_spots: dict[int, list[str]] = {}
        for pid, buckets in by_path.items():
            all_zero = [cnt == 0 for cnt in buckets]
            b_flags = buildable_by_path.get(pid, [False] * 10)
            fix_flags = [cnt == 0 and b_flags[i] for i, cnt in enumerate(buckets)]
            unb_flags = [cnt == 0 and not b_flags[i] for i, cnt in enumerate(buckets)]
            if any(all_zero):
                blind_spots[pid] = _extract_spans(all_zero)
            if any(fix_flags):
                fixable_blind_spots[pid] = _extract_spans(fix_flags)
            if any(unb_flags):
                unbuildable_blind_spots[pid] = _extract_spans(unb_flags)

        return {
            "buckets_10pct": by_path,
            "blind_spots": blind_spots,
            "fixable_blind_spots": fixable_blind_spots,
            "unbuildable_blind_spots": unbuildable_blind_spots,
        }

    def build_summary(self) -> dict[str, Any]:
        """Export the one-time per-level StaticMapSummary JSON dict."""
        if self._summary_cache is not None:
            return self._summary_cache

        paths_summary = []
        for pid in sorted(self.paths.keys()):
            p = self.paths[pid]
            start_xy = p.progress_to_world(0.0)
            end_xy = p.progress_to_world(100.0)
            paths_summary.append({
                "path_id": pid,
                "active": p.active,
                "length_px": _round1(p.total_length),
                "start_xy": [_round1(start_xy[0]), _round1(start_xy[1])],
                "end_xy": [_round1(end_xy[0]), _round1(end_xy[1])],
                "connected_to": p.connected_to,
            })

        slot_ids = sorted(self.slots.keys(), key=lambda s: (0, int(s)) if s.isdigit() else (1, s))
        cov_std: dict[str, list[dict[str, Any]]] = {}
        cov_long: dict[str, list[dict[str, Any]]] = {}
        cov_long_180: dict[str, list[dict[str, Any]]] = {}
        cov_rally: dict[str, list[dict[str, Any]]] = {}

        for sid in slot_ids:
            s = self.slots[sid]
            cx = float(s["x"]) + float(s.get("range_offset_x", 0.0))
            cy = float(s["y"]) + float(s.get("range_offset_y", 12.0))
            cov_std[sid] = self.compute_coverage(cx, cy, self.standard_range)
            cov_long[sid] = self.compute_coverage(cx, cy, self.long_range)
            cov_long_180[sid] = self.compute_coverage(cx, cy, 180.0)
            # Barrack rally check uses tower pos (or range_offset) with actual barrack rally_range
            cov_rally[sid] = self.compute_coverage(cx, cy, self.rally_range)

        slots_summary = []
        for sid in slot_ids:
            s = self.slots[sid]
            sx, sy = float(s["x"]), float(s["y"])
            neighbors: list[str] = []
            for other_id in slot_ids:
                if other_id == sid:
                    continue
                os_ = self.slots[other_id]
                dist = math.hypot(float(os_["x"]) - sx, float(os_["y"]) - sy)
                if dist <= self.neighbor_dist or self._intervals_overlap(cov_std[sid], cov_std[other_id]):
                    neighbors.append(other_id)

            total_cov_pct = sum(iv["end_pct"] - iv["start_pct"] for iv in cov_std[sid])
            covered_px = sum(
                ((iv["end_pct"] - iv["start_pct"]) / 100.0) * self.paths[int(iv["path_id"])].total_length
                for iv in cov_std[sid]
                if int(iv["path_id"]) in self.paths
            )
            drp = s.get("default_rally_pos")
            rally_info = None
            if drp:
                rpid, rpct, _ = self.world_to_nearest_progress(float(drp[0]), float(drp[1]))
                rally_info = {"path_id": rpid, "progress_pct": rpct}

            slot_item: dict[str, Any] = {
                "slot_id": sid,
                "pos": [_round1(sx), _round1(sy)],
                "blocked": bool(s.get("blocked", False)),
                "unblock_price": int(s.get("unblock_price", 0)),
                "coverage_std": cov_std[sid],
                "coverage_long": cov_long[sid],
                "coverage_rally": cov_rally[sid],
                "total_coverage_pct": _round1(total_cov_pct),
                "covered_length_px": _round1(covered_px),
                "neighbors": neighbors,
                "default_rally": rally_info,
            }
            if s.get("prebuilt"):
                slot_item["prebuilt"] = s["prebuilt"]
            if s.get("blocked_template"):
                slot_item["blocked_template"] = s["blocked_template"]
            slots_summary.append(slot_item)

        # Compute shared/overlapping segments and tag which slots cover each shared segment
        shared_segments = self.compute_shared_segments()
        for seg in shared_segments:
            pa, pb = seg["path_a"], seg["path_b"]
            a0, a1 = seg["range_a"]
            b0, b1 = seg["range_b"]
            covering: list[str] = []
            for sl in slots_summary:
                hits_a = any(
                    iv["path_id"] == pa and min(iv["end_pct"], a1) - max(iv["start_pct"], a0) >= 0.5
                    for iv in sl["coverage_long"]
                )
                hits_b = any(
                    iv["path_id"] == pb and min(iv["end_pct"], b1) - max(iv["start_pct"], b0) >= 0.5
                    for iv in sl["coverage_long"]
                )
                if hits_a and hits_b:
                    covering.append(sl["slot_id"])
            seg["slots_covering"] = covering

        # Identify top kill-zone slots (highest coverage + neighbor crossfire)
        kill_zones = sorted(
            [
                {
                    "slot_id": sl["slot_id"],
                    "score": _round1(sl["total_coverage_pct"] + len(sl["neighbors"]) * 5.0),
                    "paths_covered": sorted({iv["path_id"] for iv in sl["coverage_std"]}),
                }
                for sl in slots_summary
            ],
            key=lambda x: x["score"],
            reverse=True,
        )

        # P1 static reconnaissance geometry: shared-lane progress mappings,
        # center/rally coverage intersections, and per-10%-segment slot density.
        shared_path_equivalences = self.compute_shared_path_equivalences()
        slot_coverage_matrix = self.compute_slot_coverage_matrix()
        segment_slot_density = self.compute_segment_slot_density(cov_std, cov_long_180)

        self._summary_cache = {
            "game_version": self.game_version,
            "level_idx": self.level_idx,
            "level_name": self.level_name,
            "level_mode": self.level_mode,
            "level_mode_name": level_mode_name(self.level_mode),
            "level_difficulty": self.level_difficulty,
            "barrack_rally_range": self.rally_range,
            "max_upgrade_level": self.max_upgrade_level,
            "locked_towers": self.locked_towers,
            "locked_hero": self.locked_hero,
            "prebuilt_towers": self.prebuilt_towers,
            "upgrades": self.upgrades,
            "paths": paths_summary,
            "shared_segments": shared_segments,
            "shared_path_equivalences": shared_path_equivalences,
            "slots": slots_summary,
            "slot_coverage_matrix": slot_coverage_matrix,
            "segment_slot_density": segment_slot_density,
            "top_kill_zone_slots": kill_zones[:5],
        }
        self._summary_cache["flow_summary"] = self.render_flow_summary(self._summary_cache)
        return self._summary_cache


def _resist_tags(armor: float, magic_armor: float, flying: bool, boss: bool) -> list[str]:
    tags: list[str] = []
    if boss:
        tags.append("BOSS")
    if flying:
        tags.append("FLYING")
    if armor >= 0.6:
        tags.append("HIGH_ARMOR")
    elif armor > 0.0:
        tags.append(f"ARMOR_{int(round(armor * 100))}%")
    if magic_armor >= 0.6:
        tags.append("HIGH_MAGIC_RES")
    elif magic_armor > 0.0:
        tags.append(f"MAGIC_RES_{int(round(magic_armor * 100))}%")
    return tags


class ObservationBuilder:
    """Transforms RawBattleState into a compact, version-agnostic BattleSnapshot."""

    def __init__(
        self,
        static_map: StaticMapAnalyzer,
        catalog: GameCatalog | None = None,
        *,
        cluster_bucket_pct: float = 10.0,
        high_threat_progress_pct: float = 70.0,
    ) -> None:
        self.static_map = static_map
        self.catalog = catalog
        self.cluster_bucket_pct = cluster_bucket_pct
        self.high_threat_progress_pct = high_threat_progress_pct

    def build_snapshot(self, raw_state: dict[str, Any]) -> dict[str, Any]:
        macro = raw_state.get("macro", {})

        # 1. Powers
        powers = [
            {
                "id": p["id"],
                "ready": bool(p.get("ready", False)),
                "mode": p.get("mode", "locked"),
                "cooldown_remaining": _round1(p.get("cooldown_remaining", 0.0)),
            }
            for p in raw_state.get("powers", [])
        ]

        # 2. Towers & empty slots
        built_towers: list[dict[str, Any]] = []
        empty_slots: list[str] = []
        blocked_slots: list[str] = []

        for t in raw_state.get("towers", []):
            sid = str(t["slot_id"])
            if t.get("blocked"):
                blocked_slots.append(sid)
                continue
            if t.get("is_empty"):
                empty_slots.append(sid)
                continue

            entry: dict[str, Any] = {
                "slot_id": sid,
                "template": t.get("template_name"),
                "type": t.get("tower_type"),
                "family": tower_family(t),
                "level": int(t.get("level", 0)),
                "spent": int(t.get("spent", 0)),
                "can_be_sold": bool(t.get("can_be_sold", False)),
            }
            if t.get("is_building"):
                entry["is_building"] = True
            if t.get("rally_pos"):
                rx, ry = float(t["rally_pos"][0]), float(t["rally_pos"][1])
                rpid, rpct, _ = self.static_map.world_to_nearest_progress(rx, ry)
                entry["rally"] = {"path_id": rpid, "progress_pct": rpct}
            if int(t.get("soldiers_max", 0)) > 0:
                entry["soldiers"] = f"{int(t.get('soldiers_alive', 0))}/{int(t.get('soldiers_max', 0))}"
            if t.get("powers"):
                entry["powers"] = t["powers"]
            if t.get("upgrade_options"):
                entry["upgrades"] = [
                    {
                        "action": u["action"],
                        "target": u["action_arg"],
                        "result": u.get("result_template", u["action_arg"]),
                        "price": int(u.get("price", 0)),
                        "affordable": bool(u.get("affordable", False)),
                    }
                    for u in t["upgrade_options"]
                ]
            built_towers.append(entry)

        # 3. Enemies: cluster by (path_id, bucket) + highlight high threats
        buckets: dict[tuple[int, int], list[dict[str, Any]]] = {}
        high_threats: list[dict[str, Any]] = []
        total_enemies = 0
        max_progress = 0.0

        for e in raw_state.get("enemies", []):
            total_enemies += 1
            pid = int(e.get("path_id", 1))
            ni = int(e.get("node_idx", 1))
            pct = _round1(self.static_map.node_to_progress(pid, ni))
            if pct > max_progress:
                max_progress = pct

            flying = bool(e.get("flying", False))
            boss = bool(e.get("boss", False))
            armor = float(e.get("armor", 0.0))
            magic_armor = float(e.get("magic_armor", 0.0))
            hp = float(e.get("hp", 0.0))
            hp_max = max(1.0, float(e.get("hp_max", 1.0)))
            tags = _resist_tags(armor, magic_armor, flying, boss)

            enriched = {
                "id": e["id"],
                "type": e.get("template_name", "unknown"),
                "path_id": pid,
                "progress_pct": pct,
                "hp": int(round(hp)),
                "hp_max": int(round(hp_max)),
                "hp_pct": _round1((hp / hp_max) * 100.0),
                "speed": _round1(e.get("speed", 0.0)),
                "flying": flying,
                "boss": boss,
                "armor": armor,
                "magic_armor": magic_armor,
                "tags": tags,
                "lives_cost": int(e.get("lives_cost", 1)),
                "blocked": int(e.get("blocked_by", 0)) > 0,
            }

            if boss or flying or pct >= self.high_threat_progress_pct:
                high_threats.append({
                    "id": enriched["id"],
                    "type": enriched["type"],
                    "path_id": pid,
                    "progress_pct": pct,
                    "hp": f"{enriched['hp']}/{enriched['hp_max']}",
                    "tags": tags,
                    "blocked": enriched["blocked"],
                })

            b_idx = int(pct // self.cluster_bucket_pct)
            buckets.setdefault((pid, b_idx), []).append(enriched)

        enemy_clusters: list[dict[str, Any]] = []
        for (pid, b_idx) in sorted(buckets.keys(), key=lambda k: (-k[1], k[0])):
            group = buckets[(pid, b_idx)]
            type_counts: dict[str, int] = {}
            tag_set: set[str] = set()
            total_hp = 0
            blocked_cnt = 0
            for item in group:
                tname = item["type"]
                type_counts[tname] = type_counts.get(tname, 0) + 1
                total_hp += item["hp"]
                if item["blocked"]:
                    blocked_cnt += 1
                for tg in item["tags"]:
                    tag_set.add(tg)

            pcts = [item["progress_pct"] for item in group]
            enemy_clusters.append({
                "cluster_id": f"p{pid}_b{b_idx}",
                "path_id": pid,
                "progress_range": [min(pcts), max(pcts)],
                "avg_progress_pct": _round1(sum(pcts) / len(pcts)),
                "count": len(group),
                "blocked_count": blocked_cnt,
                "total_hp": total_hp,
                "types": type_counts,
                "tags": sorted(tag_set),
            })

        high_threats.sort(key=lambda x: (-x["progress_pct"], x["path_id"]))

        # 4. Hero
        hero_raw = raw_state.get("hero")
        hero_summary = None
        if hero_raw:
            hpid, hpct, _ = self.static_map.world_to_nearest_progress(
                float(hero_raw["x"]), float(hero_raw["y"])
            )
            hp = float(hero_raw.get("hp", 0.0))
            hp_max = max(1.0, float(hero_raw.get("hp_max", 1.0)))
            tmpl_name = str(hero_raw.get("template_name") or "")
            hero_spec = None
            if self.catalog and hasattr(self.catalog, "get_heroes"):
                hero_spec = self.catalog.get_heroes().get(tmpl_name)
            active_skill = hero_raw.get("active_skill")
            if active_skill is None:
                # KR3 exposes the hero ultimate as the third global power
                # (`hero_spell`); mirror its live ready/cooldown state here so
                # version-agnostic strategies can read hero.active_skill.
                hero_spell_power = next(
                    (p for p in raw_state.get("powers", []) if p.get("id") == "hero_spell"),
                    None,
                )
                if hero_spell_power is not None:
                    ctx = hero_raw.get("ultimate") or hero_spell_power.get("hero_spell") or {}
                    active_skill = {
                        "id": "hero_spell",
                        "power_id": "hero_spell",
                        "key": ctx.get("key"),
                        "name": ctx.get("key"),
                        "controller": ctx.get("controller_name"),
                        "pointer_style": ctx.get("pointer_style") or ctx.get("target_type") or "point",
                        "ready": bool(hero_spell_power.get("ready", False)),
                        "mode": hero_spell_power.get("mode", "locked"),
                        "locked": bool(hero_spell_power.get("locked", False)),
                        "disabled": bool(hero_spell_power.get("disabled", False)),
                        "cooldown_total": _round1(
                            hero_spell_power.get("cooldown_total", ctx.get("cooldown") or 0.0)
                        ),
                        "cooldown_remaining": _round1(hero_spell_power.get("cooldown_remaining", 0.0)),
                        "can_fire": bool(ctx.get("can_fire", False)),
                        "skill_level": ctx.get("skill_level"),
                    }
            hero_summary = {
                "template": tmpl_name,
                "level": int(hero_raw.get("level", 1)),
                "xp": int(hero_raw.get("xp", 0)),
                "dead": bool(hero_raw.get("dead", False)),
                "respawn_remaining_s": _round1(hero_raw.get("respawn_remaining_s", 0.0)),
                "in_combat": bool(hero_raw.get("in_combat", False)),
                "hp": int(round(hp)),
                "hp_max": int(round(hp_max)),
                "hp_pct": _round1((hp / hp_max) * 100.0),
                "path_id": hpid,
                "progress_pct": hpct,
                "role": hero_spec.role if hero_spec else "tank",
                "can_hit_flying": hero_spec.can_hit_flying if hero_spec else False,
                "is_ranged": hero_spec.is_ranged if hero_spec else False,
                "active_skill": active_skill,
            }
            if hero_raw.get("rally_pos"):
                rx, ry = float(hero_raw["rally_pos"][0]), float(hero_raw["rally_pos"][1])
                rpid, rpct, _ = self.static_map.world_to_nearest_progress(rx, ry)
                hero_summary["rally"] = {"path_id": rpid, "progress_pct": rpct}

        # 5. Next wave preview (aggregated by path_id + creep)
        next_wave_raw = raw_state.get("next_wave")
        next_wave_summary = None
        if next_wave_raw:
            by_path: dict[int, dict[str, dict[str, Any]]] = {}
            for w in next_wave_raw.get("waves", []):
                pid = int(w.get("path_id", 1))
                p_map = by_path.setdefault(pid, {})
                for sp in w.get("spawns", []):
                    cname = str(sp.get("creep", "unknown"))
                    cnt = int(sp.get("count", 1))
                    if cname not in p_map:
                        p_map[cname] = {
                            "creep": cname,
                            "count": 0,
                            "hp_max": int(round(float(sp.get("hp_max", 0)))),
                            "tags": _resist_tags(
                                float(sp.get("armor", 0.0)),
                                float(sp.get("magic_armor", 0.0)),
                                bool(sp.get("flying", False)),
                                bool(sp.get("boss", False)),
                            ),
                        }
                    p_map[cname]["count"] += cnt

            next_wave_summary = {
                "group_idx": next_wave_raw.get("group_idx"),
                "entrances": [
                    {
                        "path_id": pid,
                        "enemies": list(by_path[pid].values()),
                    }
                    for pid in sorted(by_path.keys())
                ],
            }

        return {
            "macro": {
                "gold": int(macro.get("gold", 0)),
                "lives": int(macro.get("lives", 0)),
                "wave": int(macro.get("wave", 0)),
                "wave_total": int(macro.get("wave_total", 0)),
                "tick": int(macro.get("tick", 0)),
                "tick_ts": _round1(macro.get("tick_ts", 0.0)),
                "paused": bool(macro.get("paused", False)),
                "can_call_next_wave": bool(macro.get("can_call_next_wave", False)),
                "next_wave_countdown_s": macro.get("next_wave_countdown_s"),
                "active_enemies": total_enemies,
                "max_enemy_progress_pct": _round1(max_progress),
                "outcome": macro.get("outcome"),
            },
            "powers": powers,
            "towers": built_towers,
            "empty_slots": empty_slots,
            "blocked_slots": blocked_slots,
            "enemy_clusters": enemy_clusters,
            "high_threats": high_threats,
            "hero": hero_summary,
            "next_wave": next_wave_summary,
        }
