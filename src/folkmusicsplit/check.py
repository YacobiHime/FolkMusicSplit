"""分離の出力の検証。

- manifest.json があり、鳴っていたパートのファイルが揃っている
- 全ファイルが原曲と同じ長さ
- 鳴っていたパートが無音でない（一番大きい1秒間が -60 dBFS より大きい）
- 省いたパートのファイルが残っていない
- 鳴っていたパート（FLAC）+ 残り = 原曲（共通ゲイン込み）。差が -60 dB 以下
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from . import audio

SUM_LIMIT_DB = -60.0
SILENT_DBFS = -60.0


def check(out_dir: str | Path) -> tuple[list[str], dict]:
    out = Path(out_dir)
    problems: list[str] = []
    info: dict = {}
    mpath = out / "manifest.json"
    if not mpath.exists():
        return [f"manifest.json がありません: {mpath}"], info
    man = json.loads(mpath.read_text())
    original, sr = audio.read(out / "work" / "original.wav")
    rest, _ = audio.read(out / "work" / "rest.wav")
    frames = original.shape[0]
    gain = 10 ** (man["global_gain_db"] / 20)
    total = rest * gain
    for p, pi in man["parts"].items():
        f = out / "stems" / f"{p}.flac"
        if not pi["kept"]:
            if f.exists():
                problems.append(f"省いたパートのファイルが残っています: {f.name}")
            continue
        if not f.exists():
            problems.append(f"ファイルがありません: {f}")
            continue
        a, fsr = audio.read(f)
        if fsr != sr or a.shape[0] != frames:
            problems.append(f"{p}: 長さ・サンプルレートが原曲と違います（{a.shape[0]} / {frames}）")
            continue
        loud = audio.loudest_window_dbfs(a, sr)
        if loud <= SILENT_DBFS:
            problems.append(f"{p}: 無音です（{loud:.1f} dBFS）")
        total = total + a
    if rest.shape[0] != frames:
        problems.append("work/rest.wav の長さが原曲と違います")
    else:
        ref = original * gain
        err = np.sqrt(np.mean((total - ref) ** 2, dtype=np.float64))
        base = np.sqrt(np.mean(ref ** 2, dtype=np.float64))
        diff_db = 20 * np.log10(err / base) if err > 0 else -np.inf
        info["sum_diff_db"] = round(float(diff_db), 1)
        if diff_db > SUM_LIMIT_DB:
            problems.append(f"パートの合計が原曲と一致しません（差 {diff_db:.1f} dB）")
    info["kept"] = [p for p, pi in man["parts"].items() if pi["kept"]]
    info["absent"] = man["detection"]["absent"]
    return problems, info
