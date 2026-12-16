"""拍の追跡と、打点の16分音符グリッドへの当てはめ。"""
from __future__ import annotations

import numpy as np


def track_beats(y: np.ndarray, sr: int, hop: int = 256, start_bpm: float = 105, tightness: float = 400) -> np.ndarray:
    """拍の時刻（秒）。最初と最後の外側にも、端の拍間隔で拍を足す（前後の打点も当てはめられるように）。"""
    import librosa

    env = librosa.onset.onset_strength(y=y, sr=sr, hop_length=hop)
    _, b = librosa.beat.beat_track(onset_envelope=env, sr=sr, hop_length=hop, start_bpm=start_bpm,
                                   tightness=tightness, units="time")
    b = np.asarray(b, dtype=float)
    if len(b) < 4:
        period = 60.0 / start_bpm
        b = np.arange(0.0, len(y) / sr + period, period)
    d0 = np.median(np.diff(b[:8]))
    d1 = np.median(np.diff(b[-8:]))
    return np.r_[b[0] - d0 * np.arange(8, 0, -1), b, b[-1] + d1 * np.arange(1, 12)]


def quantize(times: np.ndarray, beats: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """打点 → (拍の位置（小数）, 16分のグリッド番号（beats[0] の拍頭が 0）)。"""
    pos = np.interp(times, beats, np.arange(len(beats)))
    grid = np.round(pos * 4).astype(int)
    return pos, grid


def slot_time(grid: int, beats: np.ndarray) -> float:
    k, j = divmod(int(grid), 4)
    k = min(max(k, 0), len(beats) - 2)
    return float(beats[k] + (beats[k + 1] - beats[k]) * j / 4)
