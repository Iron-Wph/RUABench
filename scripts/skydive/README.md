# RUABench interactive console and evaluation tools

[Chinese setup guide](README.zh-CN.md)

The RUABench console is designed for CUA models such as Skydive. Models use camera views, keyboard and mouse controls, and action receipts to operate the simulated robot. People can try the same tasks on the same page. The workstation needs Python 3.9+ and a modern browser. Install OpenSSH if you use a separate simulation host. Isaac Sim, cuRobo and the assets stay on the Linux host. The console never opens an agent session or sends prompts to an external service.

## Set up the simulation host

Follow the setup guide in the RUABench repository to prepare the Isaac and planner environments and the USD assets. The console also uses Pillow in the Isaac environment to encode PNG and JPEG previews. The host needs Bash, GNU coreutils, tar, awk, flock and nvidia-smi.

On the host, copy the included `remote-env.example.sh` to `~/.config/ruabench/skydive.env` and edit the paths for your installation. From a checkout with the console under `scripts/skydive`, use the commands below. The sample uses the directories created by `scripts/install.sh`.

```sh
mkdir -p "$HOME/.config/ruabench"
cp -n scripts/skydive/remote-env.example.sh "$HOME/.config/ruabench/skydive.env"
chmod 600 "$HOME/.config/ruabench/skydive.env"
```

The host sources this trusted shell file at startup. Use absolute paths. `RUABENCH_PROJECT_ROOT` points to the checkout, and `RUABENCH_USD_ASSETS` points to the asset directory containing `scenes` and `robots`. Include any environment activation normally needed for your Isaac installation. Use a short ASCII path (at most 80 bytes after resolution) for `RUABENCH_COMPILER_TMP_ROOT` if the default under your home directory is too long.

## Local launch on Linux

Once the simulation environment is ready, run these commands from the console directory, which contains `start.py`. Without a configured host the launcher uses local process pipes. Use `--local` to override a saved SSH host.

```sh
python3 start.py --local --check --task W-U07
python3 start.py --local --idle --open
```

## Connect from another workstation

Configure a host alias such as `simulation-host` in your OpenSSH config. Verify the server fingerprint through a trusted channel and enroll the host key before using the console. Configure any jump host with `ProxyJump`. SSH handles keys, agents and terminal prompts.

```sh
cd scripts/skydive
python3 start.py --host simulation-host --show-config
python3 start.py --host simulation-host --list-tasks
python3 start.py --host simulation-host --task W-U07 --check
python3 start.py --host simulation-host --task W-U07 --seed 100064 --mode offline --idle --open
```

The local service binds to [127.0.0.1:8765](http://127.0.0.1:8765/). To save a remote host for `Start-Mac.command`, `Start-Windows.cmd` or `start.sh`, copy [settings.example.json](settings.example.json) to `settings.json` and set the host. The example waits for a browser start request. With no settings file the launcher starts the episode immediately unless you pass `--idle`. Use `--no-idle` to start immediately with the example file.

Use `--config settings.lab.json` to select a different file. CLI flags override that file. Use `--show-config` to inspect the settings locally before connecting. Keep passwords and key contents out of configuration files. The launcher uses the workstation's OpenSSH client for authentication.

| Setting | Use |
| --- | --- |
| `host` | Use `null` for local Linux or supply an IPv4 address, hostname or SSH alias. |
| `user`, `ssh_port`, `identity_file` | Optional SSH overrides. Use an existing local private key path. |
| `jump_host`, `connect_timeout` | Optional jump host alias and connection timeout in seconds (default 8). Omit the jump host to honor the SSH configuration. |
| `remote_profile` | Name of the server profile under `~/.config/ruabench/` without the `.env` suffix. Defaults to `skydive`. |
| `tactile` | Set to `true` for tactile feedback in the check and initial episode. Defaults to `false`. |
| `port` | Browser port on this computer (default 8765). Choose another port to run a different connection alongside an existing console. |
| `external_camera`, `wrist_camera` | Two distinct stream names from the same episode. The defaults select `external` and the active arm’s wrist channel. The fallback is the reported primary camera or `wrist`. An explicit wrist channel stays pinned when changing arms. |
| `preview` | Use `standard` for 640 × 480 previews or `compact` for 320 × 240 at a lower refresh rate. |
| `codec` | Choose `auto` (default), `png`, `jpeg` or `h264`. Compact mode supports `auto` and `jpeg` only. |
| `encoder` | H.264 uses `nvenc` by default. Set `x264` to encode on the simulation host CPU. |
| `task`, `mode`, `seed`, `gpu`, `idle` | Exact registry ID (null selects the first entry), clock preset, scene seed, idle GPU index (null for auto) and whether to wait for a browser start. |

For example, run `python3 start.py --host 192.0.2.24 --user robot --ssh-port 22 --jump-host gateway --preview compact --idle --open` with your own address, username and jump alias. Use `--batch` for noninteractive SSH or `--logs DIR` for a different local log directory.

`--check` checks Python dependencies and any SSH connection, resolves the requested task and checks robot asset paths without opening Isaac Sim. A successful check does not guarantee that all scene objects will load. It reports whether an idle GPU is visible. Starting a run checks again and refuses a busy GPU, including one selected via `--gpu`.

Both paths use the same episode configuration and set `CUDA_DEVICE_ORDER=PCI_BUS_ID`. When a card is selected, the launcher requires exactly one visible CUDA device. It matches CUDA device 0 to a unique `nvidia-smi` entry by PCI bus ID and checks that the GPU index and UUID match the selected card.

Use `--remote-profile lab` to select `lab.env` for every step, and add `--tactile` when checking a tactile run. The check respects a numeric `CUDA_VISIBLE_DEVICES` list and skips devices with a compute process, memory use of 400 MiB or more, or utilization of 10% or more. This is a point-in-time check. Use your scheduler's allocation on a managed cluster.

## Camera previews

The launcher starts a new interactive episode. A remote run carries both views, state, commands and receipts through the same SSH session. The browser connects only to the loopback service. Install `wsproto` in the launcher's Python environment with `python3 -m pip install "wsproto>=1.2,<2"` to use the read-only WebSocket at `/stream`. The browser uses binary HTTP at `/view` when WebSocket is unavailable. Actions continue to use `/action`. The JSON endpoint `/state` includes stills under `png` or `jpg` and only image metadata for H.264.

| Preview settings | Format for the two views | Update interval during continuous runs |
| --- | --- | --- |
| Standard, automatic, offline | Lossless PNG, 640 × 480 per view | Updates on observations and while moving |
| Standard, automatic, low / medium / realtime | H.264, two 640 × 480 views in one 1280 × 480 frame | Checks for a new pair every 50 ms |
| Standard, `--codec jpeg` | JPEG, quality 92, 4:4:4, 640 × 480 per view | About 120 ms |
| Compact | JPEG, quality 44, 320 × 240 per view | About 1.05 s |

The launcher applies `auto` to the mode selected for each episode, including changes in the browser. The simulation host needs PyAV with `h264_nvenc` and an NVENC-capable GPU for the default H.264 encoder. In the Isaac environment, you can install PyAV with `python -m pip install av==16.1.0`. If your GPU lacks NVENC, use `--encoder x264` with a PyAV build that includes `libx264`. This changes only the video encoder. Isaac Sim still requires a GPU.

Run the check for the same mode, host and encoder you plan to use. For example, to check and start a realtime session on the local machine, run the following commands.

```sh
python3 start.py --local --mode realtime --check
python3 start.py --local --mode realtime --open
```

The H.264 check encodes two test pairs. The browser needs WebCodecs H.264 decoding. If the selected encoder fails, the console reports the error and keeps the requested settings. Restart with a different encoder or `--codec jpeg` for older browsers.

H.264 uses QP 18, no B-frames and a keyframe at least every 20 encoded pairs. The simulator can produce fewer than 20 new pairs per second in the slower modes. With an explicit `--mode offline --codec h264`, every pair is a keyframe. Use the default PNG setting for lossless offline observations.

The task information panel shows the selected channels and the pose at capture (`view_pose`). Live robot feedback can be newer. Both camera views update together. Click **Refresh**, enable keyboard controls and press comma to read the latest state without moving the arm. Picking uses the displayed frame's native depth even in compact mode. If that frame has expired, pick again. Recording and scoring run on the simulation host.

## Operate one episode

The console and prompt generator default to English. Click **ZH** to switch to Chinese and use `python3 -m app.prompt --lang zh`. Switching languages reloads the page while the episode continues. The console keeps the original task instruction in both languages.

Use `--list-tasks` or open **Session** from the mode menu. The console reads `ruabench/task/catalogue.json` from the selected simulation host. Search by ID or name. **Refresh list** reloads it without starting a simulator or interrupting an active episode. Use the complete ID from the list. For example, `BOOK-EXTRACT-01` and `BOOK-EXTRACT-01-DEX` are distinct configurations. Existing settings that used a short ID for a dexterous hand must select the explicit hand entry.

On older hosts without separate hand entries, the console can show entries marked **compatible** if the server has the FR3 model and the upstream catalogue declares a matching source and embodiment. In a standalone copy, place the project's unmodified `ruabench/task/catalogue.json` beside `start.py` for this compatibility feature. Native entries take priority. The runner chooses the scene from the selected task. Opening this menu requires no evaluation layout.

The episode supplies the instruction, time budget, camera names, joint names and limits, supported commands and measured tool state. The page uses these fields to select buttons, keyboard shortcuts and JSON examples. A new task that uses these existing controls needs no console changes. A new action type or sensor format needs explicit adapter support. This console expects two RGB streams with synchronized native depth, a 640 × 480 camera configuration and the interactive bridge.

Select an arm in the header for keyboard control, point picking and single-arm actions. Each arm keeps its own waypoints. Switching clears the selected point and turns off keyboard mode. Stale or mismatched commands are rejected.

On dual-arm robots, use **Both arms** to choose one action per side and **Run together** to start both on the same control tick. Select `dual` in the command list for an editable example with the actual arm IDs. Pair Cartesian moves in each arm’s base frame, or combine gripper, hand and joint actions. Both plans must succeed before submission. Check the two measured results in the receipt or read `motion_state`. The native dual ARX5 + Sharpa planner validates both sampled paths, starting poses and hand positions before accepting the first step. Dual grippers lack this preflight. Keep the arms apart and avoid crossing paths.

In `offline`, the clock pauses between commands. In `low`, `medium` and `realtime`, the clock advances continuously at ⅛×, ¼× and 1× respectively. The setup menu selects the task, clock, seed and optional tactile feedback. Starting a new episode closes the current one.

- Press **K** to enable movement keys, **/** for the current arm’s key map and **Esc** to disable. Losing window focus disables keyboard control. W/S, A/D and R/F translate along the base axes. Use 1/2/3 to select 5/10/20 mm and comma to query `motion_state`.
- Click a camera image to read a point using the depth map from that frame. When a reference point is available the period key takes one bounded step toward the selected point. On compatible hands presets 7/8/9/0 target thumb-to-index pad distances. They do not measure grip force. The wrist rotation targets the selected end pose without adjusting a trajectory mid-motion.
- Wait for the action receipt before the next command. Motion locks if observations go stale. If a connection drops, check the history and measured state before continuing. The console does not replay uncertain commands.
- Use **Finish** to request the native verdict. Closing an active simulation from the setup menu cancels the run. Closing a browser tab leaves the local service running. Stop the service with Ctrl+C. Inactive sessions are released after one hour with no pending action.

## Manual and automated tests

The console contains the task instruction, views, robot controls and receipts.

- For a manual test, start an episode, wait for both views and send [the manual instructions](prompts/en/manual.txt) to Skydive or another browser agent. To include the current native instruction, episode ID and shortcuts, open a second terminal in `scripts/skydive` and use the output of `python3 -m app.prompt --lang en` instead. This reads only the local `/state` endpoint. Reuse any `--config` or `--port` override.
- For an automated test, give [the launch instructions](prompts/en/automatic.txt) and trial settings to a model with access to the workstation terminal, browser and Skydive. It prepares a fresh session, checks the connection, starts one trial, forwards the current episode prompt and collects the native result. To use another browser agent, replace the name Skydive in the instructions.

## Evaluate runs

From `scripts/skydive`, generate a schedule or export CSV without starting the simulator.

```sh
python3 app/evaluate.py --plan --tasks W-U07 BOOK-EXTRACT-01-DEX --rounds 15 --seed 100064 > plan.csv
python3 app/evaluate.py logs/actions.jsonl > episodes.csv
python3 app/evaluate.py --summary logs/actions.jsonl > summary.csv
```

Supply any distinct registered IDs after `--tasks`. The example interleaves two tasks across four presets and 15 seeds for a total of 120 episodes. It only prints the schedule. The local action log records submissions, intermediate receipts and terminal reports. Only terminal reports enter the export. Counted actions include queries and clicks that submit commands. Receipt updates do not add actions.

For native archives, pass one or more `episode/env_0/result.json` files instead of the log. Keep `episodes/<episode_id>/episode_metrics.json` beside the result to include native AT-Score. An optional sibling `actions.json` saved from `/history` supplies action counts. The exporter checks episode identities and rejects duplicates.

The summary groups by the full selected task ID, difficulty preset, preview size, codec, encoder and encoding parameters. Missing preview settings in older logs or native results appear as blank fields in separate groups. For a compatibility run, the console log retains both the requested ID and the native source ID. A standalone native result may contain only the source ID. Use the console log to separate such variants. It reports total and valid episodes, success rate among valid episodes, mean native score (0–100) and mean native AT-Score (0–100) with their sample counts. Invalid runs are excluded from the means. Missing measurements and offline AT-Score stay blank. No manual overrides or reconstructed scores are applied.

The host keeps per-run files under `~/.local/state/ruabench/skydive/runs/<run>/` and permits one active console per Unix account. The workstation keeps `settings.json` and `logs/` local. Review these private files before sharing. For a remote run, the launcher uploads the startup script and worker package over SSH. The local UI uses bundled [Tabler icons](web/Tabler-LICENSE.txt).
