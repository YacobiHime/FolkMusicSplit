"""モデル重みの取得と照合。

重みは Git に入れない。取得の方法は2つ:
  1. 既存の置き場所（例: ~/music_split_server/models）から読み取り専用でコピーする（--from）
  2. pymss のカタログから配布元（HuggingFace ミラー）を使ってダウンロードする（分離の extra が必要）
どちらも catalog.yaml に記録した sha256 と照合し、一致しなければ失敗する。
"""
from __future__ import annotations

import hashlib
import shutil
from dataclasses import dataclass
from pathlib import Path

from .settings import catalog


class ModelError(RuntimeError):
    pass


@dataclass(frozen=True)
class ModelFile:
    model: str          # カタログ上の名前（例: BS-Roformer-SW.ckpt）
    relpath: str        # models/ からの相対パス
    sha256: str


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 22), b""):
            h.update(chunk)
    return h.hexdigest()


def model_files(registry: dict | None = None) -> list[ModelFile]:
    """重みと付随する設定ファイルの一覧。"""
    reg = registry if registry is not None else catalog()["models"]
    out = []
    for name, m in reg.items():
        out.append(ModelFile(name, m["path"], m["sha256"]))
        if m.get("config"):
            out.append(ModelFile(name, m["config"], m["config_sha256"]))
    return out


def verify(model_dir: Path, registry: dict | None = None) -> list[tuple[ModelFile, str]]:
    """各ファイルの状態を返す: ok / missing / mismatch。"""
    result = []
    for f in model_files(registry):
        p = model_dir / f.relpath
        if not p.exists():
            result.append((f, "missing"))
        elif sha256_of(p) != f.sha256:
            result.append((f, "mismatch"))
        else:
            result.append((f, "ok"))
    return result


def _is_within(child: Path, parent: Path) -> bool:
    try:
        child.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def copy_from(source_dir: Path, model_dir: Path, registry: dict | None = None) -> list[str]:
    """source_dir から model_dir へ、照合しながらコピーする。source_dir には何も書き込まない。"""
    source_dir = Path(source_dir)
    model_dir = Path(model_dir)
    if not source_dir.is_dir():
        raise ModelError(f"コピー元がありません: {source_dir}")
    if _is_within(model_dir, source_dir) or _is_within(source_dir, model_dir):
        raise ModelError("コピー元とコピー先が重なっています（コピー元に書き込まないため拒否します）")
    done = []
    for f in model_files(registry):
        dst = model_dir / f.relpath
        if dst.exists() and sha256_of(dst) == f.sha256:
            done.append(f"{f.relpath}: 取得済み")
            continue
        src = source_dir / f.relpath
        if not src.exists():
            raise ModelError(f"コピー元にありません: {src}")
        if sha256_of(src) != f.sha256:
            raise ModelError(f"コピー元の sha256 が記録と違います: {src}")
        dst.parent.mkdir(parents=True, exist_ok=True)
        tmp = dst.with_name(dst.name + ".part")
        shutil.copyfile(src, tmp)
        if sha256_of(tmp) != f.sha256:
            tmp.unlink()
            raise ModelError(f"コピー後の sha256 が一致しません: {dst}")
        tmp.replace(dst)
        done.append(f"{f.relpath}: コピーしました")
    return done


def download(model_dir: Path, registry: dict | None = None, source: str = "huggingface") -> list[str]:
    """pymss のカタログから取得して照合する（分離の extra が必要）。"""
    try:
        from pymss import download_model
    except ImportError as e:  # pragma: no cover - extra が無い環境
        raise ModelError("ダウンロードには分離の extra が必要です: uv sync --extra separation") from e
    reg = registry if registry is not None else catalog()["models"]
    model_dir = Path(model_dir)
    model_dir.mkdir(parents=True, exist_ok=True)
    for name in reg:
        p = model_dir / reg[name]["path"]
        if not (p.exists() and sha256_of(p) == reg[name]["sha256"]):
            download_model(name, model_dir=model_dir, source=source)
    bad = [(f.relpath, s) for f, s in verify(model_dir, reg) if s != "ok"]
    if bad:
        raise ModelError("取得後の照合に失敗しました: " + ", ".join(f"{p} ({s})" for p, s in bad))
    return [f"{f.relpath}: ok" for f in model_files(reg)]
