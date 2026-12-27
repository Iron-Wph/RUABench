"""Rescue both parcels in the original workcell while the other arm closes the faucet."""

from dataclasses import replace

from ruabench.core.config import as_vec3
from ruabench.core.language import instruction_template
from ruabench.task.family.reactive_control.stop_leak.task import FaucetLeakTask


class DualFaucetLeakTask(FaucetLeakTask):
    task_id = "D-LEAK-02-DUAL"
    _reuse_water_check = True
    background_clutter_reference_id = "D-LEAK-02"
    subtask_points = {"parcel0_delivered_dry": 30, "parcel1_delivered_dry": 30, "valve_closed": 30}
    instruction = instruction_template("D-LEAK-02-DUAL")

    def sample_episode(self, seed):
        super().sample_episode(seed)
        layout = self.sampled.get("leak_layout")
        if layout and not self._uses_panda():
            is_left = layout["station"] == "screen_left"
            shift_x = -0.06
            shift_y = -0.05 if is_left else 0.10
            shifted = {"valve", *self.config.work_ids}
            dest_dx = 0.30
            dest_dy = 0.10 if is_left else -0.10
            dest_ids = set(self.config.destination_ids)
            work_ids = set(self.config.work_ids)
            self.definitions = tuple(
                replace(
                    entity,
                    position=(
                        entity.position[0] + shift_x,
                        entity.position[1] + shift_y,
                        entity.position[2],
                    ),
                    parameters={
                        **entity.parameters,
                        "grasp_offset_m": 0.0,
                        "place_offset_m": float(entity.parameters["half_size"][2]),
                    }
                    if entity.entity_id in work_ids
                    else entity.parameters,
                )
                if entity.entity_id in shifted
                else replace(
                    entity,
                    position=(
                        entity.position[0] + dest_dx,
                        entity.position[1] + dest_dy,
                        entity.position[2],
                    ),
                )
                if entity.entity_id in dest_ids
                else entity
                for entity in self.definitions
            )
            layout["station_delta_y_m"] = float(layout["station_delta_y_m"]) + shift_y
            x, y, z = as_vec3(layout["flow_origin_m"], "flow_origin_m")
            layout["flow_origin_m"] = [x + shift_x, y + shift_y, z]
            for name in shifted:
                pos = layout["positions_m"][name]
                layout["positions_m"][name] = [pos[0] + shift_x, pos[1] + shift_y, pos[2]]
            for name in dest_ids:
                pos = layout["positions_m"][name]
                layout["positions_m"][name] = [pos[0] + dest_dx, pos[1] + dest_dy, pos[2]]
            from omegaconf import read_write

            with read_write(self.config):
                self.config.flow_origin_m = layout["flow_origin_m"]
        faucet_arm = self.faucet_arm()
        rescue_arm = "right" if faucet_arm == "left" else "left"
        roles = {
            self.config.valve_id: faucet_arm,
            **dict.fromkeys(self.config.work_ids, rescue_arm),
        }
        self.definitions = tuple(
            replace(
                entity,
                parameters={
                    **entity.parameters,
                    "grasp_arm_id": roles[entity.entity_id],
                    "grasp_arm_ids": ["left", "right"],
                },
            )
            if entity.entity_id in roles
            else entity
            for entity in self.definitions
        )

    def _uses_panda(self):
        anchors = (self.config.get("leak_layout") or {}).get("station_y_m") or [-0.28, 0.18]
        return float(anchors[0]) > -0.30

    def faucet_arm(self):
        return "right" if self.sampled["leak_layout"]["station"] == "screen_left" else "left"

    def _get_fast_leak_cfg(self):
        base = super()._get_fast_leak_cfg()
        return (*base[:-1], max(float(base[-1]), 0.06))

    def evaluate(self, state):
        return super().evaluate(state)
