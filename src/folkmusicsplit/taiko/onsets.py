"""太鼓の打点の検出と、打点ごとの特徴。"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np


@dataclass
class Hits:
    time: np.ndarray        # 秒
    level_db: np.ndarray    # 直後 50ms の RMS（dBFS）
    modes: np.ndarray       # (n, 6): 約100/170/250Hz 付近の共鳴の周波数と強さ [f1, a1, f2, a2, f3, a3]


def onset_envelope(y: np.ndarray, sr: int, hop: int, fmax: float | None = None) -> np.ndarray:
    import librosa

    kw = {"fmax": fmax} if fmax else {}
    return librosa.onset.onset_strength(y=y, sr=sr, hop_length=hop, lag=1, max_size=1, **kw)


def normalize_envelope(env: np.ndarray, cap_p99: float | None = 3.0) -> np.ndarray:
    """立ち上がりの強さを 0〜1 程度にそろえる。最大値で割るが、割る値は「99% 点の cap_p99 倍」までにする。
    ひときわ大きな打点が少しあるだけで、ほかの打点が閾値（delta）に届かなくなるのを防ぐ
    （2台の太鼓が鳴る録音で、既定のままでは打点が半分しか拾えなかった）。cap_p99=None なら最大値で割る。"""
    e = env - env.min()
    s = float(e.max())
    if cap_p99:
        s = min(s, cap_p99 * float(np.percentile(e, 99)))
    return e / s if s > 0 else e


def detect(y: np.ndarray, sr: int, hop: int = 128, delta: float = 0.07, wait: int = 8,
           min_level_db: float = -38.0, cap_p99: float | None = 3.0) -> Hits:
    import librosa

    env = normalize_envelope(onset_envelope(y, sr, hop), cap_p99)
    fr = librosa.onset.onset_detect(onset_envelope=env, sr=sr, hop_length=hop, backtrack=False,
                                    units="frames", delta=delta, wait=wait, normalize=False)
    t = librosa.frames_to_time(fr, sr=sr, hop_length=hop)
    n50 = int(0.05 * sr)
    lv = np.array([20 * np.log10(np.sqrt(np.mean(y[int(x * sr):int(x * sr) + n50] ** 2)) + 1e-9) for x in t])
    keep = lv > min_level_db
    t, lv = t[keep], lv[keep]
    return Hits(t, lv, resonance_modes(y, sr, t))


def resonance_modes(y: np.ndarray, sr: int, t: np.ndarray) -> np.ndarray:
    """打点から次の打点の直前まで（最大 0.25 秒）の、3つの共鳴の周波数（放物線補間）と強さ（dB）。"""
    N = 1 << 15 if sr <= 24000 else 1 << 16
    fr = np.fft.rfftfreq(N, 1 / sr)
    bands = [(80, 125), (140, 210), (215, 300)]
    out = np.zeros((len(t), 6))
    for k, ti in enumerate(t):
        nxt = t[k + 1] if k + 1 < len(t) else ti + 0.5
        L = max(min(nxt - ti - 0.01, 0.25), 0.03)
        a = int((ti + 0.005) * sr)
        seg = y[a:a + int(L * sr)]
        if len(seg) < 16:
            continue
        sp = np.abs(np.fft.rfft(seg * np.hanning(len(seg)), N)) + 1e-12
        for b, (lo, hi) in enumerate(bands):
            m = np.where((fr > lo) & (fr < hi))[0]
            i = m[np.argmax(sp[m])]
            al, be, ga = np.log(sp[i - 1:i + 2])
            den = al - 2 * be + ga
            off = 0.5 * (al - ga) / den if den != 0 else 0.0
            out[k, 2 * b] = fr[i] + off * (fr[1] - fr[0])
            out[k, 2 * b + 1] = 20 * np.log10(sp[i])
    return out
