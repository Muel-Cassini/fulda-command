#!/bin/bash
cd -- "$(dirname -- "$0")" || exit 1
export PYTHONPYCACHEPREFIX="$PWD/.runtime/pycache"
STAMP="$(date +%Y%m%d-%H%M%S)"
DATA_DIR="$PWD/.runtime/novel-gap-$STAMP"
mkdir -p "$DATA_DIR" || exit 1
echo "《缺口》富尔达篇演示——1989 年 6 月，第 143 装甲营 322 车"
echo "本地规则 AI 对战；不需要任何模型 API。"
echo "独立演示存档：$DATA_DIR"
echo "地址：http://127.0.0.1:8769"
python3 server.py --scenario scenarios/fulda-gap --data-dir "$DATA_DIR" --port 8769 --open
printf '\n演示服务已停止。按回车关闭窗口。'
read -r
