#!/bin/bash
# Zoom 用：仮想オーディオ（ZOOM.md 参照）で会議に参加する。
# オプションを足すときは EXTRA_ARGS に書く（例: EXTRA_ARGS="--voice 8 --followup-sec 10"）
EXTRA_ARGS=""
exec "$(dirname "$0")/scripts/run_mac.sh" --zoom $EXTRA_ARGS
