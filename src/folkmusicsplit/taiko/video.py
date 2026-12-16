"""映像から「見えている面にバチが当たっているか」を測る。

利用者が、見えている面の円（中心 x, y と半径 r。元の動画の画素）と、バチが入ってくる側（left / right）を指定する。
円の下半分のうちバチが入ってくる側（萩荘ではバチは面の左下から入る）を見て、
各フレームで「背景（全体の中央値）から大きく変わった画素の割合」を出す。打点のフレームでこれが大きければ接触あり。
"""
from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass

import numpy as np


@dataclass
class Face:
    cx: float
    cy: float
    r: float
    stick_side: str = "left"     # バチが入ってくる側（画面上の左右）

    @classmethod
    def parse(cls, text: str, stick_side: str = "left") -> "Face":
        try:
            cx, cy, r = (float(v) for v in text.split(","))
        except ValueError as e:
            raise ValueError(f"--face は 'x,y,r' の形で指定します: {text!r}") from e
        return cls(cx, cy, r, stick_side)


def probe(path: str) -> tuple[int, int, float]:
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                          "stream=width,height,avg_frame_rate", "-of", "json", path],
                         check=True, capture_output=True, text=True).stdout
    st = json.loads(out)["streams"][0]
    num, den = st["avg_frame_rate"].split("/")
    return int(st["width"]), int(st["height"]), float(num) / float(den)


def contact_series(path: str, face: Face, width: int = 480, diff_threshold: float = 45) -> tuple[np.ndarray, float]:
    """フレームごとの接触の指標（変化した画素の割合）と fps。"""
    W, H, fps = probe(path)
    s = width / W
    h = int(round(H * s / 2) * 2)
    cx, cy, r = face.cx * s, face.cy * s, face.r * s
    r_in = r * 0.9                                      # 縁の枠を避ける
    # 見る範囲: 円の下半分（中心より少し上から）で、バチが入ってくる側（中心を少し越えるところまで）
    y0 = int(max(cy - 0.08 * r_in, 0))
    y1 = int(min(cy + r_in, h - 1))
    if face.stick_side == "left":
        x0, x1 = int(max(cx - r_in, 0)), int(min(cx + 0.17 * r_in, width - 1))
    else:
        x0, x1 = int(max(cx - 0.17 * r_in, 0)), int(min(cx + r_in, width - 1))
    bw, bh = x1 - x0 + 1, y1 - y0 + 1
    if bw < 4 or bh < 4:
        raise ValueError("面の円が画面の外にあります")
    cmd = ["ffmpeg", "-nostdin", "-v", "error", "-i", path, "-vf",
           f"scale={width}:{h},crop={bw}:{bh}:{x0}:{y0}", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    raw = subprocess.run(cmd, check=True, capture_output=True).stdout
    V = np.frombuffer(raw, np.uint8).reshape(-1, bh, bw, 3)
    yy, xx = np.mgrid[y0:y1 + 1, x0:x1 + 1]
    region = (xx - cx) ** 2 + (yy - cy) ** 2 < r_in ** 2
    px = V[:, region].astype(np.int16)                  # (frames, pixels, 3)
    bg = np.median(px[::15], axis=0)
    series = (np.abs(px - bg).sum(axis=2) > diff_threshold).mean(axis=1)
    return series.astype(np.float32), fps


def at(series: np.ndarray, fps: float, t: np.ndarray, lag: int = 0, spread: int = 1) -> np.ndarray:
    """時刻 t の前後 spread フレームの最大値。"""
    f = np.round(np.asarray(t) * fps).astype(int) + lag
    out = np.zeros(len(f), dtype=np.float32)
    for i, x in enumerate(f):
        a, b = max(x - spread, 0), min(x + spread + 1, len(series))
        out[i] = series[a:b].max() if b > a else 0.0
    return out


def estimate_lag(series: np.ndarray, fps: float, hit_times: np.ndarray, max_lag: int = 6) -> int:
    """音の打点に対して、接触の指標の平均が最大になるフレームのずれ。"""
    lags = list(range(-max_lag, max_lag + 1))
    score = [float(at(series, fps, hit_times, lag, spread=0).mean()) for lag in lags]
    return lags[int(np.argmax(score))]
