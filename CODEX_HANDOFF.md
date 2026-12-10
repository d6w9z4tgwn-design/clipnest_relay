# ClipNest Relay — Codex引き継ぎ

このフォルダは、低速回線向けの個人用YouTube音声Relayです。**サーバーPC**で動かし、スマホはブラウザから接続します。既存の `clipnest_android` は変更していません。

## 実装済み

- `yt-dlp` によるYouTube検索と音声URL解決
- FFmpegによる4秒HLS区間、Opus音声
  - `ultra`: 12kbps / 16kHz / mono
  - `lite`: 20kbps / 24kHz / mono
  - `standard`: 48kbps / 48kHz / stereo
- 96×54 JPEGのRelay経由サムネイル。候補は先頭3件だけ遅延読込。
- YouTube Data APIキーがある場合の候補拡張。キーは `YOUTUBE_API_KEY` 環境変数のみで使用。
- 6桁PINによる端末ペアリング。認証済み端末だけが検索、音声、画像へアクセスできる。
- PINとセッション署名用秘密鍵はmacOS Keychainに保存する `scripts/run_relay.sh`。
- 署名済みセッションは30日間有効で、Relayを再起動しても維持される。

## 重要な制約

- YouTubeアカウントの登録チャンネル・自分のチャンネルにはOAuth実装が必要で、**未実装**。
- YouTubeのホーム推薦・視聴履歴を公開APIから同期することはできない。
- 外出先からの接続は、公開ポートではなくTailscale等のVPN経由を想定。
- `run_relay.sh` はmacOS Keychainと `jot` を使う。Linux用サーバーでは秘密情報の保存方法を置き換える必要がある。

## 実機テスト手順

1. サーバーMacで `./scripts/run_relay.sh` を実行。
2. ターミナルに表示されるPINを控える。
3. 同一LANのスマホで `http://サーバーのLAN_IP:8787` を開く。
4. PINを入力し、「ずんだもん」等を検索して候補・画像・音声を確認。
5. サーバーを再起動し、スマホで認証が維持されることを確認。
6. Tailscale導入後、モバイル回線から同様に確認。

## 開発コマンド

```sh
cd clipnest_relay
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
./scripts/run_relay.sh

# 検証
.venv/bin/python -m unittest discover -s tests -v
```

## 次に着手する候補

1. 実機で128kbps制限下の再生開始時間・途切れを測定する。
2. Tailscale経由のスマホ接続を確認する。
3. 社内LANで使うならHTTPS、端末一覧/失効、監査ログを追加する。
4. OAuthを追加する場合は、読み取り専用で `channels.list(mine=true)` と `subscriptions.list(mine=true)` に限定する。

## 移送時の注意

このパッケージには `.venv/`、`data/`、KeychainのAPIキー、PIN、セッション秘密鍵を含めません。移送先では依存関係を再インストールし、APIキー/PINを移送先のKeychainへ作成してください。
