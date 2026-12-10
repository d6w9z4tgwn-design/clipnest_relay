#!/bin/zsh
set -eu

SCRIPT_DIR="${0:A:h}"
PROJECT_DIR="${SCRIPT_DIR:h}"
OUTPUT_PATH="${1:-${PROJECT_DIR:h}/clipnest_relay-full-migration.zip.enc}"
API_SERVICE="ClipNest Relay YouTube Data API Key"
PIN_SERVICE="ClipNest Relay Pairing PIN"
SESSION_SERVICE="ClipNest Relay Session Secret"
MIGRATION_SERVICE="ClipNest Relay Migration Password"

if [[ -e "$OUTPUT_PATH" ]]; then
  print -u2 "出力先が既にあります: $OUTPUT_PATH"
  exit 1
fi

API_KEY="$(security find-generic-password -a "$USER" -s "$API_SERVICE" -w)"
PAIRING_PIN="$(security find-generic-password -a "$USER" -s "$PIN_SERVICE" -w)"
SESSION_SECRET="$(security find-generic-password -a "$USER" -s "$SESSION_SERVICE" -w)"

if MIGRATION_PASSWORD="$(security find-generic-password -a "$USER" -s "$MIGRATION_SERVICE" -w 2>/dev/null)"; then
  :
else
  MIGRATION_PASSWORD="$(openssl rand -base64 32)"
  security add-generic-password -U -a "$USER" -s "$MIGRATION_SERVICE" -w "$MIGRATION_PASSWORD"
fi

STAGING_DIR="$(mktemp -d "${TMPDIR:-/tmp}/clipnest-relay-migration.XXXXXX")"
trap 'rm -rf "$STAGING_DIR"' EXIT

mkdir -p "$STAGING_DIR/clipnest_relay"
rsync -a --exclude '.venv/' --exclude '__pycache__/' --exclude '*.pyc' --exclude '.DS_Store' \
  "$PROJECT_DIR/" "$STAGING_DIR/clipnest_relay/"

umask 077
{
  print -r -- "export YOUTUBE_API_KEY=${(q)API_KEY}"
  print -r -- "export CLIPNEST_RELAY_PAIRING_PIN=${(q)PAIRING_PIN}"
  print -r -- "export CLIPNEST_RELAY_SESSION_SECRET=${(q)SESSION_SECRET}"
} > "$STAGING_DIR/clipnest_relay/.relay-credentials.zsh"

(
  cd "$STAGING_DIR"
  zip -rq migration.zip clipnest_relay
)
openssl enc -aes-256-cbc -pbkdf2 -salt -in "$STAGING_DIR/migration.zip" -out "$OUTPUT_PATH" -pass "pass:$MIGRATION_PASSWORD"

unset API_KEY PAIRING_PIN SESSION_SECRET MIGRATION_PASSWORD
print "暗号化移送パッケージを作成しました: $OUTPUT_PATH"
print "復元時のパスワードは、このMacのKeychain（$MIGRATION_SERVICE）に保存されています。"
