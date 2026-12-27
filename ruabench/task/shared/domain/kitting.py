"""Measured motion, contact and immutable substep inputs for two-arm kitting."""

from math import sqrt
from types import MappingProxyType


def relative_speed(entity, reference) -> float:
    return sqrt(sum((a - b) ** 2 for a, b in zip(entity["velocity"], reference["velocity"])))


def finger_force(entity) -> float:
    forces = entity.get("contact_force_n") or {}
    return max(forces.get("left_finger_n", 0.0), forces.get("right_finger_n", 0.0))


def robot_contact_force(entity) -> float:
    forces = entity.get("contact_force_n") or {}
    return max(
        forces.get("left_finger_n", 0.0),
        forces.get("right_finger_n", 0.0),
        forces.get("robot_n", 0.0),
    )


def confirmed_grasp(entity) -> bool:
    """A gripper is actively grasping or pinching this object with finger contact."""
    return bool(entity.get("grasped", False)) or finger_force(entity) > 0.1


def any_robot_contact(entity) -> bool:
    """Any gripper finger or robot link is contacting this object right now."""
    return bool(entity.get("grasped", False)) or robot_contact_force(entity) > 0.1


def frozen_point(value):
    return None if value is None else tuple(float(v) for v in value)


def frozen_entity(row):
    """Copy only the immutable scoring inputs out of one substep row."""
    return MappingProxyType(
        {
            "position": tuple(float(v) for v in row["position"]),
            "orientation_wxyz": tuple(
                float(v) for v in row.get("orientation_wxyz", (1.0, 0.0, 0.0, 0.0))
            ),
            "velocity": tuple(float(v) for v in row.get("velocity", (0.0, 0.0, 0.0))),
            "half_size": tuple(float(v) for v in row.get("half_size", (0.0, 0.0, 0.0))),
            "grasped": bool(row.get("grasped", False)),
            "contact_force_n": MappingProxyType(dict(row.get("contact_force_n") or {})),
            "support_contact_n": MappingProxyType(dict(row.get("support_contact_n") or {})),
        }
    )
