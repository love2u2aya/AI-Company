#!/bin/bash
# 家用：PC のマイクで聞き取る。
# オプションを足すときは EXTRA_ARGS に書く（例: EXTRA_ARGS="--voice 8 --speed 1.2"）
EXTRA_ARGS=""
exec "$(dirname "$0")/scripts/run_mac.sh" $EXTRA_ARGS
