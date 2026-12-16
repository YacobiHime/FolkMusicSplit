"""打物 → 太鼓 / 手平鉦。

spectral 方式（M1 の暫定）: 手平鉦は「高い周波数で、長く響く（調波的な）成分」、太鼓はそれ以外とみなす。
  1. 打物のスペクトログラムを HPSS で持続成分 H と打撃成分 P に分ける
  2. 鉦のマスク = H/(H+P) × 高域の重み（cutoff_hz を中心とするなだらかな立ち上がり）
  3. 鉦 = マスクをかけて戻した音、太鼓 = 打物 − 鉦（合計は必ず打物に戻る）
太鼓の胴鳴り（数百 Hz 以下）は高域の重みでほぼ 0 になるので、太鼓に残る。
DrumSep などモデルによる方式は、保存会の単独録音で比べてから足す（docs/design.md §4.1）。
"""
from __future__ import annotations

import numpy as np

DEFAULTS = {"n_fft": 4096, "hop": 1024, "cutoff_hz": 1800.0, "width_hz": 400.0, "hpss_margin": 1.0}


def spectral_split(perc: np.ndarray, sr: int, **params) -> tuple[np.ndarray, np.ndarray]:
    """perc: (frames, channels) → (taiko, kane)。taiko + kane == perc。"""
    import librosa

    p = {**DEFAULTS, **params}
    n_fft, hop = p["n_fft"], p["hop"]
    frames = perc.shape[0]
    specs = [librosa.stft(perc[:, c], n_fft=n_fft, hop_length=hop) for c in range(perc.shape[1])]
    mag = np.mean([np.abs(s) for s in specs], axis=0)
    H, P = librosa.decompose.hpss(mag, margin=p["hpss_margin"])
    sustained = H / (H + P + 1e-10)
    freqs = librosa.fft_frequencies(sr=sr, n_fft=n_fft)
    high = 1.0 / (1.0 + np.exp(-(freqs - p["cutoff_hz"]) / p["width_hz"]))
    mask = sustained * high[:, None]
    kane = np.stack([librosa.istft(s * mask, hop_length=hop, length=frames) for s in specs], axis=1)
    kane = kane.astype(np.float32)
    taiko = (perc - kane).astype(np.float32)
    return taiko, kane


METHODS = {"spectral": spectral_split}
