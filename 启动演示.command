#!/bin/bash
cd -- "$(dirname -- "$0")" || exit 1
export PYTHONPYCACHEPREFIX="$PWD/.runtime/pycache"
STAMP="$(date +%Y%m%d-%H%M%S)"
DATA_DIR="$PWD/.runtime/pre-demo-$STAMP"
mkdir -p "$DATA_DIR" || exit 1
echo "富尔达演示剧本：许恩费尔德走廊 1989"
echo "独立演示存档：$DATA_DIR"
echo "地址：http://127.0.0.1:8767"
python3 server.py --scenario scenarios/fulda-demo --data-dir "$DATA_DIR" --port 8763 --open
printf '\n演示服务已停止。按回车关闭窗口。'
read -r
