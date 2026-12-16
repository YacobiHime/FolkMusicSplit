"""M1: 4パートの分離・無い楽器を省く・再開・検証。

合成信号（唄=330Hz、笛=1100Hz、太鼓=80Hz の減衰する打撃、鉦=3200Hz の長く響く打撃）と、
周波数帯で音を取り出す偽の分離器を使う。GPU・重み・音源なしで動く（ffmpeg は必要）。
"""
from __future__ import annotations

import json

import numpy as np
import pytest
import soundfile as sf

from folkmusicsplit import cli, pipeline
from folkmusicsplit.check import check
from folkmusicsplit.percussion_split import spectral_split

SR = 44100
DUR = 6.0


def _signal(fue=True, kane=True, seed=0):
    t = np.arange(int(SR * DUR)) / SR
    rng = np.random.default_rng(seed)
    voice = 0.15 * np.sin(2 * np.pi * 330 * t) * (0.6 + 0.4 * np.sin(2 * np.pi * 0.5 * t))
    flute = 0.12 * np.sin(2 * np.pi * 1100 * t) if fue else 0 * t
    drum = np.zeros_like(t)
    bell = np.zeros_like(t)
    for k, start in enumerate(np.arange(0.25, DUR, 0.5)):
        n = t >= start
        drum[n] += 0.5 * np.sin(2 * np.pi * 80 * (t[n] - start)) * np.exp(-(t[n] - start) * 12)
        if kane and k % 2 == 0:
            bell[n] += 0.15 * np.sin(2 * np.pi * 3200 * (t[n] - start)) * np.exp(-(t[n] - start) * 2)
    mono = voice + flute + drum + bell + 0.001 * rng.standard_normal(t.size)
    return np.stack([mono, mono], axis=1).astype(np.float32)


def _band(x, lo, hi):
    X = np.fft.rfft(x, axis=0)
    f = np.fft.rfftfreq(x.shape[0], 1 / SR)
    X[(f < lo) | (f >= hi)] = 0
    return np.fft.irfft(X, n=x.shape[0], axis=0).astype(np.float32)


class FakeSep:
    BANDS = {
        "BS-Roformer-Resurrection.ckpt": ("vocals", [(250, 450)]),
        "bs_mega_53stem_woodwind_mvsep.ckpt": ("woodwind", [(900, 1300)]),
        "BS-Roformer-SW.ckpt": ("drums", [(20, 150), (2500, 8000)]),
        "MDX23C-DrumSep-aufr33-jarredou.ckpt": ("ride", [(2500, 8000)]),
    }

    def __init__(self, name, calls):
        self.name = name
        calls.append(name)

    def separate(self, mix, stems):
        stem, bands = self.BANDS[self.name]
        out = {stem: sum(_band(mix, lo, hi) for lo, hi in bands)}
        if self.name.startswith("MDX23C-DrumSep"):
            out.update(hh=np.zeros_like(mix), crash=np.zeros_like(mix))
        return out

    def close(self):
        pass


@pytest.fixture
def loader():
    calls = []

    def load(name):
        return FakeSep(name, calls)

    load.calls = calls
    return load


def _write(tmp_path, sig, name="in.wav"):
    p = tmp_path / name
    sf.write(p, sig, SR, subtype="FLOAT")
    return p


def test_all_four_parts(tmp_path, loader):
    src = _write(tmp_path, _signal())
    man = pipeline.run(src, tmp_path / "out", loader=loader)
    kept = [p for p, i in man["parts"].items() if i["kept"]]
    assert kept == ["uta", "taiko", "fue", "kane"]
    for p in kept:
        assert (tmp_path / "out" / "stems" / f"{p}.flac").exists()
    assert sorted(m["name"] for m in man["models"]) == sorted(FakeSep.BANDS)
    problems, info = check(tmp_path / "out")
    assert problems == [], problems
    assert info["sum_diff_db"] < -60


def test_absent_fue_is_dropped(tmp_path, loader):
    src = _write(tmp_path, _signal(fue=False))
    man = pipeline.run(src, tmp_path / "out", loader=loader)
    assert man["detection"]["absent"] == ["fue"]
    assert not man["parts"]["fue"]["kept"]
    assert not (tmp_path / "out" / "stems" / "fue.flac").exists()
    assert check(tmp_path / "out")[0] == []


def test_ensemble_skips_steps(tmp_path, loader):
    src = _write(tmp_path, _signal())
    man = pipeline.run(src, tmp_path / "out", loader=loader, ensemble=["uta", "taiko"])
    assert "bs_mega_53stem_woodwind_mvsep.ckpt" not in loader.calls
    assert [p for p, i in man["parts"].items() if i["kept"]] == ["uta", "taiko"]
    assert man["percussion_split"] == "drumsep"
    assert check(tmp_path / "out")[0] == []


def test_absent_kane_is_dropped(tmp_path, loader):
    src = _write(tmp_path, _signal(kane=False))
    man = pipeline.run(src, tmp_path / "out", loader=loader)
    assert man["detection"]["absent"] == ["kane"]
    assert man["detection"]["rules"]["kane"]["highpass_hz"] == 3000
    assert man["detection"]["merged_into"] == {"kane": "taiko"}      # 鉦として取り出した音は太鼓へ
    assert check(tmp_path / "out")[0] == []


def test_drumsep_used_only_when_splitting(tmp_path, loader):
    src = _write(tmp_path, _signal())
    man = pipeline.run(src, tmp_path / "out", loader=loader, ensemble=["uta", "taiko"])
    assert "MDX23C-DrumSep-aufr33-jarredou.ckpt" not in loader.calls
    assert "MDX23C-DrumSep-aufr33-jarredou.ckpt" not in [m["name"] for m in man["models"]]


def test_resume_skips_finished_steps(tmp_path, loader):
    src = _write(tmp_path, _signal())
    pipeline.run(src, tmp_path / "out", loader=loader)
    n = len(loader.calls)
    pipeline.run(src, tmp_path / "out", loader=loader)
    assert len(loader.calls) == n            # モデルを読み直さない
    pipeline.run(src, tmp_path / "out", loader=loader, force=True)
    assert len(loader.calls) == 2 * n


def test_dropped_part_file_is_removed_on_rerun(tmp_path, loader):
    src = _write(tmp_path, _signal())
    pipeline.run(src, tmp_path / "out", loader=loader)
    assert (tmp_path / "out" / "stems" / "fue.flac").exists()
    pipeline.run(src, tmp_path / "out", loader=loader, ensemble=["uta", "taiko", "kane"])
    assert not (tmp_path / "out" / "stems" / "fue.flac").exists()
    assert check(tmp_path / "out")[0] == []


def test_spectral_split_sends_bell_to_kane():
    sig = _signal()
    perc = _band(sig, 20, 150) + _band(sig, 2500, 8000)
    taiko, kane = spectral_split(perc, SR)
    np.testing.assert_allclose(taiko + kane, perc, atol=1e-5)

    def energy(x, lo, hi):
        return float(np.sum(_band(x, lo, hi) ** 2))

    assert energy(kane, 2500, 8000) > 4 * energy(taiko, 2500, 8000)
    assert energy(taiko, 20, 150) > 100 * energy(kane, 20, 150)


def test_bad_input(tmp_path):
    (tmp_path / "x.wav").write_bytes(b"not audio")
    assert cli.main(["separate", str(tmp_path / "x.wav"), "--out", str(tmp_path / "o")]) == cli.EXIT_BAD_INPUT
    assert cli.main(["separate", str(tmp_path / "missing.wav"), "--out", str(tmp_path / "o")]) == cli.EXIT_BAD_INPUT
    assert cli.main(["separate", str(tmp_path / "x.wav"), "--out", str(tmp_path / "o"), "--ensemble", "uta,shamisen"]) == cli.EXIT_BAD_INPUT


def test_manifest_records_licenses(tmp_path, loader):
    src = _write(tmp_path, _signal())
    pipeline.run(src, tmp_path / "out", loader=loader)
    man = json.loads((tmp_path / "out" / "manifest.json").read_text())
    assert all(m["license"] and m["sha256"] for m in man["models"])
    assert man["input"]["name"] == "in.wav"          # 絶対パスは残さない
