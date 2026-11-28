# Kindle カレンダー

初代 Kindle Paperwhite（EY21、ファームウェア 5.6.1.1 で想定）を、Google カレンダーと連動する卓上カレンダーにします。
Kindle の脱獄（ジェイルブレイク）は不要で、標準の「体験版ウェブブラウザ」で表示します。

<img src="docs/sample.png" width="379" alt="表示例">

- 上半分：今月のカレンダー（今日は黒、日曜・祝日は灰色、予定のある日に点）
- 下半分：今日と明日の予定を時刻順に大きく表示
  - 終日予定が先頭、続いて開始時刻順。前日から続く予定は「〜1:30」のように終了時刻を表示
  - 終わった予定は灰色、進行中の予定に ▶。入りきらないときは終わった予定から省き、それでも多ければ「ほか N 件」
  - 祝日は日付の横に名前を表示
- 時刻はすべて日本時間。繰り返し予定（例外日・1 回だけ時間を変えた回を含む）と終日予定（複数日も）に対応
- 右下に最終更新時刻。取得に失敗したときは「※ 取得エラー」と、表示中のデータの時刻

## しくみ

```
Google カレンダー ──(5 分ごと、非公開 iCal)──> PC: kindlecal ──(自宅 Wi‑Fi)──> Kindle のブラウザ
                                                  758×1024 白黒 PNG を作成          1 分ごとに新しい画像を確認
```

- PC は 5 分ごと（:00、:05、:10…）に iCal を読み、758×1024 の 16 階調グレースケール画像を作ります。取得に失敗したら 1 分後に再試行し、その間は前回のデータで表示します。
- Kindle のページは 1 分ごとに PC に新しい画像があるかを確認し、あれば差し替えます。予定の内容が変わったときだけ一瞬黒くして全面を書き換え、E Ink の残像を消します。
- PC と通信できない間もページはそのまま残り、つながれば自動で再開します。

## 必要なもの

- Windows 10 / 11 の PC（Kindle と同じ自宅 Wi‑Fi／LAN）
- Python 3.10 以降

  ```powershell
  winget install -e --id Python.Python.3.12
  ```

## PC のセットアップ

1. このフォルダ（`kindle-calendar`）を PC に置きます。
2. **管理者として** PowerShell を開き、このフォルダで実行します。

   ```powershell
   powershell -ExecutionPolicy Bypass -File .\install.ps1
   ```

   次のことを行い、最後に **Kindle で開くアドレス** を表示して、設定ページをブラウザで開きます。

   - `%LOCALAPPDATA%\kindle-calendar` にプログラムと Python の仮想環境を作成
   - Windows ファイアウォールで TCP 8760 番を **同じネットワーク（ローカルサブネット）からだけ** 許可
   - タスク「Kindle-Calendar」を登録して起動（あなたのアカウントで、PC の起動時から動きます。ログオンは不要です）

3. 開いた設定ページ <http://localhost:8760/setup> に、Google カレンダーの **「iCal 形式の非公開アドレス」** を貼り付けて「保存して更新」を押します。

   - PC のブラウザで Google カレンダー → 右上の歯車 →「設定」→ 左の「マイカレンダーの設定」でカレンダーを選ぶ →「カレンダーの統合」にあります
   - 複数のカレンダー（家族のカレンダーなど）は 1 行に 1 つずつ入力できます
   - 設定ページは **この PC からだけ** 開けます。Kindle や家の他の端末からは開けません

ポートを変えるときは `.\install.ps1 -Port 8080` のように指定します。ファイルを更新したときも `install.ps1` をもう一度実行してください（保存した URL はそのまま残ります）。

## Kindle の設定

1. Kindle を PC と同じ Wi‑Fi につなぎます。
2. ホーム画面のメニュー（≡）→ **体験版ウェブブラウザ** を開きます。
3. アドレス欄に、`install.ps1` や設定ページに表示されたアドレスを入力します。

   ```
   http://<PC の IP アドレス>:8760/
   ```

   （例：`http://192.168.0.10:8760/`）ブックマークしておくと次から楽です。
4. スリープ（スクリーンセーバー）を止めます。ホーム画面の検索欄に `~ds` と入力して検索します。
   - 再起動すると元に戻ります。ファームウェアによっては効かないことがあります
   - 画面を付けっぱなしにするので、USB で給電しておくのがおすすめです

PC の IP アドレスが変わると Kindle のアドレスも変わります。ルーターの設定で PC の IP を固定（DHCP 予約）しておくと安心です。

## 表示のオプション

- `http://<PC>:8760/?flash=0` … 予定が変わったときの黒い全面書き換えをしません（残像は残りやすくなります）

## ファイルの場所

| もの | 場所 |
| --- | --- |
| プログラム | `%LOCALAPPDATA%\kindle-calendar\app` |
| Python の仮想環境 | `%LOCALAPPDATA%\kindle-calendar\venv` |
| 保存した URL | `%LOCALAPPDATA%\kindle-calendar\data\config.json` |
| 最新の画像 | `%LOCALAPPDATA%\kindle-calendar\data\calendar.png` |
| ログ | `%LOCALAPPDATA%\kindle-calendar\data\kindle-calendar.log` |
| 予定データの控え（オフライン時用） | `%LOCALAPPDATA%\kindle-calendar\data\cache` |

## セキュリティ

- iCal の非公開アドレスを知っている人は誰でも予定を見られます。URL はあなたのユーザーフォルダにだけ保存し、ログや画面には一部を伏せて表示します。漏れたときは Google カレンダーの同じ画面の「リセット」で無効にできます。
- Kindle 用のページ（予定の画像）は、自宅のネットワークにつながっている端末なら誰でも開けます。ファイアウォールでは同じネットワーク以外からの接続を許可していません。
- サーバーは管理者権限なしの、あなたのアカウントで動きます。

## うまくいかないとき

- **Kindle でページが開けない**
  - PC と Kindle が同じ Wi‑Fi（同じルーター）か確認してください。ゲスト用 Wi‑Fi は端末同士の通信が禁止されていることがあります
  - PC で <http://localhost:8760/setup> が開けるか確認してください。開けないときはログを見てください
  - PC がスリープしていると表示は更新されません。電源オプションでスリープしない設定にしてください
- **「※ 取得エラー」と出る** … 設定ページの「状態」に理由が出ます。URL を貼り直すか、PC のインターネット接続を確認してください
- **予定の変更がすぐ反映されない** … Google 側の iCal の更新が遅れることがあります（数分〜数時間）
- **インストールしたのにサーバーが動かない（タスクの結果が `0x80070002`）** … `install.ps1` は Windows の「ターミナル（管理者）」から実行してください。Microsoft Store 版アプリの中のターミナルから実行すると、`%LOCALAPPDATA%` への書き込みがそのアプリ専用の場所に振り替えられ、タスクがプログラムを見つけられません
- **「Port 8760 is already used by another program」と出る** … 別のソフトが同じポートを使っています。`.\install.ps1 -Port 8770` のように別のポートを指定してください

## ダッシュボード（/dash）

`http://<PC の IP>:8760/dash` は、Kindle の体験版ブラウザ向けの卓上ダッシュボードです。大きな時計と日付（祝日）、今日と明日の予定、Kindle の電池残量（下の「Kindle リモート」を入れている場合）を表示し、下のボタンからカレンダー（`/`）などのページを開けます。

- 時刻はこの PC の時計で描きます（Kindle 本体の時計は使いません）。表示は 1 分ごとに黒くならずに差し替わり、予定が変わったときだけ黒く点滅して全面を書き換えます。
- 画像は Paperwhite 1 のブラウザの表示領域（758×897）に合わせてあります。
- ボタンは `kindlecal/dashboard.py` の `TILES` に足せます。
- 下のボタンは「本棚」（下の本棚の本を 5 冊ずつ、表紙・書名・著者つきで並べ、大きな「次へ／前へ」でめくる。本を押すと Kindle のリーダーで開く）、「カレンダー」、「Kindle」（純正のホーム画面）。
- 下の「Kindle リモート」を入れている場合、Kindle の**ホームボタンを押すとダッシュボードが開きます**。Kindle の設定などを使うときは、ダッシュボードの「Kindle」で純正のホーム画面を開きます。そこから設定などへ進んだ後にホームボタンを押すと、ダッシュボードに戻ります（何もしなければ 10 分で戻ります）。PC と 90 秒以上つながっていないときは、ホームボタンは本来のホーム画面のままです。止めるときは Kindle の `/var/local/kremote/config` に `KR_HOME_DASH=0` を足します。

## PC に頼らないダッシュボード（Kindle 単体・脱獄した Kindle のみ）

下の「Kindle リモート」を入れると、ダッシュボードは **Kindle だけで動きます**（PC の電源が切れていても表示と更新が続きます）。

- ページは Kindle の中のファイル（`/mnt/us/kdash/index.html`）で、Kindle のブラウザが `file://` で開きます。時計・日付・祝日・今日の予定（時間軸）・今月のカレンダー（「カレンダー」ボタン）・電池残量を、ページ内の JavaScript が描きます。
- **今日の予定は時間軸**で出ます：今の 1 時間前から 12 時間ぶん。左に時刻とその時間の天気（晴・曇・雨・雪・雷・霧の 1 文字、気温、降水確率 30% 以上のとき「雨 60%」）、右に予定の箱（重なる予定は横に並びます。終わった予定は灰色、進行中は太枠）、今の時刻に横線。終日の予定は上の 1 行です（明日の予定は出しません）。
- **天気**は Open-Meteo（登録もキーも不要）から、エージェントが 30 分ごとに `weather.json` に取ります。場所は Kindle の `/var/local/kremote/config` の `KR_WEATHER=緯度,経度`（書かなければ東京）、`KR_WEATHER=0` で天気なし。この古い Kindle は相手の証明書を確かめられないので、http で取ります（送るのは緯度・経度だけ）。
- 予定は、Kindle のエージェントが 5 分ごとに Google カレンダーの iCal を **直接** 取りに行きます（`curl`、TLS の検証あり）。繰り返し予定（毎日・毎週・毎月・毎年、回数・終了日・除外日・1 回だけの変更）、終日・複数日の予定に対応しています。日本以外のタイムゾーンの予定は、そのゾーンの標準時で換算します（サマータイムは見ません）。
- iCal の非公開アドレスは、Kindle の `/var/local/kremote/ical_urls`（1 行に 1 つ。USB からは見えない場所）に置きます。USB で入れるときは `kremote/ical_urls` に書いておくと、`;log runme` のときに移して元のファイルを消します。
- 時計は Kindle 本体の時計（UTC）に 9 時間を足して表示します。登録できない Kindle は時刻を自動で合わせなくなるので、1 日 1 回、HTTP の応答の日時と 30 秒以上ずれていたら合わせます。
- 祝日は `kdash/holidays.js`（2026〜2040 年）です。
- ホームボタンでこのページに戻ります。
- **「本棚」ボタン**：この Kindle に入っている本（PC から同期した本と、USB で入れた本）を、最近読んだ順に 5 冊ずつ、表紙・書名・著者・読んだ割合つきで並べます。「次へ／前へ」でめくり、本を押すと Kindle のリーダーで開きます。一覧は Kindle 自身の蔵書データベース（`/var/local/cc.db`）から作るので、PC は要りません（表紙の小さな画像だけは、PC が動いているときに同期で受け取ったものを使います）。
- **「設定」ボタン**：Kindle の設定画面（Wi-Fi など）を直接開きます。設定からホームボタンを押すと、ダッシュボードに戻ります。
- **Kindle 純正のホーム画面は、普段は出ません。** 純正ホームのプログラムは消していません。出ないようにしているのは次の 3 つです。
  - **電源を入れた直後の最初の画面**：Kindle は起動の最後に「既定のアプリ」を 1 つ開きます。それを決めているのはアプリ登録表（`/var/local/appreg.db`、SQLite）の 1 行（`associations` の `application | none | true`）で、純正ではホームです。この行をブラウザに付け替え、ブラウザの開始ページ（`defaultContext`）をダッシュボードにします。起動ロゴのあと数秒の白い画面をはさんでダッシュボードが出て、純正ホームは読み込まれもしません。
    - 起動直後は Kindle が忙しく、アプリは制限時間（何も決めていないと 10 秒）内に立ち上がらないと「アプリケーションエラー」の窓つきで止められます。そこでブラウザにも純正ホーム並みの制限時間（30／40／30 秒）を登録します。それでも止められたときは、エージェントが窓を閉じてダッシュボードを開き直します。
    - **安全装置**：`/etc/upstart/kdash-guard.conf`（足すだけで、純正のファイルは変えません）が、フレームワークの起動のたびに `/var/local/kremote/guard.sh` を動かします。ダッシュボードのページが動いたことをエージェントが確かめられない起動が 3 回続いたとき、`kdash/STOP` があるとき、ダッシュボードが入っていないときは、登録表を自分で純正に戻します（3 回続いた場合は理由を `/var/local/kremote/boot_dash.off` に残し、このファイルを消すまで付け替えません）。動いた記録は `guard.last` と `guard.log` です。
    - 元の登録表は Kindle の `/var/local/kremote/backup/appreg.db.orig` に残します。やめるときは `/var/local/kremote/config` に `KR_BOOT_DASH=0` を足して再起動します（登録表が元に戻り、見張りのジョブも消えます）。手で戻すなら `sh /var/local/kremote/guard.sh stock` です。
  - **上のバーのホームボタン**：システムの `search_bar.js`（上のバーのスクリプト）の中で、ホームボタンが純正ホームを開く 1 か所だけを、ダッシュボードを直接開くように書き換えます。純正ホームを経由しないので、一瞬見えることもありません。書き換えるのはファームウェア 5.6.1.1 のそのファイル（チェックサムが一致するとき）だけで、書き換え後もチェックサムを確かめてから入れ、元のファイルは Kindle の `/var/local/kremote/backup/` に残します。
  - **それ以外で純正ホームが出るとき**（本を読み終えたときなど）：前に出ようとした瞬間（アプリ管理の `appActivating` イベント）にエージェントがダッシュボードへ切り替えます。こちらは 1 秒ほど純正ホームが見えます。
  - ダッシュボードが前に出ているときにホームボタンを押すと、エージェントがもう 1 本のパイプ `/tmp/kdash/notify`（ページが読みっぱなしにしている）に書き込み、ページは本棚などを閉じて時計の画面に戻ります。
  - **純正ホームに戻したいとき**：Kindle を USB でつなぎ、`kdash` フォルダに `STOP` という名前の空のファイルを置きます（置いている間は、ホームボタンも元どおり純正ホームを開き、次の起動からは最初の画面も純正ホームです。`STOP` を消したあとは、1 回目の起動だけ純正ホームが先に出ます）。`kdash` フォルダごと消しても同じです。書き換えそのものを元に戻すには、Kindle の `/var/local/kremote/config` に `KR_HOME_ICON=0` を足して再起動します。
- ボタンのしくみ：Web ページは Kindle の中のプログラムを直接動かせません。そこで、ページは「読むだけ」で合図を送ります。ページが `/tmp/kdash/arg/<命令>` というファイルを読むと、そのファイルの「最後に読まれた時刻」が変わります。続けて名前付きパイプ `/tmp/kdash/run` を読むと、待っていたエージェントがその瞬間に起きて、読まれた印の付いた命令（`settings`、`open-<本の ID>`）を実行します。PC もネットワークも通りません。
- E Ink の残像を消すため、予定が変わったときと毎時 0 分に一瞬黒くして描き直します。

## 本棚（PC の本を Kindle のライブラリへ）

Amazon のサポートが終わった Kindle（2012 年以前の機種）でも、自分の本を読めるようにする仕組みです。

- PC の本棚フォルダ `Documents\Kindle本棚` にある PDF・AZW3・MOBI・TXT を、下の「Kindle リモート」が 10 分ごとに Kindle の `documents/pc-books` へコピーし、ライブラリに出します（PC から消した本は Kindle からも消えます）。
- [kindle-ai-export](https://github.com/transitive-bullshit/kindle-ai-export) で取り込んだ本（`Documents\kindle-ai-export\out\<ASIN>`）は、サーバーが自動で Paperwhite 1 の画面（758×1024、16 階調）に合わせた PDF にして、本棚に `<ASIN>.pdf` として置きます。見開きの画像は 1 ページずつに分け（右開きの本は右から）、余白を詰めます。
- 本棚や取り込み先の場所は、`config.json` の `books_shelf`・`books_source` で変えられます。
- 本は自分で買ったものを、自分の端末で読むためだけに使ってください。

## Kindle リモート（任意・脱獄した Kindle のみ）

Kindle の画面を PC から見て、クリックでタップできます。Kindle Paperwhite 1（FW 5.6.1.1、NiLuJe の K5 JailBreak + Hotfix）で確かめています。脱獄の手順はこのリポジトリでは扱いません（[KindleModding](https://kindlemodding.org/) を参照）。

しくみ：Kindle で動く小さなシェルスクリプト（`kindlecal/kindle/agent.sh`）が、この PC のサーバーに数十秒ごとに「やること」を聞きに来ます。画面はフレームバッファ（`/dev/fb0`）をそのまま送り、タップは PC が作った入力イベントを `/dev/input/event0` に書き込みます。Kindle 側に追加のソフトは要りません（curl・nc・gzip など標準の道具だけを使います）。

1. Kindle を USB でつなぎ（例：`F:`）、この PC の Python で次を実行します。

   ```powershell
   cd kindle-calendar
   python -m kindlecal.remote --deploy F:\ --url http://<PC の IP>:8760
   ```

2. Kindle を取り出し、ホームの検索欄に `;log runme` と入力して検索します（脱獄の dispatch 機能）。画面の左上に `kremote: OK (running)` と出れば完了で、次回からは起動時に自動で動きます。
3. PC のブラウザで <http://localhost:8760/kr> を開きます。Kindle の画面をクリックすると、その位置をタップします。

プログラムから使うとき（この PC からだけ）：

| 操作 | リクエスト |
| --- | --- |
| 画面を取得 | `POST /kr/do` `action=shot` → `GET /kr/screen.png` |
| タップ | `POST /kr/do` `action=tap&x=..&y=..&shot=1`（座標は 758×1024 の画面ピクセル） |
| スワイプ | `POST /kr/do` `action=swipe&x=..&y=..&x2=..&y2=..` |
| シェル | `POST /kr/do` `action=sh&script=...` → `GET /kr/result?id=..&wait=20` |
| エージェント更新 | `POST /kr/do` `action=update` |
| 状態 | `GET /kr/status` |

注意：

- この PC からは Kindle で root 権限のコマンドを実行できます。操作の受け付け（`/kr/do` など）はこの PC からだけで、Kindle が使う受け口（`/kr/poll` など）は同じネットワークから届きます。
- エージェントは Kindle がスリープしないようにします（`~ds` と同じ）。USB で給電しておいてください。
- ライト：この機種は明るさを一番下（0）にしても、LED がごく弱く光ったままです（ドライバーの値が 1）。明るさが 0 の間は、エージェントがドライバー（`/sys/devices/system/fl_tps6116x/fl_tps6116x0/fl_intensity`）にも 0 を書いて完全に消します（15 秒ごとに確認）。上のバーの電球で明るさを上げれば普通に点きます。止めるときは config に `KR_LIGHT_OFF=0`。
- 上のバーの時計が 9 時間遅れる（UTC のまま）とき：Amazon に登録していない Kindle は、タイムゾーンのファイル `/var/local/system/tz`（`/etc/localtime` の行き先）がありません。Kindle の `zic` で日本時間のファイルを作って置きます：`echo "Zone Asia/Tokyo 9:00 - JST" > /tmp/src; zic -d /tmp/zi /tmp/src; cp /tmp/zi/Asia/Tokyo /var/local/system/tz` のあと再起動。時計そのもの（UTC）は変えないので、設定画面で時刻を合わせ直す必要はありません。元に戻すときはこのファイルを消すだけです。
- 起動のあと、ダッシュボードが前に出ていなければ 1 回開きます。止めるときは Kindle の `/var/local/kremote/config` に `KR_OPEN_DASH=0` を足します。
- やめるとき：まず `/var/local/kremote/config` に `KR_HOME_DASH=0` を足して Kindle を再起動します（ホームボタン・最初の画面・見張りのジョブが純正に戻ります）。そのあと `action=sh` で `mntroot rw; rm -f /etc/upstart/kremote.conf /etc/upstart/kdash-guard.conf; mntroot ro; rm -rf /var/local/kremote` を実行し、もう一度再起動します。

## 手動で動かす（インストーラーを使わない場合）

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
.\.venv\Scripts\python -m kindlecal            # Ctrl+C で終了
```

Windows 以外（Linux / macOS / Raspberry Pi など）でも同じ手順で動きます（日本語フォントが必要です。`--font-bold`／`--font-regular` でフォントファイルを指定できます）。

## アンインストール

管理者の PowerShell で実行します。タスク、ファイアウォールの設定、`%LOCALAPPDATA%\kindle-calendar`（保存した URL を含む）を削除します。

```powershell
powershell -ExecutionPolicy Bypass -File .\uninstall.ps1
```
