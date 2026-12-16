"""カタログ（catalog.yaml）と設定（config.yaml）の読み込み。"""
from __future__ import annotations

import os
from functools import lru_cache
from importlib import resources
from pathlib import Path

import yaml

MODEL_DIR_ENV = "FOLKMUSICSPLIT_MODEL_DIR"


def _load_packaged(name: str) -> dict:
    return yaml.safe_load(resources.files("folkmusicsplit").joinpath(name).read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def catalog() -> dict:
    return _load_packaged("catalog.yaml")


@lru_cache(maxsize=1)
def default_config() -> dict:
    return _load_packaged("config.yaml")


def model_dir(config: dict | None = None) -> Path:
    """モデルの置き場所。環境変数 > 設定 > ./models の順。"""
    env = os.environ.get(MODEL_DIR_ENV)
    if env:
        return Path(env).expanduser().resolve()
    cfg = config or default_config()
    return Path(cfg.get("model_dir", "models")).expanduser().resolve()


def part_ids() -> list[str]:
    parts = catalog()["parts"]
    return sorted(parts, key=lambda p: parts[p]["order"])
