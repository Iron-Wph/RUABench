"""One isolated native RUABench episode. Protocol is carried only by the parent process pipes."""

import json
import os
import queue
import sys
import threading
import time
import traceback

from ..preview import VIDEO_HZ, Preview, packet
from .adapter import Adapter
from .observations import CaptureFeedback
from .runtime import episode_config, verify_device


def emit(event, *, parts=(), **data):
    data = packet({"type": event, **data}, parts)
    with wire_lock:
        wire.write(data)
        wire.flush()


def terminal_report(report, evaluation, entry=None):
    """Keep the native verdict and score separate from action-level receipts."""
    episode = report["environments"][0] if report.get("environments") else report
    result = episode.get("task_result") or {}
    valid = report.get("valid") is True and episode.get("valid") is True
    mode = (episode.get("difficulty") or {}).get("preset")
    progress = evaluation.get("anytime_progress") or {}
    if evaluation and evaluation.get("run_id") != episode.get("episode_id"):
        raise ValueError("Evaluation belongs to another episode")
    task = episode.get("task_id")
    return {
        "episode_id": episode.get("episode_id"),
        "task_id": task,
        "console_task": entry or task,
        "seed": episode.get("seed"),
        "preset": mode,
        "valid": valid,
        "outcome": episode.get("outcome"),
        "success": episode.get("outcome") == "success" if valid else None,
        "score": result.get("score") if valid else None,
        "at_score": progress.get("at_score") if valid and mode != "offline" else None,
        "sim_time_s": episode.get("sim_time_s"),
        "wall_time_s": episode.get("wall_time_s"),
        "stop_reason": result.get("reason") or report.get("infrastructure_reason"),
        "infrastructure_error": report.get("infrastructure_error"),
    }


def emit_terminal(report, terminal, task, *, stopped=False, send=emit):
    """Emit the final native verdict even if stdin closed after the episode finished."""
    terminal = terminal or {}
    episode = report["environments"][0] if report.get("environments") else report
    status = terminal.get("status") or {}
    if stopped:
        outcomes = {
            episode.get("outcome"),
            episode.get("terminal_outcome"),
            status.get("outcome"),
        }
        if (
            not episode.get("episode_id")
            or not episode.get("outcome")
            or status.get("active") is not False
            or bool(outcomes & {"client_aborted", "running", "reset"})
        ):
            return False
    elif not terminal and report.get("infrastructure_error"):
        try:
            send("error", message=str(report["infrastructure_error"])[:350])
        except OSError:
            pass
        return False
    try:
        send(
            "terminal",
            status=status,
            report=terminal_report(report, terminal.get("evaluation") or {}, task),
        )
    except OSError:
        return False
    return True


def run_worker():
    gpu, task, seed, mode = sys.argv[1:5]
    tactile = sys.argv[5:6] != ["vision"]
    preview, external, wrist, source = sys.argv[6:10]
    from ruabench.env.session import SimulationSession, configure_warp_cache
    from ruabench.runner.environment import RUABenchEnvironment
    from ruabench.runner.interactive import InteractiveBridgeGroup

    class ConsoleEnvironment(CaptureFeedback, RUABenchEnvironment):
        pass

    identity = verify_device(gpu)
    media = Preview(
        os.getenv("RUABENCH_CONSOLE_CODEC", "auto"),
        preview,
        mode=mode,
        encoder=os.getenv("RUABENCH_CONSOLE_ENCODER", "nvenc"),
    )
    config = episode_config(gpu, task, seed, mode, tactile, source)
    configure_warp_cache()
    group = InteractiveBridgeGroup(1, plan_paths=True)
    bridge = group.select(0)
    session = SimulationSession()
    run = ConsoleEnvironment(session, config, command_bridge=group)
    session.parallel = run
    session.exit_code = 1
    stopped = threading.Event()
    requests = queue.Queue()

    def read():
        try:
            for line in sys.stdin:
                msg = json.loads(line)
                if msg.get("type") == "close":
                    break
                requests.put(msg)
        finally:
            stopped.set()
            run.cancel()

    def process():
        try:
            m = bridge.get_metadata(timeout_s=600)
            if source and m.get("robot_profile") != "fr3_sharpa":
                raise RuntimeError("The host did not enable the requested hand configuration.")
            a = Adapter(
                bridge, m, emit=emit, preview=preview, external=external, wrist=wrist, media=media
            )
            emit(
                "meta",
                episode=m["episode_id"],
                entry_id=config.task_id,
                gpu_uuid=identity,
                instruction=m["instruction"],
                cameras=m["cameras"],
                preview=a.preview,
                **media.info,
                tactile=m.get("tactile_feedback", False),
                mode=m["mode"],
                budget=config.run.max_sim_time_s,
            )
            a.snapshot()

            def watch():
                interval = (
                    1.05
                    if preview == "compact"
                    else 1 / VIDEO_HZ
                    if media.codec == "h264"
                    else 0.12
                )
                last = time.monotonic()
                while not bridge.closed.is_set():
                    period = interval if mode != "offline" or a.moving.is_set() else 0.65
                    if stopped.wait(max(0, last + period - time.monotonic())):
                        break
                    last = time.monotonic()
                    try:
                        if mode != "offline" or a.moving.is_set() or a.restart:
                            a.snapshot()
                        else:
                            data = a.call("motion_state")
                            emit("alive", sim=data["sim_time_s"])
                    except Exception as e:
                        if bridge.closed.is_set():
                            break
                        emit("notice", message=str(e)[:180])

            threading.Thread(target=watch, daemon=True).start()
            while not stopped.is_set() and not bridge.closed.is_set():
                try:
                    req = requests.get(timeout=0.2)
                except queue.Empty:
                    continue
                try:
                    try:
                        a.moving.set()
                        data = a.execute(req)
                    finally:
                        a.moving.clear()
                    emit("done", id=req["id"], data=data)
                except Exception as e:
                    traceback.print_exc()
                    emit(
                        "failed",
                        id=req["id"],
                        error=str(e)[:360],
                        unknown=isinstance(e, TimeoutError),
                    )
        except Exception as e:
            traceback.print_exc()
            if not stopped.is_set():
                emit("error", message=str(e)[:350])
                run.cancel()

    threading.Thread(target=read, daemon=True).start()
    control = threading.Thread(target=process, daemon=True)
    control.start()
    try:
        emit("loading", message="Starting Isaac Sim and the path planner")
        report = run.run()
        control.join(timeout=4)
        session.exit_code = 0 if report.get("valid") else 1
        emit_terminal(report, bridge.last_observation, task, stopped=stopped.is_set())
    finally:
        stopped.set()
        group.close()
        session.close()


if __name__ == "__main__":
    wire = os.fdopen(os.dup(1), "wb")
    wire_lock = threading.Lock()
    os.dup2(2, 1)
    try:
        run_worker()
    except BaseException as exc:
        traceback.print_exc()
        emit("error", message=str(exc)[:420] or type(exc).__name__)
        raise
