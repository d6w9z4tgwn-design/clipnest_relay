#!/bin/zsh
set -eu

SCRIPT_DIR="${0:A:h}"
PROJECT_DIR="${SCRIPT_DIR:h}"
KEYCHAIN_SERVICE="ClipNest Relay YouTube Data API Key"
PAIRING_KEYCHAIN_SERVICE="ClipNest Relay Pairing PIN"
SESSION_KEYCHAIN_SERVICE="ClipNest Relay Session Secret"

if [[ ! -x "$PROJECT_DIR/.venv/bin/uvicorn" ]]; then
  print -u2 "先に README の手順で仮想環境と依存関係を準備してください。"
  exit 1
fi

# The key never enters the project directory or browser. Running without one is valid.
if API_KEY="$(security find-generic-password -a "$USER" -s "$KEYCHAIN_SERVICE" -w 2>/dev/null)"; then
  export YOUTUBE_API_KEY="$API_KEY"
  unset API_KEY
else
  print "YouTube APIキーなしで起動します（履歴候補とyt-dlp検索は利用できます）。"
fi

if PAIRING_PIN="$(security find-generic-password -a "$USER" -s "$PAIRING_KEYCHAIN_SERVICE" -w 2>/dev/null)"; then
  :
else
  PAIRING_PIN="$(jot -r 1 100000 999999)"
  security add-generic-password -U -a "$USER" -s "$PAIRING_KEYCHAIN_SERVICE" -w "$PAIRING_PIN"
fi
export CLIPNEST_RELAY_PAIRING_PIN="$PAIRING_PIN"
print ""
print "ClipNest Relay のペアリングPIN: $PAIRING_PIN"
print "スマホでRelayを開き、この6桁を入力してください。"
print ""
unset PAIRING_PIN

if SESSION_SECRET="$(security find-generic-password -a "$USER" -s "$SESSION_KEYCHAIN_SERVICE" -w 2>/dev/null)"; then
  :
else
  SESSION_SECRET="$(openssl rand -hex 32)"
  security add-generic-password -U -a "$USER" -s "$SESSION_KEYCHAIN_SERVICE" -w "$SESSION_SECRET"
fi
export CLIPNEST_RELAY_SESSION_SECRET="$SESSION_SECRET"
unset SESSION_SECRET

cd "$PROJECT_DIR"
exec .venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8787
