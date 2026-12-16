"""M2: 太鼓の解析（打点・縁打ち・左右・面ごとの音）。合成の音と合成の動画だけで動く（ffmpeg は必要）。

合成の太鼓: 右の面は 250Hz、左の面は 266Hz の共鳴（萩荘鶏舞と同じく左がやや高い）、縁打ちは小さなクリック。
合成の動画: 面（円）の左下に、右の面を叩いたフレームだけバチの影を描く。
"""
from __future__ import annotations

import json
import subprocess

import numpy as np
import pytest
import soundfile as sf

from folkmusicsplit import cli, taiko
from folkmusicsplit.taiko import strokes

SR = 44100
BPM = 120.0
FPS = 30
W, H = 320, 180
FACE = (200, 90, 70)          # 動画の画素での面の円 (x, y, r)


def _pattern(n_beats=24, seed=1):
    """8分音符ごとに 右 / 左 / 縁 / 休み を並べる。"""
    rng = np.random.default_rng(seed)
    kinds = rng.choice(["right", "left", "rim", None], size=n_beats * 2, p=[0.45, 0.25, 0.2, 0.1])
    t0, step = 1.0, 60 / BPM / 2
    return [(t0 + i * step, k) for i, k in enumerate(kinds) if k]


def _audio(events, dur):
    t = np.arange(int(SR * dur)) / SR
    y = np.zeros_like(t)
    rng = np.random.default_rng(0)
    for start, kind in events:
        n = (t >= start) & (t < start + 0.25)
        u = t[n] - start
        if kind == "rim":       # 面打ちより 8 dB ほど小さいクリック（萩荘では約 16 dB 小さかった）
            m = u < 0.02
            y[np.where(n)[0][m]] += 0.12 * rng.standard_normal(m.sum())
            continue
        f3 = 250.0 if kind == "right" else 266.0
        y[n] += 0.5 * np.exp(-u * 18) * (0.5 * np.sin(2 * np.pi * 95 * u) + 0.4 * np.sin(2 * np.pi * 175 * u)
                                          + 0.6 * np.sin(2 * np.pi * f3 * u))
        a = n & (t < start + 0.003)
        y[a] += 0.2 * rng.standard_normal(a.sum())
    return np.stack([y, y], axis=1).astype(np.float32)


def _video(events, dur, path):
    n = int(dur * FPS)
    yy, xx = np.mgrid[0:H, 0:W]
    cx, cy, r = FACE
    base = np.full((H, W, 3), 90, np.uint8)
    base[(xx - cx) ** 2 + (yy - cy) ** 2 < r ** 2] = (210, 180, 130)
    hit_frames = {int(round(t * FPS)) for t, k in events if k == "right"}
    frames = np.repeat(base[None], n, axis=0)
    stick = (yy > cy + 10) & (yy < cy + 18) & (xx > cx - 60) & (xx < cx + 5)
    for f in hit_frames:
        for g in (f, f + 1):
            if g < n:
                frames[g][stick] = (40, 30, 20)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
                    "-r", str(FPS), "-i", "-", "-c:v", "ffv1", str(path)], input=frames.tobytes(), check=True)


@pytest.fixture
def song(tmp_path):
    events = _pattern()
    dur = events[-1][0] + 1.5
    out = tmp_path / "out"
    (out / "stems").mkdir(parents=True)
    sf.write(out / "stems" / "taiko.flac", _audio(events, dur), SR, subtype="PCM_16")
    vid = tmp_path / "v.mkv"
    _video(events, dur, vid)
    return out, vid, events


def _match(doc, events):
    ev = [e for e in doc["parts"]["taiko"]["events"] if not e["recovered"]]
    t = np.array([e["time"] for e in ev])
    ok = found = 0
    for start, kind in events:
        i = int(np.argmin(np.abs(t - start)))
        if abs(t[i] - start) < 0.03:
            found += 1
            ok += ev[i]["kind"] == kind
    return found / len(events), ok / len(events)


def test_with_video(song):
    out, vid, events = song
    W_full = W  # 動画は縮めずに解析される幅でも、元の画素で指定する
    doc = taiko.run(out, video=str(vid), face=f"{FACE[0]},{FACE[1]},{FACE[2]}", visible_face="right",
                    stick_side="left", config={"video": {**taiko.default_config()["taiko"]["video"], "width": W_full}})
    found, correct = _match(doc, events)
    assert found > 0.97
    assert correct > 0.95
    assert doc["parts"]["taiko"]["rim"]["threshold_db"] is not None
    assert doc["parts"]["taiko"]["source"]["video"]["lag_frames"] in (-1, 0, 1)
    for k in ("right", "left", "rim"):
        assert (out / "stems" / f"taiko_{k}.flac").exists()
    saved = json.loads((out / "events.json").read_text())
    assert saved["schema"] == "folkmusicsplit.events/1"


def test_without_video_uses_resonance(song):
    out, _, events = song
    doc = taiko.run(out)
    found, correct = _match(doc, events)
    assert found > 0.97
    assert correct > 0.9
    assert all(e["source"] == "audio" for e in doc["parts"]["taiko"]["events"])
    assert not any(e["recovered"] for e in doc["parts"]["taiko"]["events"])


def test_split_faces_adds_up(song):
    out, _, _ = song
    taiko.run(out)
    x, _ = sf.read(out / "stems" / "taiko.flac")
    parts = sum(sf.read(out / "stems" / f"taiko_{k}.flac")[0] for k in ("right", "left", "rim"))
    first = int(min(e["time"] for e in json.loads((out / "events.json").read_text())["parts"]["taiko"]["events"]) * SR) - int(0.01 * SR)
    err = np.sqrt(np.mean((parts[first:] - x[first:]) ** 2)) / np.sqrt(np.mean(x[first:] ** 2))
    assert err < 1e-3          # クロスフェードなので、足せば元に戻る（PCM16 の丸め分だけ違う）


def test_split_rim_needs_a_gap():
    lv = np.r_[np.full(50, -13.0), np.full(20, -29.0)] + np.random.default_rng(0).normal(0, 1, 70)
    is_rim, info = strokes.split_rim(lv)
    assert is_rim.sum() == 20 and info["gap_db"] > 10
    is_rim, info = strokes.split_rim(np.random.default_rng(0).normal(-13, 1.5, 70))
    assert not is_rim.any() and info["threshold_db"] is None


def test_cli_taiko_errors(tmp_path):
    assert cli.main(["taiko", str(tmp_path)]) == cli.EXIT_BAD_INPUT              # 太鼓のパートがない
    (tmp_path / "stems").mkdir()
    sf.write(tmp_path / "stems" / "taiko.flac", np.zeros((SR, 2)), SR)
    assert cli.main(["taiko", str(tmp_path), "--video", "x.mp4"]) == cli.EXIT_BAD_INPUT   # --face がない
