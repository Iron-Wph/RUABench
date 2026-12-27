"""Forward kinematics from observed FR3 hand angles, relative to the palm."""

import xml.etree.ElementTree as ET

import numpy as np
from scipy.spatial.transform import Rotation


class FingerPads:
    def __init__(self, model, offsets):
        rows = {j.find("child").get("link"): j for j in ET.parse(model).findall("joint")}
        self.chains = {}
        for digit, (offset, _) in offsets.items():
            link = "right_" + digit + "_elastomer"
            chain = []
            while link != "right_hand_C_MC":
                j = rows[link]
                origin = j.find("origin")
                xyz = np.fromstring(origin.get("xyz"), sep=" ")
                orient = Rotation.from_euler(
                    "xyz", np.fromstring(origin.get("rpy"), sep=" ")
                ).as_matrix()
                axis = (
                    None
                    if j.get("type") == "fixed"
                    else np.fromstring(j.find("axis").get("xyz"), sep=" ")
                )
                chain.append((j.get("name"), xyz, orient, axis))
                link = j.find("parent").get("link")
            self.chains[digit] = (chain[::-1], np.array(offset))

    def positions(self, joints, palm_mm, palm_rotation):
        tips = {}
        for digit, (chain, offset) in self.chains.items():
            pos, rot = np.zeros(3), np.eye(3)
            for name, xyz, orient, axis in chain:
                pos += rot @ xyz
                rot = rot @ orient
                if axis is not None:
                    rot = rot @ Rotation.from_rotvec(axis * joints[name]).as_matrix()
            tips[digit] = (
                (palm_mm + palm_rotation.apply((pos + rot @ offset) * 1000)).round(2).tolist()
            )
        return tips
