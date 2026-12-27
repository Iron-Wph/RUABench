"""Print instructions for the current episode without sending robot commands."""

import argparse
import http.client
import json
from pathlib import Path

from .server.transport import ROOT, read_settings


def read_state(port):
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError("Invalid console port")
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        conn.request("GET", "/state")
        response = conn.getresponse()
        if response.status != 200:
            raise ValueError(f"Console returned HTTP {response.status}")
        return json.load(response)
    finally:
        conn.close()


def manual_prompt(state, port, lang):
    zh = lang == "zh"
    if state.get("phase") != "ready" or state.get("stale") or state.get("busy"):
        raise ValueError(
            "请等待回合就绪、画面更新和动作回执。"
            if zh
            else "Wait for an active episode, fresh views and the last action receipt."
        )
    if not all(
        state.get(k) for k in ("instruction", "task", "episode", "mode", "budget", "commands")
    ):
        raise ValueError("回合信息不完整" if zh else "Incomplete episode information")
    commands = state["commands"]
    lines = [
        state["instruction"],
        f"http://127.0.0.1:{port}/{'?lang=zh' if zh else ''}  {state['task']}  #{state['episode'][:6]}  "
        f"seed={state['seed']}  {state['mode']}  {state['budget']} s",
    ]
    if state.get("arm"):
        lines.append(("当前机械臂 " if zh else "Active arm ") + state["arm"])
    if "dual" in commands:
        lines.append(("双臂同步 " if zh else "Synchronized arms ") + " / ".join(state["arms"]))
    for command, keys, cn, en in (
        ("move_delta", "W/S A/D R/F", "前后、左右、上下", "forward/back, left/right, up/down"),
        ("move_delta", "1/2/3", "平移步长 5/10/20 mm", "step 5/10/20 mm"),
        ("gripper", "Z/X", "张开或闭合夹爪", "open/close gripper"),
        ("hand_pose", "Z/X", "伸展或握紧手指", "open hand/make fist"),
        ("finger_pair", "7/8/9/0", "双指中心距 65/43/29/20 mm", "finger spacing 65/43/29/20 mm"),
        ("wrist_turn", "Q/E", "局部转腕", "turn wrist"),
        ("palm_delta", "H/V", "手掌前伸或回拉", "advance/retract palm"),
    ):
        if command in commands:
            lines.append(f"{keys}  {cn if zh else en}")
    if state["mode"] == "offline" and "wait" in commands:
        lines.append("]  推进 0.5 秒" if zh else "]  advance 0.5 s")
    manual = ROOT / "prompts" / lang / "manual.txt"
    return "\n".join(lines) + "\n\n" + manual.read_text(encoding="utf-8").strip()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, help="use the port in this settings file")
    parser.add_argument("--port", type=int, help="override the local console port")
    parser.add_argument("--lang", choices=("zh", "en"), default="en")
    args = parser.parse_args()
    try:
        port = args.port if args.port is not None else read_settings(args.config)["port"]
        print(manual_prompt(read_state(port), port, args.lang))
    except (OSError, http.client.HTTPException, KeyError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
