"""events.json を読み込み、拍ごとのグリッドと 4/4 の小節列にまとめる。"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from ..errors import InputError


class NotationInputError(InputError):
    """楽譜化の入力（events.json）が欠けている、または不正。"""


@dataclass(frozen=True)
class Beat:
    """1拍（16分音符×4）のデータ。"""

    index: int
    time: float
    duration: float
    grid: str
    rim_grid: str
    face_vel: tuple[float | None, ...]
    rim_vel: tuple[float | None, ...]


@dataclass(frozen=True)
class Measure:
    """4/4 拍子の 1 小節（4拍）。"""

    number: int
    beats: tuple[Beat, ...]


@dataclass(frozen=True)
class TaikoScore:
    """採譜全体のデータ。"""

    measures: tuple[Measure, ...]
    tempo_bpm: float
    title: str
    counts: dict[str, int]


def _format_title(stem: str) -> str:
    return f"{stem}（採譜）" if stem.endswith("太鼓") else f"{stem} 太鼓の採譜"


def _default_title(out_dir: Path, doc: dict) -> str:
    manifest_path = out_dir / "manifest.json"
    if manifest_path.exists():
        try:
            man = json.loads(manifest_path.read_text(encoding="utf-8"))
            name = (man.get("input") or {}).get("name")
            if name:
                return _format_title(Path(name).stem)
        except (OSError, json.JSONDecodeError, TypeError):
            pass
    vinfo = ((doc.get("parts") or {}).get("taiko") or {}).get("source", {}).get("video")
    if isinstance(vinfo, dict) and vinfo.get("name"):
        return _format_title(Path(vinfo["name"]).stem)
    return "太鼓の採譜"


def _beat_timing(k: int, beats: list[float], median_dur: float) -> tuple[float, float]:
    n = len(beats)
    if k < 0:
        t = float(beats[0]) + k * median_dur
    elif k < n:
        t = float(beats[k])
    else:
        t = float(beats[-1]) + (k - (n - 1)) * median_dur

    if 0 <= k < n - 1:
        dur = float(beats[k + 1] - beats[k])
        if dur <= 0:
            dur = median_dur
    else:
        dur = median_dur
    return t, dur


def load(out_dir: str | Path, *, title: str | None = None) -> TaikoScore:
    """`out_dir/events.json` を読み込み、`TaikoScore` を返す。"""
    out = Path(out_dir)
    events_path = out / "events.json"
    if not events_path.exists():
        raise NotationInputError(f"events.json がありません: {events_path}")
    try:
        doc = json.loads(events_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        raise NotationInputError(f"events.json を読めません: {e}") from e

    taiko_part = (doc.get("parts") or {}).get("taiko") or {}
    raw_events = taiko_part.get("events")
    if not isinstance(raw_events, list) or len(raw_events) == 0:
        raise NotationInputError("太鼓の打点が 0 件のため楽譜を作れません")

    raw_beats = doc.get("beats")
    if not isinstance(raw_beats, list) or len(raw_beats) < 2:
        raise NotationInputError("beats が不足しているため楽譜を作れません")
    beats = [float(b) for b in raw_beats]
    diffs = np.diff(beats)
    pos_diffs = diffs[diffs > 0]
    median_dur = float(np.median(pos_diffs)) if len(pos_diffs) else 0.5
    tempo_bpm = float(doc["tempo_bpm"]) if doc.get("tempo_bpm") else round(60.0 / median_dur, 1)
    if tempo_bpm <= 0:
        tempo_bpm = round(60.0 / median_dur, 1)

    grids = [int(e["grid"]) for e in raw_events]
    b0 = min(g // 4 for g in grids)
    b1 = max(g // 4 for g in grids)
    total_beats = ((b1 - b0 + 1) + 3) // 4 * 4

    face_chars = [["-"] * 4 for _ in range(total_beats)]
    face_vels: list[list[float | None]] = [[None] * 4 for _ in range(total_beats)]
    rim_chars = [["-"] * 4 for _ in range(total_beats)]
    rim_vels: list[list[float | None]] = [[None] * 4 for _ in range(total_beats)]

    for e in raw_events:
        kind = e.get("kind")
        g = int(e["grid"])
        k, j = divmod(g, 4)
        bi = k - b0
        vel = float(e.get("velocity", 0.0))
        if kind == "rim":
            if rim_vels[bi][j] is None or vel > rim_vels[bi][j]:
                rim_chars[bi][j] = "R"
                rim_vels[bi][j] = vel
            continue
        if kind not in ("right", "left"):
            continue
        rec = bool(e.get("recovered", False))
        ch = ("c" if rec else "C") if kind == "right" else ("a" if rec else "A")
        cur = face_chars[bi][j]
        cur_vel = face_vels[bi][j]
        if cur != "-":
            cur_rec = cur.islower()
            # 非補正を優先、同じなら高ベロシティを優先
            if not cur_rec and rec:
                continue
            if cur_rec == rec and cur_vel is not None and vel <= cur_vel:
                continue
        face_chars[bi][j] = ch
        face_vels[bi][j] = vel

    beat_objs: list[Beat] = []
    for bi in range(total_beats):
        k = b0 + bi
        t, dur = _beat_timing(k, beats, median_dur)
        beat_objs.append(
            Beat(
                index=k,
                time=t,
                duration=dur,
                grid="".join(face_chars[bi]),
                rim_grid="".join(rim_chars[bi]),
                face_vel=tuple(face_vels[bi]),
                rim_vel=tuple(rim_vels[bi]),
            )
        )

    measures = tuple(
        Measure(number=m + 1, beats=tuple(beat_objs[m * 4 : (m + 1) * 4]))
        for m in range(total_beats // 4)
    )
    counts = {
        "right": sum(b.grid.count("C") for b in beat_objs),
        "left": sum(b.grid.count("A") for b in beat_objs),
        "rim": sum(b.rim_grid.count("R") for b in beat_objs),
        "recovered": sum(b.grid.count("c") + b.grid.count("a") for b in beat_objs),
    }
    resolved_title = title if title is not None else _default_title(out, doc)
    return TaikoScore(measures=measures, tempo_bpm=tempo_bpm, title=resolved_title, counts=counts)
