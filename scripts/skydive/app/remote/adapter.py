"""Interactive bridge access, observation scheduling and console command routing."""

import threading
from collections import OrderedDict

from ..commands import CARTESIAN, allowed, hand_angles, pair_angles
from ..preview import VIEWS, Preview
from .motion import Arm, check_execution, check_target, dispatch_paths
from .observations import camera_sources, capabilities, paired_profiles, rotation, wxyz


class Adapter:
    def __init__(
        self,
        bridge,
        meta,
        *,
        emit,
        preview="standard",
        external="external",
        wrist=None,
        media=None,
    ):
        self.emit = emit
        self.bridge = bridge
        self.session = meta
        self.episode = meta["episode_id"]
        self.arms = list(meta.get("arms", {}))
        self.preview = preview
        self.media = (
            media
            if media is not None
            else Preview("auto", preview, mode=meta.get("mode", "offline"))
        )
        self.frames = OrderedDict()
        self.lock = threading.Lock()
        self.observing = threading.RLock()
        self.moving = threading.Event()
        self.last_sim = -1
        self.last_frame = -1
        self.views = {a: Arm(meta, a) for a in self.arms or [None]}
        self.external, self.wrist = external, wrist
        primary = next(
            (a for a in self.arms if "wrist_" + a == meta.get("primary_wrist_camera")), None
        )
        self.select(primary or (self.arms[0] if self.arms else None))

    def select(self, arm):
        meta = self.views[arm].meta
        wrist = self.wrist
        if arm and not wrist and "wrist_" + arm in self.session["cameras"]:
            wrist = "wrist_" + arm
        sources = camera_sources(self.session, self.external, wrist)
        self.arm, self.meta, self.sources = arm, meta, sources
        self.view = self.views[arm]
        self.waypoints = self.view.waypoints
        self.frames.clear()
        self.restart = True
        self.available = None

    def controls(self, info):
        import numpy as np

        m = self.meta

        def degrees(values):

            return np.rad2deg(values).round(5).tolist() if values is not None else []

        return dict(
            **info,
            arm=self.arm,
            robot=m.get("robot_profile") or m["robot_id"],
            camera_sources=self.sources,
            max_width=(m.get("gripper_max_width_m") or 0) * 1000,
            arm_limits_deg=degrees(m.get("joint_limits_rad")),
            hand_limits_deg=degrees(m.get("hand_joint_limits")),
            base=m["robot_base_pose"],
            initial=self.waypoints["home"],
        )

    def call(self, name, **payload):
        args = dict(episode_id=self.episode, **payload)
        if self.arm is not None:
            if name in ("plan_path", "gripper"):
                args.setdefault("arm_id", self.arm)
            elif name == "execute" and "actions" in args:
                args["arms"] = {self.arm: {"actions": args.pop("actions")}}
        # Only one deferred observation is allowed by InteractiveBridge.
        if name == "observe":
            with self.observing:
                return self.bridge.call(name, args)
        return self.bridge.call(name, args)

    def snapshot(self, obs=None, force=False):
        with self.observing:
            if obs is None:
                obs = self.call("observe")
            if "frames" not in obs:
                if obs.get("status", {}).get("active"):
                    self.restart = True
                    self.emit("missing")
                return
            fid = int(obs["frame_id"])
            if obs["sim_time_s"] < self.last_sim or (
                fid == self.last_frame and not force and not self.restart
            ):
                return
            keys = [self.sources[alias] for alias in VIEWS]
            times = []
            for key in keys:
                camera = obs.get("cameras", {}).get(key, {})
                if (
                    obs["frames"].get(key) is None
                    or camera.get("frame_id") != fid
                    or camera.get("sim_time_s") is None
                ):
                    self.emit("missing")
                    self.restart = True
                    return
                times.append(camera["sim_time_s"])
            delayed = abs(obs["sim_time_s"] - times[0]) > 1e-8
            if (
                times[0] != times[1]
                or times[0] != obs.get("captured_sim_time_s", times[0])
                or (delayed and not obs.get("frame_robots"))
            ):
                self.emit("missing")
                self.restart = True
                return
            poses = {key: view.pose(obs) for key, view in self.views.items()}
            pose = poses[self.arm]
            view_pose = (
                self.view.pose(dict(robots=obs["frame_robots"], sim_time_s=times[0]))
                if delayed
                else pose
            )
            try:
                parts, keyframe = self.media.pair([obs["frames"][k] for k in keys], self.restart)
            except (OSError, ValueError, RuntimeError) as exc:
                if self.last_frame < 0:
                    raise
                # A preview failure must not turn a completed motion into a failed action.
                self.restart = True
                self.emit("missing", message=str(exc)[:180])
                return
            self.restart = False
            self.last_sim = obs["sim_time_s"]
            self.last_frame = fid
            for key, view in self.views.items():
                if "home" not in view.waypoints:
                    view.waypoints["home"] = poses[key]
            images = {name: dict(time=times[0]) for name in VIEWS}
            with self.lock:
                self.frames[fid] = (obs["cameras"], obs.get("depth_frames", {}))
                while len(self.frames) > 18:
                    self.frames.popitem(last=False)
            available = capabilities(self.meta, pose, self.arms)
            profiles = paired_profiles(self.views, poses)
            if profiles:
                available["dual"] = profiles
                available["commands"].append("dual")
                available["planning_obstacles"] = self.session.get("planning_obstacles")
            # Keep the first view and arm changes atomic without retransmitting limits every frame.
            changed = self.controls(available) if self.available != available else {}
            self.available = available
            self.emit(
                "view",
                **changed,
                frame=fid,
                images=images,
                codec=self.media.codec,
                parts=parts,
                keyframe=keyframe,
                captured_sim_s=times[0],
                view_pose=view_pose,
                pose=pose,
                arm_poses=poses if len(self.arms) == 2 else {},
                status=obs["status"],
                waypoints=list(self.waypoints),
            )

    def point(self, c):
        import numpy as np

        with self.lock:
            fid = c.get("frame_id", self.last_frame)
            if fid not in self.frames:
                raise ValueError("The frame changed. Pick the point again.")
            cameras, depths = self.frames[fid]
        name = self.sources[c["camera"]]
        a = cameras[name]
        if (
            a["frame_id"] != fid
            or a["pose_convention"] != "opengl"
            or a["depth_type"] != "distance_to_image_plane"
            or name not in depths
        ):
            raise ValueError("No matching depth image for this frame.")
        u, v = c["u"], c["v"]
        z = float(depths[name][v, u])
        if not np.isfinite(z) or z <= 0:
            raise ValueError("This pixel has no valid depth.")
        xyz = np.linalg.solve(a["intrinsic_matrix"], [u, v, 1.0]) * [z, -z, -z]
        cp = a["pose"]
        world = rotation(cp[3:]).apply(xyz) + np.array(cp[:3])
        p = self.view.basis.inv().apply(world - self.view.origin) * 1000
        return dict(
            frame_id=fid,
            captured_sim_s=a["sim_time_s"],
            camera=c["camera"],
            pixel=[u, v],
            point_mm=p.round(2).tolist(),
            depth_mm=round(z * 1000, 1),
        )

    def dispatch(self, plans, observed):
        return dispatch_paths(
            self.call,
            plans,
            observed,
            require_preflight=self.session.get("planning_obstacles")
            == "robot_self_peer_and_fixed_surfaces",
        )

    def execute_dual(self, req, feedback):
        commands = req["body"]["arms"]
        details = {key: dict(before=view.pose(feedback)) for key, view in self.views.items()}
        planned = commands[self.arm]["command"] in CARTESIAN
        if planned:
            self.emit("phase", id=req["id"], phase="planning", before=details[self.arm]["before"])
        chunks, plans = {}, {}
        for key, view in self.views.items():
            c = commands[key]
            data = details[key]
            try:
                if planned:
                    plans[key], goal = view.plan(c, data["before"], self.call)
                    data.update(goal)
                    continue
                elif c["command"] == "gripper":
                    actions = [view.gripper_action(c, feedback)]
                else:
                    if c["command"] == "hand_pose":
                        angles = hand_angles(c["preset"], view.meta["hand_joint_names"])
                        data["angles_deg"] = angles
                        c = dict(command="hand_abs", angles_deg=angles)
                        allowed(c, self.available["dual"][key])
                    actions = [view.joint_action(c, data["before"], duration_s=0.5)]
            except ValueError as exc:
                raise ValueError(f"{key} · {exc}") from exc
            chunks[key] = {"actions": actions}

        self.emit("phase", id=req["id"], phase="executing", before=details[self.arm]["before"])
        if planned:
            result = self.dispatch(plans, feedback["sim_time_s"])
        else:
            result = self.call("execute", arms=chunks, observed_sim_time_s=feedback["sim_time_s"])
        self.snapshot(result, force=True)
        status = result["status"]
        check_execution(result)
        poses = {key: view.pose(result) for key, view in self.views.items()}
        receipt = dict(
            pose=poses[self.arm],
            before=details[self.arm]["before"],
            status=status,
            frame=self.last_frame,
            arms=details,
        )
        for key, data in details.items():
            data["pose"] = poses[key]
            if planned:
                check_target(data, poses[key])
        warnings = [
            f"{key} · {data['warning']}" for key, data in details.items() if data.get("warning")
        ]
        if warnings:
            receipt["warning"] = " / ".join(warnings)
        if not status["active"]:
            receipt["warning"] = "The native task ended. Check the episode result."
        return receipt

    def execute(self, req):

        c = req["body"]
        if req.get("arm") != self.arm:
            raise ValueError("The active arm changed.")
        name = allowed(c, self.available)
        if req.get("episode") != self.episode:
            raise ValueError("The episode changed.")
        if name == "select_arm":
            with self.observing:
                obs = self.call("observe")
                if not obs["status"]["active"] or "frames" not in obs:
                    raise ValueError("Arm observation unavailable.")
                previous, available = self.arm, self.available
                try:
                    self.select(c["arm"])
                    self.snapshot(obs, force=True)
                    if self.restart:
                        raise ValueError("Arm observation unavailable.")
                except Exception:
                    self.select(previous)
                    self.available = available
                    raise
                return dict(arm=self.arm)
        feedback = self.call("motion_state")
        if not feedback["status"]["active"]:
            raise ValueError("The episode has ended.")
        if name == "dual":
            return self.execute_dual(req, feedback)
        before = self.view.pose(feedback)
        add = {}
        if name == "finger_pair":
            angles = pair_angles(
                c["centers_mm"],
                self.meta["hand_joint_names"],
                before["hand_deg"],
                self.meta["hand_joint_limits"],
            )
            add["angles_deg"] = angles
            c = dict(command="hand_abs", angles_deg=angles)
            name = allowed(c, self.available)
        if name == "wrist_turn":
            import numpy as np
            from scipy.spatial.transform import Rotation

            if before.get("pinch_mm") is None:
                raise ValueError("The pinch center is missing. A wrist turn needs this reference.")
            q0 = rotation(before["quaternion_wxyz"])
            q1 = q0 * Rotation.from_euler(c["axis"], c["degrees"], degrees=True)
            center = np.asarray(before["pinch_mm"])
            offset = center - before["position_mm"]
            target = center - (q1 * q0.inv()).apply(offset)
            c = dict(
                command="move_to",
                frame="base",
                position_mm=target.tolist(),
                quaternion_wxyz=wxyz(q1),
            )
            name = allowed(c, self.available)
        if name == "hand_pose":
            angles = hand_angles(c["preset"], self.meta["hand_joint_names"])
            add["angles_deg"] = angles
            c = dict(command="hand_abs", angles_deg=angles)
            name = allowed(c, self.available)
        if name == "approach":
            import numpy as np

            ref = c["reference"]
            tip = (
                before.get(ref + "_mm") if ref in ("pinch", "palm") else before["tips_mm"].get(ref)
            )
            if tip is None:
                raise ValueError("No coordinates for the selected reference.")
            v = np.array(c["point_mm"]) - tip
            distance = np.linalg.norm(v)
            step = min(c["step_mm"], distance - c["gap_mm"])
            if step < 0.5:
                raise ValueError("Already within the requested clearance.")
            target = np.array(before["position_mm"]) + v * (step / distance)
            add.update(reference=ref, distance_mm=round(float(distance), 2))
            c = dict(command="move_to", frame="base", position_mm=target.tolist())
            name = allowed(c, self.available)
        if name == "palm_delta":
            import numpy as np

            target = np.array(before["position_mm"]) + np.array(before["palm_axis"]) * c["mm"]
            c = dict(command="move_to", frame="base", position_mm=target.tolist())
            name = allowed(c, self.available)
        if name == "point":
            return dict(pose=before, **self.point(c))
        if name == "motion_state":
            if len(self.arms) == 2:
                return dict(
                    pose=before,
                    arm_poses={
                        k: before if k == self.arm else v.pose(feedback)
                        for k, v in self.views.items()
                    },
                )
            return dict(pose=before)
        if name == "save_waypoint":
            if c["id"] in self.waypoints:
                raise ValueError("Choose a new waypoint name.")
            if len(self.waypoints) >= 32:
                raise ValueError("You can save up to 32 waypoints per episode.")
            self.waypoints[c["id"]] = before
            add["waypoints"] = list(self.waypoints)
        if name in ("move_to", "move_delta", "move_to_waypoint"):
            self.emit("phase", id=req["id"], phase="planning", before=before)
            plan, goal = self.view.plan(c, before, self.call)
            add.update(goal)
            self.emit("phase", id=req["id"], phase="executing", target_mm=goal["target_mm"])
            result = self.dispatch({self.arm: plan}, before["sim_s"])
        elif name in ("joint_delta", "hand_delta", "hand_abs"):
            action = self.view.joint_action(c, before)
            self.emit("phase", id=req["id"], phase="executing", before=before)
            result = self.call("execute", actions=[action], observed_sim_time_s=before["sim_s"])
        elif name == "gripper":
            if self.meta.get("hand_joint_names"):
                raise ValueError("Use hand_delta or hand_abs for a dexterous hand.")
            width = self.meta["gripper_max_width_m"] if c["action"] == "open" else 0.0
            self.emit("phase", id=req["id"], phase="executing", before=before)
            result = self.call("gripper", width_m=width, duration_s=0.5)
        elif name == "wait":
            self.emit("phase", id=req["id"], phase="executing", before=before)
            result = self.call("wait", seconds=c["seconds"])
        elif name == "finish":
            self.emit("phase", id=req["id"], phase="finishing", before=before)
            result = self.call("finish")
        else:
            result = self.call("observe")
        self.snapshot(result, force=True)
        after = self.view.pose(result)
        status = result["status"]
        check_execution(result)
        if "target_mm" in add:
            check_target(add, after)
        if not status["active"] and name != "finish":
            add["warning"] = "The native task ended. Check the episode result."
        return dict(pose=after, before=before, status=status, frame=self.last_frame, **add)
