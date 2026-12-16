"""分離モデルの読み込みと実行。

パイプラインは「モデル名 → 分離器」を返す loader を受け取る。実物は pymss（PymssLoader）、
試験では合成信号用の偽物に差し替える。分離器は separate(mix) と close() を持つ。
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Protocol

import numpy as np


class Separator(Protocol):
    def separate(self, mix: np.ndarray, stems: list[str]) -> dict[str, np.ndarray]:
        """mix: (frames, channels) float32 → {stem名（小文字）: (frames, channels)}"""

    def close(self) -> None: ...


class Loader(Protocol):
    def __call__(self, model_name: str) -> Separator: ...


class PymssSeparator:
    def __init__(self, sep):
        self._sep = sep

    def separate(self, mix, stems):
        res = self._sep.separate(np.ascontiguousarray(mix.T), pbar=False, stems=list(stems))
        return {k.lower(): np.asarray(v, dtype=np.float32) for k, v in res.items()}

    def close(self):
        self._sep.close()


class PymssLoader:
    """pymss でモデルを読む。重みは models/ に取得済みであること（ダウンロードはしない）。"""

    def __init__(self, model_dir: Path, device: str = "cuda"):
        self.model_dir = Path(model_dir)
        self.device = device

    def __call__(self, model_name: str) -> Separator:
        from pymss import MSSeparator

        quiet = logging.getLogger("folkmusicsplit.pymss")
        quiet.handlers[:] = [logging.NullHandler()]
        quiet.propagate = False
        sep = MSSeparator.from_model_name(
            model_name, model_dir=self.model_dir, download=False, device=self.device,
            logger=quiet, inference_params={"normalize": False}, use_tta=False,
        )
        return PymssSeparator(sep)


def is_cuda_oom(exc: BaseException) -> bool:
    return type(exc).__name__ == "OutOfMemoryError" or "CUDA out of memory" in str(exc)
