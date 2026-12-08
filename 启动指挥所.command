#!/bin/bash
cd -- "$(dirname -- "$0")" || exit 1
export PYTHONPYCACHEPREFIX="$PWD/.runtime/pycache"
python3 server.py --open
printf '\n服务已停止。按回车关闭窗口。'
read -r
