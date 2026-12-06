#!/bin/zsh
cd "$(dirname "$0")/.." || exit 1
task_python="$PWD/.venv/bin/python"
if [[ ! -x "$task_python" ]]; then
  task_python="$HOME/.cache/codex-runtimes/codex-primary-runtime/dependencies/python/bin/python3"
fi
if [[ ! -x "$task_python" ]]; then
  task_python="$(command -v python3)"
fi
"$task_python" -m scripts.launch_workbench --port 8768 --open
if [[ $? -ne 0 ]]; then
  echo '请按上方提示处理。依赖及操作方法见 README.md。'
  read -k 1 '?按任意键关闭'
fi
