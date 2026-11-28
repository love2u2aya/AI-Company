#!/bin/bash
# Claude Listener 起動スクリプト（Mac）。Claude起動*.command から呼ばれる。
cd "$(dirname "$0")/.." || exit 1

fail() { echo; echo "[エラー] $1"; read -r -p "Enter キーで閉じます"; exit 1; }

# 1. Python 環境（初回のみ）
if [ ! -x .venv/bin/python ]; then
  echo "[準備] 初回のため Python 環境を作成します（数分かかります）…"
  command -v python3 >/dev/null || fail "Python が見つかりません。python.org から Python 3.12 を入れてください。"
  python3 -m venv .venv || fail "Python 環境の作成に失敗しました。"
fi

# 2. requirements.txt が変わったらライブラリを入れ直す
if ! cmp -s requirements.txt .venv/installed-requirements.txt; then
  echo "[準備] ライブラリをインストールします…"
  .venv/bin/python -m pip install --upgrade pip >/dev/null
  .venv/bin/python -m pip install -r requirements.txt || fail "ライブラリのインストールに失敗しました。上のメッセージを確認してください。"
  cp requirements.txt .venv/installed-requirements.txt
fi

# 3. API キー
if [ -z "$ANTHROPIC_API_KEY" ]; then
  fail "ANTHROPIC_API_KEY が設定されていません。ターミナルで次を1回実行してから、もう一度ダブルクリックしてください：
  echo 'export ANTHROPIC_API_KEY=\"sk-ant-...\"' >> ~/.zshrc"
fi

# 4. 起動
.venv/bin/python listener.py "$@"
