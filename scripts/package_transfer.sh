#!/bin/zsh
set -eu

SCRIPT_DIR="${0:A:h}"
PROJECT_DIR="${SCRIPT_DIR:h}"
OUTPUT_PATH="${1:-${PROJECT_DIR:h}/clipnest_relay-transfer.zip}"

if [[ -e "$OUTPUT_PATH" ]]; then
  print -u2 "出力先が既にあります: $OUTPUT_PATH"
  exit 1
fi

cd "${PROJECT_DIR:h}"
zip -rq "$OUTPUT_PATH" clipnest_relay \
  -x 'clipnest_relay/.venv/*' \
  -x 'clipnest_relay/data/*' \
  -x 'clipnest_relay/**/__pycache__/*' \
  -x 'clipnest_relay/**/*.pyc' \
  -x 'clipnest_relay/.DS_Store'

print "移送パッケージを作成しました: $OUTPUT_PATH"
