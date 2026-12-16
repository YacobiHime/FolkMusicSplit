"""外部（Web サイト・ワーカーなど）から呼び出す安定した Python API。"""
from __future__ import annotations

import json
import subprocess
from importlib import resources
from pathlib import Path
from typing import Callable

from .errors import GpuMemoryError, InputError

Progress = Callable[[dict], None]

_STEP_FRAC: dict[tuple[str, str], float] = {
    ("convert", "start"): 0.02,
    ("convert", "skip"): 0.08,
    ("convert", "done"): 0.08,
    ("voice", "start"): 0.10,
    ("voice", "skip"): 0.30,
    ("voice", "done"): 0.30,
    ("wind", "start"): 0.32,
    ("wind", "skip"): 0.52,
    ("wind", "done"): 0.52,
    ("percussion", "start"): 0.54,
    ("percussion", "skip"): 0.72,
    ("percussion", "done"): 0.72,
    ("percussion_split", "start"): 0.74,
    ("percussion_split", "skip"): 0.90,
    ("percussion_split", "done"): 0.90,
    ("detect", "done"): 0.95,
    ("export", "done"): 1.00,
    ("taiko.onsets", "start"): 0.10,
    ("taiko.video", "start"): 0.30,
    ("taiko.strokes", "start"): 0.60,
    ("taiko.recover", "start"): 0.75,
    ("taiko.split", "start"): 0.88,
    ("taiko", "done"): 1.00,
    ("score.midi", "start"): 0.10,
    ("score.musicxml", "start"): 0.25,
    ("score.pdf", "start"): 0.45,
    ("reference.align", "start"): 0.60,
    ("reference.compare_pdf", "start"): 0.75,
    ("reference.score_format", "start"): 0.88,
    ("reference", "done"): 0.96,
    ("score", "done"): 1.00,
}


class _ProgressScaler:
    def __init__(self, emit: Progress | None, lo: float = 0.0, hi: float = 1.0):
        self._emit = emit
        self._lo = lo
        self._hi = hi
        self._last = lo

    def __call__(self, ev: dict) -> None:
        if self._emit is None:
            return
        local = _STEP_FRAC.get((str(ev.get("step", "")), str(ev.get("status", ""))))
        if local is None:
            frac = self._last
        else:
            frac = round(self._lo + (self._hi - self._lo) * local, 3)
            if frac < self._last:
                frac = self._last
        self._last = frac
        self._emit({**ev, "fraction": frac})


def separate(
    input_path: str | Path,
    out_dir: str | Path,
    *,
    ensemble: list[str] | None = None,
    detect: bool = True,
    device: str | None = None,
    force: bool = False,
    progress: Progress | None = None,
) -> dict:
    """音声・動画を 4 パート（唄・太鼓・笛・手平鉦）に分離し、`manifest.json` の内容を返す。"""
    from .pipeline import run as run_separate
    from .separators import is_cuda_oom
    from .settings import default_config

    cfg: dict = {}
    if device is not None:
        cfg["device"] = device
    if not detect:
        cfg["detection"] = {**default_config()["detection"], "enabled": False}

    emit = _ProgressScaler(progress, 0.0, 1.0)
    try:
        return run_separate(input_path, out_dir, config=cfg, ensemble=ensemble, force=force, progress=emit)
    except Exception as e:
        if is_cuda_oom(e):
            raise GpuMemoryError(f"GPU メモリ不足: {e}") from e
        raise


def analyze_taiko(
    out_dir: str | Path,
    *,
    video: str | Path | None = None,
    face: str | None = None,
    visible_face: str = "right",
    stick_side: str = "left",
    progress: Progress | None = None,
) -> dict:
    """`out_dir/stems/taiko.flac` を解析し、`events.json` の内容を返す。"""
    from .taiko import run as run_taiko

    emit = _ProgressScaler(progress, 0.0, 1.0)
    vpath = None if video is None else str(video)
    return run_taiko(out_dir, video=vpath, face=face, visible_face=visible_face, stick_side=stick_side, progress=emit)


def make_score(
    out_dir: str | Path,
    *,
    reference: str | Path | None = None,
    title: str | None = None,
    order: str | None = None,
    progress: Progress | None = None,
) -> dict:
    """`out_dir/events.json` から MIDI・MusicXML・PDF（参照楽譜があれば比較・楽譜形式も）を作る。"""
    from .notation import score as run_score

    emit = _ProgressScaler(progress, 0.0, 1.0)
    return run_score(out_dir, title=title, reference=reference, order=order, progress=emit)


def run_all(
    input_path: str | Path,
    out_dir: str | Path,
    *,
    ensemble: list[str] | None = None,
    detect: bool = True,
    device: str | None = None,
    force: bool = False,
    video: str | Path | None = None,
    face: str | None = None,
    visible_face: str = "right",
    stick_side: str = "left",
    reference: str | Path | None = None,
    title: str | None = None,
    order: str | None = None,
    progress: Progress | None = None,
) -> dict:
    """分離 → 太鼓の解析 → 楽譜化をまとめて実行する。太鼓が鳴っていない場合は後の 2 段を飛ばす。"""
    from .notation import score as run_score
    from .pipeline import run as run_separate
    from .separators import is_cuda_oom
    from .settings import default_config
    from .taiko import run as run_taiko

    cfg: dict = {}
    if device is not None:
        cfg["device"] = device
    if not detect:
        cfg["detection"] = {**default_config()["detection"], "enabled": False}

    emit_sep = _ProgressScaler(progress, 0.0, 0.80)
    try:
        man = run_separate(input_path, out_dir, config=cfg, ensemble=ensemble, force=force, progress=emit_sep)
    except Exception as e:
        if is_cuda_oom(e):
            raise GpuMemoryError(f"GPU メモリ不足: {e}") from e
        raise

    if not man["parts"].get("taiko", {}).get("kept"):
        if progress is not None:
            progress({"step": "all", "status": "done", "skipped_taiko": True, "fraction": 1.0})
        return {"manifest": man, "events": None, "score": None, "skipped_taiko": True}

    emit_taiko = _ProgressScaler(progress, 0.80, 0.95)
    resolved_video = str(video) if video is not None else (str(input_path) if face else None)
    ev = run_taiko(
        out_dir,
        video=resolved_video,
        face=face,
        visible_face=visible_face,
        stick_side=stick_side,
        progress=emit_taiko,
    )

    emit_score = _ProgressScaler(progress, 0.95, 1.00)
    sc = run_score(out_dir, title=title, reference=reference, order=order, progress=emit_score)
    return {"manifest": man, "events": ev, "score": sc, "skipped_taiko": False}


def extract_frame(video: str | Path, out_png: str | Path, *, time: float | None = None) -> dict:
    """動画から 1 コマを PNG として書き出し、時刻と元の幅・高さを返す。"""
    vpath = Path(video)
    if not vpath.is_file():
        raise InputError(f"動画が見つかりません: {vpath}")
    try:
        probe_res = subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-select_streams",
                "v:0",
                "-show_entries",
                "stream=width,height,duration",
                "-show_entries",
                "format=duration",
                "-of",
                "json",
                str(vpath),
            ],
            check=True,
            capture_output=True,
            text=True,
        )
        info = json.loads(probe_res.stdout)
    except (subprocess.CalledProcessError, OSError, json.JSONDecodeError) as e:
        raise InputError(f"動画の情報を読めません: {vpath.name}: {e}") from e

    streams = info.get("streams") or []
    if not streams:
        raise InputError(f"映像ストリームがありません: {vpath.name}")
    st = streams[0]
    try:
        width = int(st["width"])
        height = int(st["height"])
    except (KeyError, TypeError, ValueError) as e:
        raise InputError(f"動画のサイズを取得できません: {vpath.name}") from e

    dur_raw = st.get("duration") or (info.get("format") or {}).get("duration")
    duration: float | None = None
    if dur_raw is not None:
        try:
            dval = float(dur_raw)
            if dval > 0:
                duration = dval
        except (TypeError, ValueError):
            pass

    if time is None:
        t = (duration / 3.0) if duration is not None else 0.0
    else:
        t = float(time)
        if t < 0:
            raise InputError(f"--time は 0 以上にしてください: {t}")
        if duration is not None and t > duration:
            raise InputError(f"--time ({t}秒) が動画の長さ ({duration:.2f}秒) を超えています")

    out_path = Path(out_png)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        subprocess.run(
            [
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                "-y",
                "-ss",
                f"{t:.6f}",
                "-i",
                str(vpath),
                "-frames:v",
                "1",
                "-f",
                "image2",
                str(out_path),
            ],
            check=True,
            capture_output=True,
        )
    except (subprocess.CalledProcessError, OSError) as e:
        raise InputError(f"フレームを書き出せません: {e}") from e
    if not out_path.is_file() or out_path.stat().st_size == 0:
        raise InputError(f"フレーム画像を生成できませんでした: {out_path}")

    return {
        "file": str(out_path),
        "time_s": round(t, 3),
        "width": width,
        "height": height,
        "duration_s": round(duration, 3) if duration is not None else None,
    }


def _load_schema(name: str) -> dict:
    repo_schema = Path(__file__).resolve().parents[2] / "schemas" / name
    if repo_schema.is_file():
        return json.loads(repo_schema.read_text(encoding="utf-8"))
    pkg_schema = resources.files("folkmusicsplit").joinpath("schemas", name)
    return json.loads(pkg_schema.read_text(encoding="utf-8"))


def _fallback_validate(doc: dict, schema: dict, relpath: str) -> list[str]:
    problems: list[str] = []
    for key in schema.get("required", []):
        if key not in doc:
            problems.append(f"{relpath}: 必須項目がありません: {key}")
    expected_schema = (schema.get("properties") or {}).get("schema", {}).get("const")
    if expected_schema and doc.get("schema") != expected_schema:
        problems.append(f"{relpath}: schema が不正です（期待 {expected_schema!r}、実際 {doc.get('schema')!r}）")
    if relpath == "events.json":
        ev_list = ((doc.get("parts") or {}).get("taiko") or {}).get("events") or []
        for idx, ev in enumerate(ev_list):
            if ev.get("kind") not in ("right", "left", "rim"):
                problems.append(f"{relpath}: events[{idx}].kind が不正です: {ev.get('kind')!r}")
                break
    elif relpath == "score/compare.json":
        mode = (doc.get("reference") or {}).get("unfold_mode")
        if mode not in ("auto", "explicit"):
            problems.append(f"{relpath}: reference.unfold_mode が不正です: {mode!r}")
    return problems


def validate(out_dir: str | Path) -> list[str]:
    """`out_dir` 内の JSON（manifest / events / compare）を Schema と照合し、問題の文字列一覧を返す。"""
    out = Path(out_dir)
    targets = [
        ("manifest.json", "manifest.schema.json"),
        ("events.json", "events.schema.json"),
        ("score/compare.json", "compare.schema.json"),
    ]
    found = [(rel, out / rel, sch) for rel, sch in targets if (out / rel).is_file()]
    if not found:
        return [f"検証対象の JSON がありません: {out}"]

    try:
        from jsonschema import Draft202012Validator
    except ImportError:
        Draft202012Validator = None  # type: ignore[assignment]

    problems: list[str] = []
    for rel, path, schema_name in found:
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as e:
            problems.append(f"{rel}: JSON を読めません: {e}")
            continue
        if not isinstance(doc, dict):
            problems.append(f"{rel}: JSON のルートがオブジェクトではありません")
            continue

        schema = _load_schema(schema_name)
        if Draft202012Validator is not None:
            v = Draft202012Validator(schema)
            for err in sorted(v.iter_errors(doc), key=lambda x: list(x.path)):
                loc = ".".join(str(p) for p in err.path) or "(root)"
                problems.append(f"{rel}: {loc}: {err.message}")
        else:
            problems.extend(_fallback_validate(doc, schema, rel))
    return problems


__all__ = [
    "GpuMemoryError",
    "InputError",
    "analyze_taiko",
    "extract_frame",
    "make_score",
    "run_all",
    "separate",
    "validate",
]
