"""Continuous reaction-rate spark emission for burning iron."""

from ruabench.task.shared.domain.iron_sparks import (
    PADDING,
    Event,
    Obstacle,
    SparkPool,
    box_hit,
    cylinder_hit,
    prepare_sweep,
    rotation,
    swept_hit,
)
from ruabench.task.shared.sampling import episode_random

__all__ = [
    "PADDING",
    "Event",
    "IronSparkDisplay",
    "Obstacle",
    "box_hit",
    "cylinder_hit",
    "prepare_sweep",
    "rotation",
    "swept_hit",
]


class IronSparkDisplay(SparkPool):
    def __init__(self, definitions, seed=0, density="base", min_visible_rate=0.005, *, rng=None):
        super().__init__(definitions, density, min_visible_rate)
        self.min_visible_rate = float(min_visible_rate)
        self.cap = 36.0 if density == "base" else 72.0
        self.rng = episode_random(seed) if rng is None else rng
        self.threshold = float(self.rng.uniform(0.7, 1.3))

    def _sample_surface(self):
        tri = self.triangles[
            self.rng.choices(range(len(self.triangles)), weights=self.probability, k=1)[0]
        ]
        return tri, self.rng.random(), self.rng.random()

    def advance(self, state, dt, rate):
        t = self._step_time(state, dt)
        # Weak oxidation is not a visible shower of hot fragments. Fade optical
        # emission in between one and two times the configured visible reaction
        # rate; retain the original emission law above that interval. This does
        # not alter chemistry, thermal glow, or use location/success as a gate.
        strength = min(1.0, max(0.0, float(rate) / self.min_visible_rate - 1.0))
        visibility = strength * strength * (3.0 - 2.0 * strength)
        if visibility == 0:
            self.budget = 0.0  # invisible oxidation cannot save up a later burst
        increment = min(self.cap, self.multiplier * max(0.0, float(rate))) * visibility * dt
        amplitude = 6 * min(max(0.0, float(rate)) / 0.02, 1.5) ** 0.25
        self._advance(state, t, increment, amplitude, self.rng)
