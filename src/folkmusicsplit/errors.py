"""公開例外の共通基底。組み込み側は `folkmusicsplit.api` からこれらを捕捉する。"""
from __future__ import annotations


class InputError(ValueError):
    """入力ファイル・引数・参照楽譜などの不正（CLI 終了コード 2）。"""


class GpuMemoryError(RuntimeError):
    """GPU メモリ不足（CLI 終了コード 3）。"""
