# ClipNest Relay

低速回線向けの、個人利用用音声リレーです。スマホは YouTube の媒体URLを直接取得せず、家庭内/自分のPC上で動かす Relay から低ビットレート Opus 音声だけを受け取ります。

## なぜこの構成か

- **128kbps回線でも止まりにくい**: `ultra` は Opus 12kbps / 16kHz / モノラル。コンテナ等の余裕を含めても、128kbpsの下で十分にバッファを増やせます。
- **開始が速い**: PCは要求された動画だけを `yt-dlp` で解決し、FFmpegで4秒単位のHLSへ変換します。最初の区間ができた時点で再生できます。
- **シークできる**: 完成済みの区間は通常のHLSとして再利用し、同じ動画・同じ品質の再変換を避けます。
- **検索体験を分離**: YouTube検索・候補はPCで行い、UIは検索履歴、候補、再生キューを持ちます。検索スコアの「精度」を偽って独自に作るのではなく、YouTube/yt-dlpが返す検索順位を基準にします。

`yt-dlp` は頻繁に更新が必要です。利用前に、自分の地域・YouTube・コンテンツ権利者の利用条件に従ってください。ログイン情報、Cookie、認証回避、DRM回避はこのプロトタイプでは扱いません。

## 起動

PCに `ffmpeg` と `yt-dlp` を入れたうえで、別の仮想環境で依存を入れます。

```sh
cd clipnest_relay
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --host 0.0.0.0 --port 8787
```

同じWi-Fiの端末で `http://PCのLANアドレス:8787` を開きます。インターネットへ公開する用途ではありません。外部から使いたい場合は、認証付きVPN（Tailscale等）経由にしてください。

検索候補は、まずPC上の検索履歴から即時に返ります。さらにYouTube由来の候補を増やす場合は、Google CloudでYouTube Data API v3を有効にし、PCだけにAPIキーを設定します。キーをスマホやブラウザのJavaScriptに書かないでください。

```sh
export YOUTUBE_API_KEY='作成したAPIキー'
uvicorn app.main:app --host 0.0.0.0 --port 8787
```

### macOS Keychainへ保存する（推奨）

毎回キーを入力したくない場合は、次を一度だけ実行します。入力中のキーは画面に表示されず、プロジェクトのファイルにも保存されません。

```sh
read -s "YT_KEY?YouTube APIキーを貼り付け: "; echo
security add-generic-password -U -a "$USER" -s 'ClipNest Relay YouTube Data API Key' -w "$YT_KEY"
unset YT_KEY
```

以後は次だけで起動できます。

```sh
./scripts/run_relay.sh
```

初回起動時に、Relayは6桁の端末ペアリングPINを自動生成してmacOS Keychainへ保存します。`./scripts/run_relay.sh` を実行したサーバーPCのターミナルにも、その場でPINが表示されます。スマホでRelayを開いた際、そのPINを入力します。後から確認する場合:

```sh
security find-generic-password -a "$USER" -s 'ClipNest Relay Pairing PIN' -w
```

一度ペアリングしたスマホのセッションは30日間有効で、Relayの再起動後も維持されます。セッション署名用の秘密鍵もサーバーMacのKeychainにのみ保存されます。PINまたはセッションをリセットしたい場合は、PINと `ClipNest Relay Session Secret` の両方をKeychainから削除してRelayを再起動してください。

PINを作り直す場合:

```sh
security delete-generic-password -a "$USER" -s 'ClipNest Relay Pairing PIN'
./scripts/run_relay.sh
```

キーを削除する場合:

```sh
security delete-generic-password -a "$USER" -s 'ClipNest Relay YouTube Data API Key'
```

入力停止から180ms後に候補を問い合わせ、同じ語句は10分間PCにキャッシュします。キーがない場合も履歴候補は動作します。Data APIは公式アプリと完全に同じ予測語彙を提供する公開APIではなく、関連する動画タイトルを返す公式検索APIです。

候補画像は最初の3件だけを遅延読込します。端末はYouTubeの画像URLへ直接接続せず、Relayが `96×54` の軽量JPEGへ縮小して7日間キャッシュしたものを受け取ります。画像が失敗しても候補テキストは表示されます。

## 品質プロファイル

| プロファイル | 音声 | 想定回線 | 用途 |
| --- | --- | --- | --- |
| `ultra` | Opus 12kbps / 16kHz / mono | 128kbps以下 | 会話・移動中の聞き流し |
| `lite` | Opus 20kbps / 24kHz / mono | 160kbps以上 | 音声中心 |
| `standard` | Opus 48kbps / 48kHz / stereo | 384kbps以上 | 音楽 |

PCのキャッシュは `CLIPNEST_RELAY_CACHE`（既定: `./data/cache`）に置かれ、30日経過した未アクセス項目を起動時に削除します。容量上限は運用環境に合わせて追加してください。

## APIの境界

- `GET /api/search?q=...` — yt-dlpの検索結果
- `GET /api/suggest?q=...` — ローカル履歴を優先した軽量候補
- `GET /thumb/{video_id}` — Relayが縮小・キャッシュした96×54 JPEG

## 別のPCのCodexへ引き継ぐ

`CODEX_HANDOFF.md` は、別端末のCodexへ渡すための実装状況・次の作業・安全上の注意をまとめた文書です。移送パッケージを作る場合:

```sh
./scripts/package_transfer.sh
```

生成される `clipnest_relay-transfer.zip` にはソースと引き継ぎ文書だけが入り、仮想環境、キャッシュ、APIキー、PIN、セッション秘密鍵は含みません。移送先で展開して `CODEX_HANDOFF.md` をCodexに渡してください。

### 同じRelay状態を別のMacへ復元する

APIキー、ペアリングPIN、セッション秘密鍵、検索履歴、画像キャッシュまで含める場合は、暗号化移送パッケージを使います。パスワードはソースMacのKeychainに保存され、パッケージには平文で入りません。

```sh
./scripts/package_full_migration.sh
```

`clipnest_relay-full-migration.zip.enc` を移送先Macへコピーし、同じmacOSユーザーのKeychainに移送パスワードを保存してから、空の移送先フォルダで実行します。

```sh
./scripts/import_full_migration.sh /移送元/clipnest_relay-full-migration.zip.enc
```

移送パスワードの確認・保存には次を使います。

```sh
security find-generic-password -a "$USER" -s 'ClipNest Relay Migration Password' -w
security add-generic-password -U -a "$USER" -s 'ClipNest Relay Migration Password' -w '移送元で確認したパスワード'
```
- `POST /api/prepare/{video_id}` — 変換を開始してHLS URLを返す
- `GET /media/{cache_key}/index.m3u8` — 生成中でも再読込できるプレイリスト

この最小版では、PCの処理負荷を守るため同時変換を2本に制限しています。公開サービス用には、利用者認証、リクエスト単位の許可、レート制限、ディスク容量上限、監査ログ、キュー基盤を追加してください。
