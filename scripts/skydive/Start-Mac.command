#!/bin/bash
cd "$(dirname "$0")" || exit 1
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
export PYTHONUTF8=1
if ! command -v python3 >/dev/null; then
  echo "请先安装 Python 3.9 或更高版本。"
  read -r -p '按回车关闭。'
  exit 1
fi
python3 -Bu start.py --open "$@"
result=$?
if [ "$result" != 0 ]; then read -r -p '启动未完成，按回车关闭。'; fi
exit "$result"
