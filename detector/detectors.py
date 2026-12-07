"""Алгоритмы детекции.

Общая схема (template method):
  1. хвост ряда (медиана последних `smooth` точек) -> текущее значение
  2. остальное -> история; из неё baseline() считает (центр, масштаб)
  3. score = (значение - центр) / масштаб, коридор = центр ± threshold * масштаб

Новый алгоритм = подкласс с методом baseline() и запись в DETECTORS.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np


@dataclass
class Result:
    value: float     # текущее (сглаженное) значение
    score: float     # знаковое отклонение в "сигмах"
    low: float       # нижняя граница коридора нормы
    high: float      # верхняя граница
    anomalous: bool


class Detector:
    def __init__(self, threshold: float = 5.0, min_history: int = 60, smooth: int = 3,  # нечётное число
                 direction: str = "both", abs_floor: float = 1e-9, rel_floor: float = 0.02):
        assert direction in ("both", "high", "low")
        self.threshold = threshold
        self.min_history = min_history
        self.smooth = smooth
        self.direction = direction
        self.abs_floor = abs_floor
        self.rel_floor = rel_floor

    def baseline(self, history: np.ndarray) -> tuple[float, float]:
        """Вернуть (центр, масштаб) нормального поведения."""
        raise NotImplementedError

    def score(self, values: np.ndarray) -> Result | None:
        if len(values) < self.min_history + self.smooth:
            return None  # мало истории - молчим
        history, recent = values[: -self.smooth], values[-self.smooth:]
        value = float(np.median(recent))  # медиана, а не среднее: одиночный всплеск не пролезает

        center, scale = self.baseline(history)
        # пол для масштаба: на плоских метриках MAD/std ≈ 0 и любой шум стал бы аномалией
        scale = max(scale, self.abs_floor, self.rel_floor * abs(center))

        score = (value - center) / scale
        low = center - self.threshold * scale
        high = center + self.threshold * scale
        anomalous = (score > self.threshold and self.direction in ("both", "high")) or \
                    (score < -self.threshold and self.direction in ("both", "low"))
        return Result(value, score, low, high, anomalous)


class MADDetector(Detector):
    """Медиана + MAD: устойчив к прошлым выбросам в окне."""

    def baseline(self, history):
        med = float(np.median(history))
        mad = float(np.median(np.abs(history - med)))
        return med, 1.4826 * mad  # 1.4826 приводит MAD к σ для нормального распределения


class EWMADetector(Detector):
    """Экспоненциальное скользящее среднее и дисперсия: быстрее следует за трендом."""

    def __init__(self, alpha: float = 0.05, **kw):
        super().__init__(**kw)
        self.alpha = alpha

    def baseline(self, history):
        # «прогрев» устойчивыми оценками по первым точкам, иначе дисперсия стартует с нуля
        warm = history[:30]
        mean = float(np.median(warm))
        var = (1.4826 * float(np.median(np.abs(warm - mean)))) ** 2
        for x in history[30:]:
            std = max(np.sqrt(var), self.abs_floor)
            # winsorizing: выбросы дальше 3σ обрезаем, чтобы аномалия не «учила» baseline под себя
            d = float(np.clip(x - mean, -3 * std, 3 * std))
            mean += self.alpha * d
            var = (1 - self.alpha) * (var + self.alpha * d * d)
        return mean, float(np.sqrt(var))


DETECTORS = {"mad": MADDetector, "ewma": EWMADetector}
