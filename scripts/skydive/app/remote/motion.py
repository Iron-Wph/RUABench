"""Convert arm commands to native joint actions and dispatch complete planned paths."""

from .observations import ArmState, rotation, wxyz


class Arm(ArmState):
    def target(self, c, before):
        import numpy as np
        from scipy.spatial.transform import Rotation

        p = np.array(before["position_mm"])
        q = rotation(before["quaternion_wxyz"])
        if c["command"] == "move_delta":
            p += c.get("delta_mm", [0, 0, 0])
            q = Rotation.from_rotvec(np.deg2rad(c.get("delta_deg", [0, 0, 0]))) * q
        else:
            if c["command"] == "move_to_waypoint":
                if c["id"] not in self.waypoints:
                    raise ValueError("Unknown waypoint in this episode.")
                c = self.waypoints[c["id"]]
            p = np.array(c["position_mm"])
            if "quaternion_wxyz" in c:
                q = rotation(c["quaternion_wxyz"])
            elif "rpy_deg" in c:
                q = Rotation.from_euler("xyz", c["rpy_deg"], degrees=True)
        return p, q

    def plan(self, c, before, call):
        p, q = self.target(c, before)
        world = self.origin + self.basis.apply(p / 1000)
        params = dict(xyz=world.tolist(), quaternion=wxyz(self.basis * q))
        if self.arm is not None:
            params["arm_id"] = self.arm
        plan = call("plan_path", **params)["plan"]
        if plan["status"] != "Success":
            raise ValueError("Planning failed · " + str(plan.get("error") or plan["status"])[:200])
        path = plan["position"]
        if not path or len(path) > 245:
            raise ValueError("The path exceeds the action limit. Try a shorter move.")
        return dict(plan, robot_id=self.meta["robot_id"], period=1 / self.meta["control_hz"]), dict(
            target_mm=p.tolist(), target_wxyz=wxyz(q)
        )

    def gripper_action(self, command, feedback):
        # Mirror native gripper() using unrounded joints for this arm.
        state = feedback["robots"][self.arm]["state"]
        joints = dict(zip(state["joint_names"], state["joint_pos"]))
        names = self.meta["joint_names"]
        return dict(
            robot_id=self.meta["robot_id"],
            kind="joint_abs",
            joint_names=names,
            values=[joints[n] for n in names],
            gripper_width_m=self.meta["gripper_max_width_m"]
            if command["action"] == "open"
            else 0.0,
            duration_s=0.5,
        )

    def joint_action(self, c, before, duration_s=0.45):
        import numpy as np

        name = c["command"]
        hand = name.startswith("hand")
        names = self.meta.get("hand_joint_names", []) if hand else self.meta["joint_names"]
        limits = self.meta["hand_joint_limits"] if hand else self.meta["joint_limits_rad"]
        if name == "hand_abs":
            values = np.deg2rad(c["angles_deg"]).tolist()
            if len(values) != len(names) or any(
                not lo <= x <= hi for x, (lo, hi) in zip(values, limits)
            ):
                raise ValueError("Finger target exceeds joint limits.")
        else:
            if c["joint"] not in names:
                raise ValueError("The joint does not belong to this robot.")
            i = names.index(c["joint"])
            values = [0.0] * len(names)
            values[i] = float(np.deg2rad(c["degrees"]))
            lo, hi = limits[i]
            q0 = np.deg2rad(before["hand_deg" if hand else "arm_deg"][i])
            if not lo <= min(hi, max(lo, q0)) + values[i] <= hi:
                raise ValueError("Joint target exceeds its limits.")
        return dict(
            robot_id=self.meta["robot_id"],
            kind=name,
            joint_names=names,
            values=values,
            duration_s=duration_s,
        )


def check_execution(result):
    error = result["status"].get("action_error")
    outcome = result.get("action_result") or {}
    if error or outcome.get("success") is False:
        raise RuntimeError(str(error or outcome))


def check_target(data, after):
    import numpy as np

    data["error_mm"] = round(
        float(np.linalg.norm(np.array(data["target_mm"]) - after["position_mm"])), 2
    )
    rotation_error = rotation(data["target_wxyz"]) * rotation(after["quaternion_wxyz"]).inv()
    data["error_deg"] = round(float(np.rad2deg(rotation_error.magnitude())), 2)
    if data["error_mm"] > 8 or data["error_deg"] > 3:
        data["warning"] = "The trajectory ended before the measured pose reached the target."


def dispatch_paths(call, plans, observed, *, require_preflight=False):
    """Send the same joint samples that the native planner validates, in order."""
    protected = require_preflight or any("locked_hand" in plan for plan in plans.values())
    samples = {}
    if protected:
        # Match the bimanual primitive and the native check_plan limits. Both arms
        # start and end on the same samples even when their planner lengths differ.
        count = min(25, max(len(plan["position"]) for plan in plans.values()))
        for arm, plan in plans.items():
            if not isinstance(plan.get("locked_hand"), dict):
                raise ValueError(f"{arm}: missing locked hand state for trajectory preflight")
            path = plan["position"]
            samples[arm] = (
                [path[round(i * (len(path) - 1) / (count - 1))] for i in range(count)]
                if count > 1
                else path[-1:]
            )
    else:
        for arm, plan in plans.items():
            path = plan["position"]
            samples[arm] = [*path, *([path[-1]] * 10)]

    def actions(key, rows):
        plan = plans[key]
        return [
            dict(
                robot_id=plan["robot_id"],
                kind="joint_abs",
                joint_names=plan["joint_names"],
                values=point,
                duration_s=plan["period"],
            )
            for point in rows
        ]

    if None in plans:
        if protected:
            raise ValueError("Trajectory preflight requires named arms")
        return call("execute", actions=actions(None, samples[None]), observed_sim_time_s=observed)
    if protected:
        # The interactive bridge accepts exactly one action per arm with planned_paths.
        # It checks the measured starts, locked hands and the full synchronized sweep
        # before admitting that first action. Never retry a rejection as an unchecked move.
        paths = {
            key: dict(
                joint_names=p["joint_names"],
                start=p["position"][0],
                locked_hand=p["locked_hand"],
                positions=samples[key],
            )
            for key, p in plans.items()
        }
        first = call(
            "execute",
            arms={k: dict(actions=actions(k, v[:1])) for k, v in samples.items()},
            planned_paths=paths,
            observed_sim_time_s=observed,
            feedback_only=count > 1,
        )
        check_execution(first)
        if count == 1 or not first["status"]["active"]:
            return first
        observed = first["sim_time_s"]
        samples = {k: v[1:] for k, v in samples.items()}
    return call(
        "execute",
        arms={k: dict(actions=actions(k, v)) for k, v in samples.items()},
        observed_sim_time_s=observed,
    )
