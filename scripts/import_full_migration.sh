#!/bin/zsh
set -eu

INPUT_PATH="${1:?暗号化移送パッケージのパスを指定してください}"
DESTINATION="${2:-$PWD}"
MIGRATION_SERVICE="ClipNest Relay Migration Password"
API_SERVICE="ClipNest Relay YouTube Data API Key"
PIN_SERVICE="ClipNest Relay Pairing PIN"
SESSION_SERVICE="ClipNest Relay Session Secret"

if [[ ! -f "$INPUT_PATH" ]]; then
  print -u2 "パッケージが見つかりません: $INPUT_PATH"
  exit 1
fi
if [[ -e "$DESTINATION/clipnest_relay" ]]; then
  print -u2 "移送先に clipnest_relay が既にあります: $DESTINATION/clipnest_relay"
  exit 1
fi

MIGRATION_PASSWORD="$(security find-generic-password -a "$USER" -s "$MIGRATION_SERVICE" -w)"
STAGING_DIR="$(mktemp -d "${TMPDIR:-/tmp}/clipnest-relay-import.XXXXXX")"
trap 'rm -rf "$STAGING_DIR"' EXIT

openssl enc -d -aes-256-cbc -pbkdf2 -in "$INPUT_PATH" -out "$STAGING_DIR/migration.zip" -pass "pass:$MIGRATION_PASSWORD"
unzip -q "$STAGING_DIR/migration.zip" -d "$DESTINATION"

CREDENTIALS="$DESTINATION/clipnest_relay/.relay-credentials.zsh"
source "$CREDENTIALS"
security add-generic-password -U -a "$USER" -s "$API_SERVICE" -w "$YOUTUBE_API_KEY"
security add-generic-password -U -a "$USER" -s "$PIN_SERVICE" -w "$CLIPNEST_RELAY_PAIRING_PIN"
security add-generic-password -U -a "$USER" -s "$SESSION_SERVICE" -w "$CLIPNEST_RELAY_SESSION_SECRET"
rm -f "$CREDENTIALS"
unset YOUTUBE_API_KEY CLIPNEST_RELAY_PAIRING_PIN CLIPNEST_RELAY_SESSION_SECRET MIGRATION_PASSWORD

print "RelayとKeychain設定を復元しました: $DESTINATION/clipnest_relay"
