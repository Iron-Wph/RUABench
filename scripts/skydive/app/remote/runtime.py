"""Linux episode setup shared by --check and the live worker."""

import importlib.util
import os
import sys
from pathlib import Path


def verify_device(gpu):
    from ruabench.env.session import CudaDevices

    expected = os.environ["RUABENCH_CONSOLE_GPU_UUID"]
    visible = CudaDevices.inventory()
    if len(visible) != 1 or visible[0]["cuda_ordinal"] != 0:
        raise RuntimeError(f"Expected only CUDA device 0 for GPU {gpu}, got {visible}")

    # CUDA and NVML can report different UUIDs for the same PCI device in a container.
    _, roles = CudaDevices.resolve_roles({"renderer": 0})
    device = roles["renderer"]
    if (
        device["pci_bus_id"] != visible[0]["pci_bus_id"]
        or device["rtx_gpu_index"] != int(gpu)
        or device["nvml_uuid"].lower() != expected.lower()
    ):
        raise RuntimeError(
            f"GPU {gpu} ({expected}) does not match the visible CUDA device: {device}"
        )
    return expected


def episode_config(gpu, task, seed, mode, tactile, source=""):
    from ruabench.runner import resolve_episode
    from ruabench.runner.cli import episode_parser

    root = Path.cwd()
    args = [
        "--task",
        source or task,
        "--seed",
        seed,
        "--difficulty",
        mode,
        "--output",
        str(root / "episode"),
        "--device",
        "cpu",
        "--physics-hz",
        "200",
        "--joint-control-hz",
        "200",
        "--control-hz",
        "20",
        "--camera",
        "--depth",
        "--camera-hz",
        "20",
        "--width",
        "640",
        "--height",
        "480",
        "--enable-planner",
        "--planner-python",
        os.environ["PLANNER_PY"],
        "--planner-cache",
        str(root.parent.parent / "planner-cache"),
    ]
    if gpu:
        args.extend(["--gpu-id", gpu])
    if source:
        # Only for pre-registration servers, from the upstream catalogue's source_task_id.
        robot = (
            Path(os.environ["RUABENCH_PROJECT_ROOT"]) / "ruabench/configs/robots/fr3_sharpa.yaml"
        )
        args.extend(["--robot-config", str(robot)])
    args.append("--tactile-feedback" if tactile else "--no-tactile-feedback")
    values = vars(episode_parser().parse_args(args))
    values.update(evaluation_method_kind="agent")
    return resolve_episode(values, parallel=True, interactive=True)


def check(gpu, task, seed, mode, tactile, source):
    for package in ("numpy", "scipy", "PIL", "isaacsim", "ruabench"):
        if importlib.util.find_spec(package) is None:
            raise SystemExit("Missing " + package)
    if gpu:
        print(f"Verified GPU {gpu}: {verify_device(gpu)}")
    from ..preview import Preview, resolve

    codec = resolve(os.getenv("RUABENCH_CONSOLE_CODEC", "auto"), mode, "standard")
    if codec == "h264":
        import numpy as np

        encoder = os.getenv("RUABENCH_CONSOLE_ENCODER", "nvenc")
        if encoder == "nvenc" and not gpu:
            raise RuntimeError("An idle GPU is required to check NVENC.")
        sample = np.zeros((480, 640, 3), dtype=np.uint8)
        media = Preview(codec, "standard", mode=mode, encoder=encoder)
        media.pair([sample, sample], restart=True)
        media.pair([sample, sample])
        print(f"{media.info['encoder']} encoded two synchronized camera pairs.")
    config = episode_config(gpu, task, seed, mode, tactile, source)
    for arm, profile in config.environment.robot.arms.items():
        for key in ("usd_path", "planner_model"):
            path = profile.get(key)
            if not path or (Path(path).is_absolute() and not Path(path).is_file()):
                raise SystemExit("Missing " + arm + " " + key + ": " + str(path))
        print(arm, profile.get("name", ""), "OK")


if __name__ == "__main__":
    gpu, task, seed, mode, sensing, source = sys.argv[1:]
    check(gpu, task, seed, mode, sensing == "touch", source)
