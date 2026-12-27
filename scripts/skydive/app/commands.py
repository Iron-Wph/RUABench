"""Browser command vocabulary. Used on both ends of the SSH stream."""

import math
import re

READS = {"observe", "motion_state", "point"}
MODES = ("offline", "low", "medium", "realtime")
CARTESIAN = {"move_delta", "move_to"}
PAIRED = CARTESIAN | {"gripper", "hand_pose", "hand_abs", "joint_delta", "hand_delta"}


def task_id(value):
    # Only registry identifiers can reach --task. Never accept a user-supplied YAML path.
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", value):
        raise ValueError("Enter a registered task ID.")
    return value


def allowed(c, state):
    """Validate against the active arm on both sides of the connection."""
    name = validate(c, hand_size=len(state.get("hand_names", ())))
    if name not in state.get("commands", ()):
        raise ValueError("The selected arm does not support this action.")
    if (
        name in ("joint_delta", "hand_delta")
        and c["joint"] not in state["arm_names" if name == "joint_delta" else "hand_names"]
    ):
        raise ValueError("Unknown joint.")
    if name == "dual":
        profiles = state.get("dual") or {}
        if set(c["arms"]) != set(profiles) or set(profiles) != set(state["arms"]):
            raise ValueError("Specify both arms in the current episode.")
        for arm, action in c["arms"].items():
            try:
                allowed(action, profiles[arm])
            except ValueError as exc:
                raise ValueError(f"{arm} · {exc}") from exc
        # The native controller starts the next sample only when both sides are ready.
        # A single long gesture would stall its peer at the first trajectory sample.
        if len({action["command"] in CARTESIAN for action in c["arms"].values()}) > 1:
            raise ValueError(
                "Pair two Cartesian moves, or combine hand, joint and gripper actions."
            )
    if name == "select_arm" and c["arm"] not in state["arms"]:
        raise ValueError("Unknown arm.")
    if name == "approach" and c["reference"] not in state["references"]:
        raise ValueError("No coordinates for the selected reference.")
    return name


def number(x, name, lo, hi):
    if type(x) not in (int, float) or not lo <= x <= hi or not math.isfinite(x):
        raise ValueError(f"{name} must be a finite number between {lo} and {hi}")
    return x


def vector(c, key, size, limit):
    v = c.get(key)
    if not isinstance(v, list) or len(v) != size:
        raise ValueError(f"{key} requires {size} values")
    return [number(x, f"{key}[{i}]", -limit, limit) for i, x in enumerate(v)]


def validate(c, *, hand_size=None):
    if type(c) is not dict or not isinstance(c.get("command"), str):
        raise ValueError("Enter a JSON object with a command field.")
    name = c["command"]
    fields = {
        "dual": ("arms",),
        "select_arm": ("arm",),
        "move_delta": ("frame", "delta_mm", "delta_deg"),
        "move_to": ("frame", "position_mm", "rpy_deg", "quaternion_wxyz"),
        "joint_delta": ("joint", "degrees"),
        "hand_delta": ("joint", "degrees"),
        "finger_pair": ("centers_mm",),
        "wrist_turn": ("axis", "degrees"),
        "hand_pose": ("preset",),
        "approach": ("point_mm", "reference", "step_mm", "gap_mm"),
        "palm_delta": ("mm",),
        "hand_abs": ("angles_deg",),
        "gripper": ("action",),
        "move_to_waypoint": ("id",),
        "save_waypoint": ("id",),
        "observe": (),
        "motion_state": (),
        "point": ("camera", "u", "v", "frame_id"),
        "wait": ("seconds",),
        "finish": (),
    }
    if name not in fields:
        raise ValueError("Unknown command. Select a command from the list.")
    extra = set(c) - {"command", *fields[name]}
    if extra:
        raise ValueError("Unsupported fields " + ", ".join(sorted(extra)))
    if name == "dual":
        arms = c.get("arms")
        if not isinstance(arms, dict) or len(arms) != 2:
            raise ValueError("The dual command requires two actions.")
        for action in arms.values():
            if (
                not isinstance(action, dict)
                or not isinstance(action.get("command"), str)
                or action["command"] not in PAIRED
            ):
                raise ValueError(
                    "Use a Cartesian move, gripper, hand pose or joint action on each side."
                )
    if name == "select_arm" and not isinstance(c.get("arm"), str):
        raise ValueError("Specify an arm.")
    if name in ("move_delta", "move_to") and c.get("frame") != "base":
        raise ValueError("Set frame to base.")
    if name == "move_delta":
        mm = vector(c, "delta_mm", 3, 100) if "delta_mm" in c else [0] * 3
        deg = vector(c, "delta_deg", 3, 45) if "delta_deg" in c else [0] * 3
        if sum(x != 0 for x in mm + deg) != 1:
            raise ValueError("Specify a single nonzero axis across delta_mm and delta_deg.")
    if name == "move_to":
        v = vector(c, "position_mm", 3, 1050)
        if math.dist(v, [0, 0, 0]) > 1050:
            raise ValueError("position_mm is outside the arm workspace.")
        if "rpy_deg" in c and "quaternion_wxyz" in c:
            raise ValueError("Choose rpy_deg or quaternion_wxyz.")
        if "rpy_deg" in c:
            vector(c, "rpy_deg", 3, 360)
        if "quaternion_wxyz" in c:
            q = vector(c, "quaternion_wxyz", 4, 1)
            if abs(math.sqrt(sum(x * x for x in q)) - 1) > 0.002:
                raise ValueError("Use a unit quaternion for quaternion_wxyz.")
    if name in ("joint_delta", "hand_delta"):
        if not isinstance(c.get("joint"), str) or not re.fullmatch(
            r"[A-Za-z0-9_]{1,64}", c["joint"]
        ):
            raise ValueError("Specify an actual joint name.")
        limit = 5 if name == "joint_delta" else 20
        number(c.get("degrees"), "degrees", -limit, limit)
    if name == "finger_pair" and (
        type(c.get("centers_mm")) is not int or c["centers_mm"] not in PAIR_POSES
    ):
        raise ValueError("Choose 65, 43, 29 or 20 mm between pad centers.")
    if name == "wrist_turn":
        if c.get("axis") not in ("x", "y", "z") or not number(c.get("degrees"), "degrees", -30, 30):
            raise ValueError("Choose a local wrist axis x, y or z and a nonzero angle.")
    if name == "approach":
        vector(c, "point_mm", 3, 2000)
        if c.get("reference") not in ("index", "middle", "thumb", "pinch", "palm"):
            raise ValueError("Unknown reference point.")
        number(c.get("step_mm"), "step_mm", 1, 100)
        number(c.get("gap_mm"), "gap_mm", 0, 150)
    if name == "hand_pose" and (
        not isinstance(c.get("preset"), str) or c["preset"] not in HAND_POSES
    ):
        raise ValueError("Unknown hand pose.")
    if name == "palm_delta" and not number(c.get("mm"), "mm", -100, 100):
        raise ValueError("The palm step must be nonzero.")
    if name == "hand_abs":
        if not hand_size:
            raise ValueError("Hand joint metadata is required.")
        vector(c, "angles_deg", hand_size, 180)
    if name == "gripper" and c.get("action") not in ("open", "close"):
        raise ValueError("Set action to open or close.")
    if name in ("save_waypoint", "move_to_waypoint"):
        if not isinstance(c.get("id"), str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,32}", c["id"]):
            raise ValueError("Use 1 to 32 letters, digits, underscores or hyphens for id.")
        if name == "save_waypoint" and c["id"] == "home":
            raise ValueError("The home waypoint is reserved for the initial pose.")
    if name == "wait":
        number(c.get("seconds"), "seconds", 0.05, 10)
    if name == "point":
        if c.get("camera") not in ("external", "wrist"):
            raise ValueError("Set camera to external or wrist.")
        for k, limit in (("u", 639), ("v", 479), ("frame_id", 2**53)):
            if k == "frame_id" and k not in c:
                continue
            if type(c.get(k)) is not int or not 0 <= c[k] <= limit:
                raise ValueError(f"{k} must be an integer from 0 to {limit}")
    return name


# Degrees in MCP flexion, PIP, DIP order. Thumb uses CMC flexion, MCP flexion, IP.
HAND_POSES = {
    "open": ((0, 0, 0), (0, 0, 0)),
    "ready": ((15, 15, 15), (0, 0, 0)),
    "half": ((32, 40, 20), (35, 15, 12)),
    "hook": ((12, 75, 45), (12, 5, 5)),
    "pinch": ((35, 35, 20), (65, 32, 24)),
    "fist": ((58, 76, 48), (42, 25, 22)),
}


def hand_angles(preset, names):
    fingers, thumb = HAND_POSES[preset]
    result = []
    for name in names:
        _, digit, axis = name.split("_", 2)
        if digit == "thumb":
            values = dict(zip(("CMC_FE", "MCP_FE", "IP"), thumb))
        else:
            joints = (10, 12, 5) if preset == "pinch" and digit != "index" else fingers
            values = dict(zip(("MCP_FE", "PIP", "DIP"), joints))
        result.append(values.get(axis, 0))
    return result


# Pad center distances, not contact gaps. In the initial wrist orientation
# both centers are near X=119, Z=-70 mm; the pinch axis is base Y.
PAIR_POSES = {
    65: (34.4, 19.9, 54.8, 33, 46.3, -5.6, 22.1, 12.2, 19.7),
    43: (33.5, 10, 59, 34.7, 50.2, -7.1, 29.4, 13.1, 24.3),
    29: (33.3, 3.1, 60.3, 35.2, 52.3, -7.3, 33, 12.1, 26.6),
    20: (33.3, -1.4, 60.6, 35.2, 53.8, -7.2, 34.9, 11.1, 27.9),
}
PAIR_NAMES = (
    "right_index_MCP_FE",
    "right_index_MCP_AA",
    "right_index_PIP",
    "right_index_DIP",
    "right_thumb_CMC_FE",
    "right_thumb_CMC_AA",
    "right_thumb_MCP_FE",
    "right_thumb_MCP_AA",
    "right_thumb_IP",
)


def pair_angles(width, names, current, limits):
    if not set(PAIR_NAMES).issubset(names):
        raise ValueError("Thumb or index joints are missing.")
    targets = dict(zip(PAIR_NAMES, PAIR_POSES[width]))
    return [
        targets[n]
        if n in targets
        else min(math.degrees(hi) - 1e-6, max(math.degrees(lo) + 1e-6, v))
        for n, v, (lo, hi) in zip(names, current, limits)
    ]
