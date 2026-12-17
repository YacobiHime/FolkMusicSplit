"""太鼓の解析: 打点 → 拍・16分グリッド → 縁打ち / 右の面 / 左の面 → 取りこぼしの補正 → events.json と面ごとの音。

入力は separate の出力フォルダ（stems/taiko.flac）。映像（--video）と見えている面の円（--face）があれば、
左右の判定と取りこぼしの補正に使う。
"""
from __future__ import annotations

import datetime as dt
import json
import os
from pathlib import Path

import numpy as np

from .. import __version__, audio
from ..errors import InputError
from ..settings import default_config
from . import grid as grid_mod
from . import onsets, strokes
from . import video as video_mod

SCHEMA = "folkmusicsplit.events/1"


class TaikoInputError(InputError):
    pass


def run(out_dir: str | Path, *, video: str | None = None, face: str | None = None,
        visible_face: str = "right", stick_side: str = "left", config: dict | None = None,
        progress=None) -> dict:
    import librosa

    emit = progress or (lambda e: None)
    cfg = {**default_config()["taiko"], **(config or {})}
    out = Path(out_dir)
    stem = out / "stems" / "taiko.flac"
    if not stem.exists():
        raise TaikoInputError(f"太鼓のパートがありません: {stem}（separate の結果で太鼓が省かれた可能性があります）")
    if visible_face not in ("right", "left"):
        raise TaikoInputError("--visible-face は right か left")
    if (video is None) != (face is None):
        raise TaikoInputError("映像を使うときは --video と --face の両方を指定します")

    x, sr0 = audio.read(stem)
    sr = int(cfg["sample_rate"])
    y = librosa.resample(x.mean(axis=1), orig_sr=sr0, target_sr=sr)

    emit({"step": "taiko.onsets", "status": "start"})
    oc = cfg["onset"]
    hits = onsets.detect(y, sr, oc["hop"], oc["delta"], oc["wait"], oc["min_level_db"], oc.get("cap_p99", 3.0))
    if len(hits.time) == 0:
        raise TaikoInputError("太鼓の打点が見つかりません")
    bc = cfg["beat"]
    beats = grid_mod.track_beats(y, sr, bc["hop"], bc["start_bpm"], bc["tightness"])
    pos, gridx = grid_mod.quantize(hits.time, beats)

    is_rim, rim_info = strokes.split_rim(hits.level_db, cfg["rim"]["min_gap_db"])

    contact = None
    vinfo = None
    vc = cfg["video"]
    if video:
        emit({"step": "taiko.video", "status": "start"})
        try:
            fc = video_mod.Face.parse(face, stick_side)
            series, fps = video_mod.contact_series(video, fc, vc["width"], vc["diff_threshold"])
        except (ValueError, OSError) as e:
            raise TaikoInputError(f"映像を読めません: {e}") from e
        lag = video_mod.estimate_lag(series, fps, hits.time[~is_rim], vc["max_lag_frames"])
        contact = video_mod.at(series, fps, hits.time, lag)
        vinfo = {"name": Path(video).name, "fps": round(fps, 3), "face": [fc.cx, fc.cy, fc.r],
                 "visible_face": visible_face, "stick_side": stick_side, "lag_frames": lag}

    emit({"step": "taiko.strokes", "status": "start"})
    face_idx = np.where(~is_rim)[0]
    kind, conf, source = strokes.classify_faces(hits.modes[face_idx], hits.level_db[face_idx],
                                                None if contact is None else contact[face_idx], visible_face, vc | cfg)
    kinds = np.array(["rim"] * len(hits.time), dtype=object)
    confs = np.full(len(hits.time), 0.9)
    sources = np.array(["audio"] * len(hits.time), dtype=object)
    kinds[face_idx], confs[face_idx], sources[face_idx] = kind, conf, source

    # 同じ16分の位置に2つあれば大きい方を残す
    order = np.argsort(-hits.level_db)
    seen, keep = set(), []
    for i in order:
        if gridx[i] in seen:
            continue
        seen.add(gridx[i])
        keep.append(i)
    keep = np.array(sorted(keep))

    face_lv = hits.level_db[~is_rim]
    lo, hi = (np.percentile(face_lv, 5), np.percentile(face_lv, 95)) if len(face_lv) else (-40, -10)
    events = []
    for i in keep:
        events.append({"time": round(float(hits.time[i]), 4), "grid": int(gridx[i]), "beat": round(float(pos[i]), 4),
                       "kind": kinds[i], "velocity": round(float(np.clip((hits.level_db[i] - lo) / (hi - lo + 1e-9), 0, 1)), 3),
                       "level_db": round(float(hits.level_db[i]), 2), "confidence": round(float(confs[i]), 3),
                       "source": sources[i], "recovered": False,
                       **({"contact": round(float(contact[i]), 4)} if contact is not None else {})})

    # 取りこぼしの補正（映像があるときだけ）
    n_rec = 0
    if contact is not None:
        emit({"step": "taiko.recover", "status": "start"})
        rc = cfg["recover"]
        env = onsets.onset_envelope(y, sr, oc["hop"], fmax=1500)
        used = {e["grid"] for e in events}
        g0, g1 = min(used), max(used)
        hidden = strokes.OTHER[visible_face]
        for g in range(g0, g1 + 1):
            if g in used:
                continue
            t = grid_mod.slot_time(g, beats)
            i = int(t * sr / oc["hop"])
            e = float(env[max(i - 2, 0):i + 3].max()) if i < len(env) else 0.0
            c = float(video_mod.at(series, fps, np.array([t]), vinfo["lag_frames"])[0])
            if e > rc["onset_threshold"] and c < rc["no_contact"]:
                events.append({"time": round(t, 4), "grid": g, "beat": round(g / 4, 4), "kind": hidden, "velocity": 0.15,
                               "level_db": None, "confidence": 0.5, "source": "video+audio", "recovered": True,
                               "contact": round(c, 4), "onset_strength": round(e, 3)})
                n_rec += 1
        events.sort(key=lambda e: e["grid"])

    counts = {k: sum(1 for e in events if e["kind"] == k and not e["recovered"]) for k in ("right", "left", "rim")}
    counts["recovered"] = n_rec
    doc = {
        "schema": SCHEMA,
        "tool": {"name": "folkmusicsplit", "version": __version__},
        "created_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "beats": [round(float(b), 4) for b in beats],
        "tempo_bpm": round(float(60 / np.median(np.diff(beats))), 1),
        "parts": {"taiko": {
            "source": {"stem": "stems/taiko.flac", "video": vinfo},
            "rim": rim_info, "counts": counts, "events": events}},
    }
    tmp = out / "events.json.tmp"
    tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=1))
    os.replace(tmp, out / "events.json")

    emit({"step": "taiko.split", "status": "start"})
    split_faces(x, sr0, [e for e in events if not e["recovered"]], out / "stems")
    emit({"step": "taiko", "status": "done", **counts})
    return doc


def split_faces(x: np.ndarray, sr: int, events: list[dict], stems_dir: Path) -> None:
    """打点の時刻で太鼓の音を区間に切り、面ごとのトラックにする（本当の音源分離ではない）。
    各打点の音は、次の打点の 10ms 前まで。境目は 5ms で前後を入れ替える（クロスフェード）ので、
    3トラックを足すと、最初の打点より後は元の太鼓の音にちょうど戻る。最初の打点より前は、どのトラックにも入れない。"""
    pre, fade = int(0.01 * sr), int(0.005 * sr)
    tracks = {k: np.zeros_like(x) for k in ("right", "left", "rim")}
    starts = [max(int(e["time"] * sr) - pre, 0) for e in events]
    n = len(x)
    for i, e in enumerate(events):
        a = starts[i]
        b = starts[i + 1] if i + 1 < len(events) else n
        if b <= a:
            continue
        end = min(b + fade, n) if i + 1 < len(events) else n
        w = np.ones(end - a, dtype=np.float32)
        if i > 0:
            f = min(fade, len(w))
            w[:f] = np.linspace(0, 1, f, endpoint=False)
        if end > b:
            w[b - a:] = 1 - np.linspace(0, 1, end - b, endpoint=False)
        tracks[e["kind"]][a:end] += x[a:end] * w[:, None]
    for k, v in tracks.items():
        audio.write_flac(stems_dir / f"taiko_{k}.flac", v, sr)
