"""M0: カタログ・設定・モデルの取得と照合・CLI の雛形。GPU・重み・音源なしで動く。"""
from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from folkmusicsplit import cli, models, settings

ROOT = Path(__file__).resolve().parents[1]


def test_four_parts_in_order():
    assert settings.part_ids() == ["uta", "taiko", "fue", "kane"]


def test_taiko_staff_positions():
    s = settings.catalog()["taiko_strokes"]
    assert s["right"]["staff"] == {"step": "C", "octave": 5}   # 第3間
    assert s["left"]["staff"] == {"step": "A", "octave": 4}    # 第2間
    assert s["rim"]["notate"] is False                         # 縁打ちは楽譜に書かない


def test_separation_steps_use_registered_models():
    cat = settings.catalog()
    for step in cat["separation"]:
        if "model" in step:
            assert step["model"] in cat["models"]


def test_sha256sums_matches_catalog():
    lines = (ROOT / "SHA256SUMS.txt").read_text().split("\n")
    listed = {}
    for line in lines:
        if line.strip():
            h, p = line.split(maxsplit=1)
            listed[p.strip()] = h
    for f in models.model_files():
        assert listed.get(f"models/{f.relpath}") == f.sha256


def _fake_registry(tmp_path: Path) -> tuple[dict, Path]:
    src = tmp_path / "src_models"
    (src / "a").mkdir(parents=True)
    (src / "a" / "m.ckpt").write_bytes(b"weights")
    (src / "a" / "m.yaml").write_bytes(b"config")
    reg = {"m.ckpt": {"path": "a/m.ckpt", "sha256": hashlib.sha256(b"weights").hexdigest(),
                      "config": "a/m.yaml", "config_sha256": hashlib.sha256(b"config").hexdigest()}}
    return reg, src


def test_copy_from_verifies_and_leaves_source_untouched(tmp_path):
    reg, src = _fake_registry(tmp_path)
    before = sorted(p.relative_to(src) for p in src.rglob("*"))
    dst = tmp_path / "models"
    models.copy_from(src, dst, reg)
    assert all(s == "ok" for _, s in models.verify(dst, reg))
    assert sorted(p.relative_to(src) for p in src.rglob("*")) == before
    # 2回目は取得済み
    assert all("取得済み" in line for line in models.copy_from(src, dst, reg))


def test_copy_from_rejects_bad_hash(tmp_path):
    reg, src = _fake_registry(tmp_path)
    (src / "a" / "m.ckpt").write_bytes(b"tampered")
    with pytest.raises(models.ModelError):
        models.copy_from(src, tmp_path / "models", reg)
    assert not (tmp_path / "models" / "a" / "m.ckpt").exists()


def test_copy_from_rejects_overlap(tmp_path):
    reg, src = _fake_registry(tmp_path)
    with pytest.raises(models.ModelError):
        models.copy_from(src, src / "inner", reg)


def test_verify_reports_missing(tmp_path):
    status = models.verify(tmp_path)
    assert status and all(s == "missing" for _, s in status)


def test_cli_models_list(capsys, tmp_path):
    assert cli.main(["models", "list", "--model-dir", str(tmp_path)]) == 0
    assert "BS-Roformer-SW.ckpt" in capsys.readouterr().out


def test_cli_verify_fails_without_weights(tmp_path):
    assert cli.main(["models", "verify", "--model-dir", str(tmp_path)]) == cli.EXIT_FAIL


def test_cli_score_and_all_reject_missing_inputs(tmp_path):
    assert cli.main(["score", str(tmp_path / "missing")]) == cli.EXIT_BAD_INPUT
    assert cli.main(["all", str(tmp_path / "missing.wav"), "--out", str(tmp_path / "o")]) == cli.EXIT_BAD_INPUT
