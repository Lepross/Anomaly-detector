from pathlib import Path

import numpy as np
import pytest
import yaml

from detector.detectors import DETECTORS, MADDetector

NAMES = ["mad", "ewma"]


def make(n=150, loc=100.0, sigma=1.0, tail=(), seed=0):
    """Шумный ряд вокруг loc, плюс опциональный хвост (последние точки)."""
    rng = np.random.default_rng(seed)
    base = rng.normal(loc, sigma, n)
    return np.concatenate([base, np.array(tail, dtype=float)])


def test_registry_has_both_algorithms():
    assert set(DETECTORS) == {"mad", "ewma"}


@pytest.mark.parametrize("name", NAMES)
def test_short_history_is_silent(name):
    assert DETECTORS[name]().score(make(n=10)) is None


@pytest.mark.parametrize("name", NAMES)
def test_normal_series_is_not_anomalous(name):
    res = DETECTORS[name]().score(make())
    assert res is not None
    assert not res.anomalous
    assert res.low < res.value < res.high


@pytest.mark.parametrize("name", NAMES)
def test_sustained_spike_is_anomalous(name):
    res = DETECTORS[name]().score(make(tail=[150, 150, 150]))
    assert res.anomalous
    assert res.score > 5


@pytest.mark.parametrize("name", NAMES)
def test_single_spike_is_ignored_by_median_smoothing(name):
    res = DETECTORS[name]().score(make(tail=[100, 150, 100]))
    assert not res.anomalous


@pytest.mark.parametrize(
    "direction, expected",
    [("high", False), ("low", True), ("both", True)],
)
def test_direction_on_a_drop(direction, expected):
    det = MADDetector(direction=direction)
    res = det.score(make(tail=[50, 50, 50]))
    assert res.score < 0
    assert res.anomalous is expected


def test_direction_high_catches_rise():
    res = MADDetector(direction="high").score(make(tail=[150, 150, 150]))
    assert res.anomalous


def test_abs_floor_protects_flat_series():
    # на плоской метрике MAD = 0: без пола любой шум был бы аномалией
    det = MADDetector(abs_floor=0.02)
    flat = np.zeros(100)
    assert not det.score(np.concatenate([flat, [0.05] * 3])).anomalous
    assert det.score(np.concatenate([flat, [0.5] * 3])).anomalous


def test_mad_baseline_is_robust_to_past_outliers():
    hist = make(n=100, loc=10.0)
    hist[10:15] = 1000.0
    center, scale = MADDetector().baseline(hist)
    assert abs(center - 10.0) < 1.0
    assert scale < 3.0


def test_ewma_follows_slow_trend_without_false_alarm():
    rng = np.random.default_rng(1)
    values = np.linspace(100, 110, 200) + rng.normal(0, 0.5, 200)
    res = DETECTORS["ewma"]().score(values)
    assert not res.anomalous


def test_invalid_direction_rejected():
    with pytest.raises(AssertionError):
        MADDetector(direction="sideways")


# --- проверка боевого конфига: опечатка в нём ломала бы деплой ---

CONFIG = Path(__file__).resolve().parent.parent / "detector" / "config.yaml"


def test_config_is_valid():
    cfg = yaml.safe_load(CONFIG.read_text(encoding="utf-8"))
    names = [m["name"] for m in cfg["metrics"]]
    assert len(names) == len(set(names)), "имена метрик должны быть уникальны"
    for m in cfg["metrics"]:
        assert m["query"].strip()
        assert m["detector"] in DETECTORS
        DETECTORS[m["detector"]](**m.get("params", {}))  # упадёт на неверном параметре