"""4パート（唄・太鼓・笛・手平鉦）の分離。

流れ（catalog.yaml の separation の順）:
  convert   入力（音声・動画）→ work/original.wav（44.1kHz ステレオ float32）
  voice     残り → 唄（モデルの vocals）。新しい残り = 残り − 唄
  wind      残り → 笛（woodwind）
  percussion 残り → 打物（drums）
  percussion_split 打物 → 太鼓 / 手平鉦（片方を引き算で作る）
  detect    鳴っていないパートを残りへ戻す（太鼓・鉦の片方なら、もう片方へ）。--ensemble 指定時は判定しない
  export    stems/<part>.flac（鳴っていたパートだけ、PCM16）と manifest.json

どのパートも「残り」から引き算で取り出すので、鳴っていたパート + work/rest.wav = 原曲 が常に成り立つ。
ステップの出力が揃っていて、入力・モデル・設定が前回と同じならスキップする（途中から再開できる）。
YacobiHime/stem-splitter の pipeline/run.py の考え方を、4パート用に書き直した（UPSTREAM.md）。
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import time
from pathlib import Path
from typing import Callable

import numpy as np

from . import __version__, audio
from .percussion_split import METHODS as SPLIT_METHODS
from .settings import catalog, default_config, model_dir, part_ids

Progress = Callable[[dict], None]
SCHEMA = "folkmusicsplit.manifest/1"


class InputError(ValueError):
    pass


def _sig_hash(sig: dict) -> str:
    return hashlib.sha256(json.dumps(sig, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]


class Work:
    def __init__(self, out: Path):
        self.out = Path(out)
        self.dir = self.out / "work"
        self.dir.mkdir(parents=True, exist_ok=True)
        self.state_path = self.dir / "state.json"
        self.state = json.loads(self.state_path.read_text()) if self.state_path.exists() else {"steps": {}}

    def wav(self, name: str) -> Path:
        return self.dir / f"{name}.wav"

    def fresh(self, step: str, sig: dict, outputs: list[str], force: bool) -> bool:
        rec = self.state["steps"].get(step)
        return (not force and rec is not None and rec.get("signature") == _sig_hash(sig)
                and all(self.wav(o).exists() for o in outputs))

    def record(self, step: str, sig: dict, **info):
        self.state["steps"][step] = {"signature": _sig_hash(sig), **info}
        tmp = self.state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.state, indent=2, ensure_ascii=False))
        os.replace(tmp, self.state_path)


def _vram_peak_mib():
    try:
        import torch
        if torch.cuda.is_available():
            return round(torch.cuda.max_memory_allocated() / 2**20)
    except ImportError:
        pass
    return None


def _vram_reset():
    try:
        import torch
        if torch.cuda.is_available():
            torch.cuda.reset_peak_memory_stats()
    except ImportError:
        pass


def plan_steps(wanted: list[str]) -> list[dict]:
    """catalog の手順のうち、必要なものだけを返す。各手順に最終的に作るパートを付ける。"""
    steps = []
    for st in catalog()["separation"]:
        if "take" in st:
            targets = list(st["take"].values())
            finals = [t for t in targets if t in part_ids()]
            needs = finals if finals else [p for p in ("taiko", "kane")]   # percussion は太鼓・鉦のため
            if any(p in wanted for p in needs):
                steps.append(st)
        elif st["step"] == "percussion_split":
            if any(p in wanted for p in st["produce"]):
                steps.append(st)
    return steps


def run(input_path: str | Path, out_dir: str | Path, *, config: dict | None = None,
        ensemble: list[str] | None = None, force: bool = False, loader=None,
        progress: Progress | None = None) -> dict:
    cfg = {**default_config(), **(config or {})}
    sr = int(cfg["sample_rate"])
    emit = progress or (lambda e: None)
    src = Path(input_path)
    if not src.is_file():
        raise InputError(f"入力がありません: {src}")
    all_parts = part_ids()
    if ensemble is not None:
        bad = [p for p in ensemble if p not in all_parts]
        if bad:
            raise InputError(f"知らないパート: {bad}（使えるのは {all_parts}）")
    wanted = list(ensemble) if ensemble is not None else all_parts
    work = Work(Path(out_dir))
    cat = catalog()
    timings = {}

    # ---- convert
    st = src.stat()
    sig = {"src": os.fspath(src.resolve()), "size": st.st_size, "mtime": st.st_mtime, "sr": sr}
    emit({"step": "convert", "status": "start"})
    if work.fresh("convert", sig, ["original"], force):
        emit({"step": "convert", "status": "skip"})
    else:
        t = time.time()
        try:
            audio.convert_to_wav(src, work.wav("original"), sr)
        except Exception as e:
            raise InputError(f"音声として読めません: {src.name}: {e}") from e
        work.record("convert", sig, time_s=round(time.time() - t, 2))
        emit({"step": "convert", "status": "done"})
    original, _ = audio.read(work.wav("original"))
    frames = original.shape[0]
    if frames == 0:
        raise InputError("音声が空です")
    chain = _sig_hash(sig)

    # ---- model steps
    loader = loader or _default_loader(cfg)
    rest_name = "original"
    produced: dict[str, str] = {}     # part or intermediate → work file name
    for stp in plan_steps(wanted):
        name = stp["step"]
        if "take" in stp:
            model = stp["model"]
            (stem, target), = stp["take"].items()
            new_rest = f"rest_after_{name}"
            sig = {"chain": chain, "model": model, "sha256": cat["models"][model]["sha256"], "stem": stem, "input": rest_name}
            emit({"step": name, "status": "start", "model": model})
            if work.fresh(name, sig, [target, new_rest], force):
                emit({"step": name, "status": "skip"})
            else:
                mix, _ = audio.read(work.wav(rest_name))
                _vram_reset()
                t = time.time()
                sep = loader(model)
                try:
                    res = sep.separate(mix, [stem])
                finally:
                    sep.close()
                if stem.lower() not in res:
                    raise RuntimeError(f"{model} が {stem} を返しませんでした（返したもの: {list(res)}）")
                part = audio.fit_length(res[stem.lower()], frames)
                audio.write(work.wav(target), part, sr)
                audio.write(work.wav(new_rest), mix - part, sr)
                work.record(name, sig, model=model, time_s=round(time.time() - t, 2), vram_peak_mib=_vram_peak_mib())
                emit({"step": name, "status": "done"})
            produced[target] = target
            rest_name = new_rest
            chain = _sig_hash(sig)
            timings[name] = work.state["steps"][name].get("time_s")
        else:   # percussion_split
            method = stp.get("method", "spectral")
            params = stp.get("params", {})
            want = [p for p in stp["produce"] if p in wanted]
            sig = {"chain": chain, "method": method, "params": params, "want": want}
            if method == "drumsep":
                sig.update(model=stp["model"], sha256=cat["models"][stp["model"]]["sha256"], kane_stems=stp["kane_stems"])
            emit({"step": name, "status": "start", "method": method})
            if work.fresh(name, sig, want, force):
                emit({"step": name, "status": "skip"})
            else:
                t = time.time()
                perc, _ = audio.read(work.wav("percussion"))
                if want == ["taiko", "kane"] and method == "drumsep":
                    _vram_reset()
                    sep = loader(stp["model"])
                    try:
                        res = sep.separate(perc, list(stp["kane_stems"]))
                    finally:
                        sep.close()
                    missing = [k for k in stp["kane_stems"] if k.lower() not in res]
                    if missing:
                        raise RuntimeError(f"{stp['model']} が {missing} を返しませんでした（返したもの: {list(res)}）")
                    kane = sum(audio.fit_length(res[k.lower()], frames) for k in stp["kane_stems"]).astype(np.float32)
                    audio.write(work.wav("taiko"), perc - kane, sr)
                    audio.write(work.wav("kane"), kane, sr)
                elif want == ["taiko", "kane"]:
                    taiko, kane = SPLIT_METHODS[method](perc, sr, **params)
                    audio.write(work.wav("taiko"), taiko, sr)
                    audio.write(work.wav("kane"), kane, sr)
                else:
                    audio.write(work.wav(want[0]), perc, sr)
                work.record(name, sig, method=method, time_s=round(time.time() - t, 2),
                            vram_peak_mib=_vram_peak_mib() if method == "drumsep" else None)
                emit({"step": name, "status": "done"})
            produced.pop("percussion", None)
            for p in want:
                produced[p] = p
            chain = _sig_hash(sig)
            timings[name] = work.state["steps"][name].get("time_s")

    # ---- detect（鳴っていないパートを残りへ戻す）
    det_cfg = cfg.get("detection", {})
    parts = {p: audio.read(work.wav(produced[p]))[0] for p in all_parts if p in produced}
    rules = {p: detection_rule(det_cfg, p) for p in parts}
    share = {p: round(active_share(parts[p], original, sr, rules[p]), 1) for p in parts}
    detect_on = ensemble is None and det_cfg.get("enabled", True)
    absent = [p for p in parts if detect_on and share[p] < rules[p]["min_ratio"] * 100]
    kept = [p for p in parts if p not in absent]
    # 打物から分けた太鼓・鉦の片方が鳴っていなければ、その音はもう片方のもの（例: 鉦の無い演目で
    # DrumSep が鉦として取り出した縁打ちの音は太鼓へ戻す）。両方とも無ければ残りへ戻す。
    merged = {}
    siblings = next((s["produce"] for s in catalog()["separation"] if s["step"] == "percussion_split"), [])
    rest, _ = audio.read(work.wav(rest_name))
    for p in absent:
        sib = next((q for q in siblings if q != p and q in kept), None) if p in siblings else None
        if sib:
            parts[sib] = parts[sib] + parts[p]
            merged[p] = sib
        else:
            rest = rest + parts[p]
    audio.write(work.wav("rest"), rest, sr)
    emit({"step": "detect", "status": "done", "kept": kept, "absent": absent})

    # ---- export
    peak = max([float(np.max(np.abs(parts[p]))) for p in kept] + [0.0])
    limit = 10 ** (-0.1 / 20)       # PCM16 で丸めてもクリップしない余裕
    gain = min(1.0, limit / peak) if peak > 0 else 1.0
    stems_dir = work.out / "stems"
    stems_dir.mkdir(exist_ok=True)
    for f in stems_dir.glob("*.flac"):
        if f.stem not in kept:
            f.unlink()          # 前回は鳴っていたが今回は省いたパート
    part_info = {}
    for p in all_parts:
        info = {"label": cat["parts"][p]["label"], "requested": p in wanted, "kept": p in kept,
                "share_pct": share.get(p)}
        if p in kept:
            audio.write_flac(stems_dir / f"{p}.flac", parts[p] * gain, sr)
            info.update(file=f"stems/{p}.flac", **audio.stats(parts[p] * gain))
        part_info[p] = info

    used = [s["model"] for s in plan_steps(wanted) if "take" in s]
    split_step = next((s for s in plan_steps(wanted) if s["step"] == "percussion_split"), None)
    if split_step and split_step.get("method") == "drumsep" and all(p in wanted for p in split_step["produce"]):
        used.append(split_step["model"])
    manifest = {
        "schema": SCHEMA,
        "tool": {"name": "folkmusicsplit", "version": __version__},
        "created_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "input": {"name": src.name, "duration_s": round(frames / sr, 3), "sample_rate": sr, "frames": frames},
        "ensemble": {"requested": ensemble, "detection": detect_on},
        "parts": part_info,
        "detection": {"rules": rules, "share_pct": share, "absent": absent, "merged_into": merged},
        "global_gain_db": round(20 * np.log10(gain), 4),
        "residual": "work/rest.wav（どのパートにも入らなかった音と、省いたパート。全パート + これ = 原曲）",
        "models": [{"name": m, "role": cat["models"][m]["role"], "sha256": cat["models"][m]["sha256"],
                    "license": cat["models"][m]["license"], "source": cat["models"][m]["source"]} for m in used],
        "percussion_split": next((s.get("method", "spectral") for s in plan_steps(wanted) if s["step"] == "percussion_split"), None),
        "steps": {k: v for k, v in work.state["steps"].items()},
    }
    tmp = work.out / "manifest.json.tmp"
    tmp.write_text(json.dumps(manifest, indent=2, ensure_ascii=False))
    os.replace(tmp, work.out / "manifest.json")
    emit({"step": "export", "status": "done", "kept": kept})
    return manifest


def detection_rule(det_cfg: dict, part: str) -> dict:
    """パートの判定条件（全体の既定 + パートごとの上書き）。"""
    base = {"within_db": float(det_cfg.get("within_db", 15)), "min_ratio": float(det_cfg.get("min_ratio", 0.05)),
            "highpass_hz": None}
    over = (det_cfg.get("parts") or {}).get(part, {})
    return {**base, **{k: v for k, v in over.items() if k in base}}


def active_share(part: np.ndarray, original: np.ndarray, sr: int, rule: dict) -> float:
    """原曲の音が大きい区間のうち、パートが原曲から within_db 以内で聞こえている割合（%）。
    highpass_hz があれば、両方をその周波数より上だけにして比べる。"""
    if rule.get("highpass_hz"):
        from scipy.signal import butter, sosfiltfilt

        sos = butter(4, float(rule["highpass_hz"]), "highpass", fs=sr, output="sos")
        part = sosfiltfilt(sos, part, axis=0)
        original = sosfiltfilt(sos, original, axis=0)
    return audio.active_share(part, original, sr, -float(rule["within_db"]))


def _default_loader(cfg):
    from .separators import PymssLoader

    return PymssLoader(model_dir(cfg), cfg.get("device", "cuda"))
