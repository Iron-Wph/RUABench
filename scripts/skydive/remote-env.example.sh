# On the Linux simulator, copy to ~/.config/ruabench/skydive.env and edit.
# Use the same interpreters and asset tree as the RUABench interactive runner.
export RUABENCH_PROJECT_ROOT="$HOME/RUABench"
export RUABENCH_USD_ASSETS="$RUABENCH_PROJECT_ROOT/assets"
export ENV_PY="$RUABENCH_PROJECT_ROOT/.venv-isaac/bin/python"
export PLANNER_PY="$RUABENCH_PROJECT_ROOT/.venv-planner/bin/python"
# If required by your installation, source its environment setup here.
