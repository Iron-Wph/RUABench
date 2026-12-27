"""Ignition bursts and fixed-frequency sparks for the iron wire process."""

import numpy as np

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
    display_scale = 2.4

    def __init__(self, definitions, seed=934, density="base", min_visible_rate=0.005):
        super().__init__(definitions, density, min_visible_rate)
        self.burning_active = False
        self.cap = min(120.0, 2.5 * len(self.names))
        self.rng = np.random.default_rng(seed)
        self.clock_rng = np.random.default_rng(seed + 1)
        self.threshold = float(self.clock_rng.uniform(0.7, 1.3))

    def _sample_surface(self):
        tri = self.triangles[self.rng.choice(len(self.triangles), p=self.probability)]
        u, v = self.rng.random(2)
        return tri, u, v

    def advance(self, state, dt, *, burning):
        t = self._step_time(state, dt)
        burst = 0
        if not burning:
            self.events.clear()
            self.budget = 0.0
            self.burning_active = False
            self.last_time, self.last_obstacles = t, {}
            return
        if not self.burning_active:
            # The first burning frame must show the effect immediately, without
            # waiting for an emission budget or inventing earlier births.
            burst = min(len(self.names), max(1, min(12, len(self.names) // 4)))
        self.burning_active = True
        self._advance(state, t, self.cap * dt, 12.0, self.clock_rng, burst=burst)
