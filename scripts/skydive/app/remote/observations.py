"""Per-arm telemetry, camera selection and preview generation."""

import copy
import os
from collections import deque
from pathlib import Path

from ..commands import CARTESIAN, PAIR_NAMES, PAIRED


class CaptureFeedback:
    """Attach the state sampled at render submission to delayed console images."""

    def render_poses(self):
        poses = super().render_poses()
        if getattr(self, "_offline", False) or not self.slots:
            return poses
        slot = self.slots[0]  # Each console worker owns one environment.
        state = slot.state
        if not state or not (state.get("robots") or state.get("robot")):
            return poses
        robots = state.get("robots") or {slot.world.robot.robot_id: state["robot"]}
        if not hasattr(self, "_camera_samples"):
            self._camera_samples = deque(maxlen=18)
        t = self.steps / self.config.environment.simulation.physics_hz
        self._camera_samples.append((t, copy.deepcopy(robots)))
        return poses

    def policy_observation(self, slot, now):
        obs = super().policy_observation(slot, now)
        # Keep live feedback unchanged for planning, receipts and motion_state.
        captured = obs.get("captured_sim_time_s", now)
        if abs(now - captured) > 1e-8:
            for t, robots in reversed(getattr(self, "_camera_samples", ())):
                if abs(t - captured) <= 1e-8:
                    obs["frame_robots"] = {k: {"state": v} for k, v in robots.items()}
                    break
        return obs


def rotation(q):
    import numpy as np
    from scipy.spatial.transform import Rotation

    return Rotation.from_quat(np.roll(q, -1))


def wxyz(r):
    import numpy as np

    return np.roll(r.as_quat(), 1).tolist()


def camera_sources(meta, external, wrist):
    wrist = wrist or meta.get("primary_wrist_camera") or "wrist"
    if external == wrist:
        raise ValueError("Use different channels for the global and wrist views.")
    for name in (external, wrist):
        if name not in meta["cameras"]:
            available = ", ".join(meta["cameras"]) or "None"
            raise ValueError(
                f"Camera {name} is unavailable. Available channels include {available}"
            )
    return {"external": external, "wrist": wrist}


def arm_metadata(meta, arm):
    """Use per-arm fields even when the primary robot exposes different tools."""
    spec = meta["action_spec"]
    if arm is None:
        item = dict(meta, joint_limits_rad=spec.get("joint_limits_rad"))
    else:
        robot = meta["arms"][arm]
        item = dict(
            robot,
            hand_joint_limits=robot.get("hand_joint_limits_rad", ()),
            action_spec=spec,
            control_hz=meta["control_hz"],
            path_planning=meta.get("path_planning", False),
        )
    # A parallel gripper can also advertise two finger joints, measured in metres.
    if item.get("supports_gripper_width") is True:
        item.update(hand_joint_names=[], hand_joint_limits=[])
    return item


def capabilities(meta, pose, arms):
    kinds = meta["action_spec"]["kinds"]
    commands = ["observe", "motion_state", "point", "wait", "finish"]
    if arms:
        commands.append("select_arm")
    planner = meta.get("path_planning") and "joint_abs" in kinds
    if planner:
        commands.extend(("move_delta", "move_to", "save_waypoint", "move_to_waypoint"))
    limits = meta.get("joint_limits_rad")
    if (
        "joint_delta" in kinds
        and limits is not None
        and len(limits) == len(meta["joint_names"])
        and pose.get("arm_deg")
    ):
        commands.append("joint_delta")
    names = meta.get("hand_joint_names", ())
    references = []
    if (
        not names
        and meta.get("supports_gripper_width", True)
        and (meta.get("gripper_max_width_m") or 0) > 0
    ):
        commands.append("gripper")
    if names and pose.get("hand_deg") and len(meta.get("hand_joint_limits", ())) == len(names):
        commands.extend(k for k in ("hand_delta", "hand_abs") if k in kinds)
        if (
            "hand_abs" in commands
            and "sharpa" in meta.get("robot_profile", "")
            and all(len(n.split("_", 2)) == 3 for n in names)
        ):
            commands.append("hand_pose")
            if meta["robot_profile"] == "fr3_sharpa" and set(PAIR_NAMES).issubset(names):
                commands.append("finger_pair")
    if planner and names:
        if pose.get("palm_axis") is not None:
            commands.append("palm_delta")
        if pose.get("pinch_mm") is not None:
            commands.append("wrist_turn")
            references.append("pinch")
        references.extend(k for k in ("index", "middle", "thumb") if k in pose.get("tips_mm", {}))
        if pose.get("palm_mm") is not None:
            references.append("palm")
        if references:
            commands.append("approach")
    return dict(
        commands=commands,
        references=references,
        arms=arms,
        arm_names=meta["joint_names"],
        hand_names=names,
    )


def paired_profiles(views, poses):
    """Only expose choices that can be paired with an action on the other arm."""
    if len(views) != 2:
        return {}
    profiles = {}
    for key, view in views.items():
        info = capabilities(view.meta, poses[key], [])
        commands = [cmd for cmd in info["commands"] if cmd in PAIRED]
        if "gripper" in commands and "joint_abs" not in view.meta["action_spec"]["kinds"]:
            commands.remove("gripper")
        profiles[key] = dict(
            commands=commands, arm_names=info["arm_names"], hand_names=info["hand_names"]
        )
    for group in (CARTESIAN, PAIRED - CARTESIAN):
        if not all(group.intersection(p["commands"]) for p in profiles.values()):
            for p in profiles.values():
                p["commands"] = [cmd for cmd in p["commands"] if cmd not in group]
    return profiles if all(p["commands"] for p in profiles.values()) else {}


class ArmState:
    """Per-arm coordinates and joint limits. Planning never switches the live camera."""

    def __init__(self, session, arm):
        import numpy as np

        meta = arm_metadata(session, arm)
        base = meta["robot_base_pose"]
        pads = None
        if meta.get("robot_profile") == "fr3_sharpa" and set(PAIR_NAMES).issubset(
            meta.get("hand_joint_names", ())
        ):
            from ruabench.env.robot.state import RobotStateReads

            from .geometry import FingerPads

            model = (
                Path(os.environ["RUABENCH_USD_ASSETS"])
                / "robots/fr3_sharpa/fr3_sharpa_planner.urdf"
            )
            offsets = getattr(RobotStateReads, "_FR3_SHARPA_ELASTOMER_PAD", None)
            if model.is_file() and offsets:
                pads = FingerPads(model, offsets)
        self.origin = np.array(base["position_m"])
        self.basis = rotation(base["orientation_wxyz"])
        self.arm, self.meta, self.pads = arm, meta, pads
        self.waypoints = {}

    def pose(self, obs):
        import numpy as np

        if self.arm is not None:
            r = obs["robots"][self.arm]["state"]
        else:
            r = obs.get("robot_state") or obs["robots"][self.meta["robot_id"]]["state"]
        p = self.basis.inv().apply(np.asarray(r["hand_position"]) - self.origin) * 1000
        o = self.basis.inv() * rotation(r["hand_quaternion"])
        joints = dict(zip(r["joint_names"], r["joint_pos"]))
        extra = dict(
            arm_deg=np.rad2deg([joints[n] for n in self.meta["joint_names"]]).round(4).tolist()
        )
        if self.meta.get("hand_joint_names"):
            if list(r.get("hand_joint_names", ())) != list(self.meta["hand_joint_names"]):
                raise ValueError("Observed hand joints are out of order.")
            tac = r.get("tactile") or {}
            geo = tac.get("hand_geometry", {})

            def base(x):
                return (
                    (self.basis.inv().apply(np.asarray(x) - self.origin) * 1000).round(2).tolist()
                )

            extra.update(
                hand_deg=np.rad2deg(r["hand_joint_pos"]).round(4).tolist(),
                force_n={n: round(v["force_n"], 3) for n, v in tac.get("by_finger", {}).items()},
                contacts=tac.get("active_fingers"),
                tips_mm={
                    k[:-6]: base(v)
                    for k, v in geo.items()
                    if k.endswith("_tip_m") and k != "lowest_tip_m"
                },
                pinch_mm=base(geo["pinch_center_m"]) if "pinch_center_m" in geo else None,
                release_ready=r.get("release_ready"),
            )
            extra["tip_source"] = "sensor_geometry" if extra["tips_mm"] else None
            if not extra["tips_mm"] and self.pads and r["tool_frame"] == "right_hand_C_MC":
                tips = self.pads.positions(joints, p, o)
                extra.update(tips_mm=tips, tip_source="urdf")
            tips = extra["tips_mm"]
            if "thumb" in tips and "index" in tips:
                extra["pinch_mm"] = (
                    np.mean([tips["thumb"], tips["index"]], axis=0).round(3).tolist()
                )
            if r["tool_frame"].endswith("_hand_C_MC"):
                extra.update(palm_mm=p.tolist(), palm_wxyz=wxyz(o))
            elif "palm_position" in r and "palm_quaternion" in r:
                extra.update(
                    palm_mm=base(r["palm_position"]),
                    palm_wxyz=wxyz(self.basis.inv() * rotation(r["palm_quaternion"])),
                )
            if "palm_wxyz" in extra:
                extra["palm_axis"] = rotation(extra["palm_wxyz"]).apply([0, 0, 1]).round(6).tolist()
        return dict(
            **extra,
            position_mm=p.round(3).tolist(),
            rpy_deg=o.as_euler("xyz", degrees=True).round(3).tolist(),
            quaternion_wxyz=wxyz(o),
            gripper_mm=round(float(r["finger_gap"]) * 1000, 3) if "finger_gap" in r else None,
            sim_s=round(obs["sim_time_s"], 5),
            tool=r["tool_frame"],
        )
