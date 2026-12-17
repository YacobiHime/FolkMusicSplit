"""立ち上がりの強さの正規化（突出した打点が少しあっても、ほかの打点を拾えること）。"""
import numpy as np

from folkmusicsplit.taiko.onsets import normalize_envelope


def _env(spike: float) -> np.ndarray:
    env = np.zeros(4000)
    env[100::40] = 1.0            # ふつうの打点 100 個
    env[2000] = spike             # 突出した打点 1 個
    return env


def test_cap_keeps_ordinary_hits_visible():
    capped = normalize_envelope(_env(30.0), cap_p99=3.0)
    plain = normalize_envelope(_env(30.0), cap_p99=None)
    assert plain[100] < 0.05                      # 最大値で割ると、ふつうの打点は閾値 0.07 に届かない
    assert capped[100] > 0.3                      # 上限を付けると届く


def test_cap_has_no_effect_without_outliers():
    env = _env(2.0)
    assert np.allclose(normalize_envelope(env, 3.0), normalize_envelope(env, None))
