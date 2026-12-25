# 世界ニュース Discord ボット

中国・ロシア・北朝鮮・アメリカの公開ニュースフィードを確認し、国別Discordチャンネルへ新着の原文見出しとリンクを投稿するボットです。日本語要約・翻訳、有料ニュースAPI、有料ホスティングは使いません。公開リポジトリ上のGitHub Actions標準ランナーで動作します。

## 投稿仕様

- 5分ごとにRSS/Atomまたは公開記事一覧を確認します。
- 対象は登録した配信元から取得できた記事です。各国チャンネルへの振り分け、配信元名・区分の表示、URLベースの重複排除を行います。
- 2回目以降は新着を投稿し、アプリ側で投稿件数を制限しません。Discord側のAPIレート制限やActions実行時間、元サイトが公開する件数・更新状況は別の制約です。
- 各配信元は並行して取得します。あるサイトが停止・拒否しても、ほかのサイトと国の取得・投稿は続けます。
- **初回の実行では、その時点で各配信元が返す記事を既読登録し、投稿しません。** 既存記事の一斉投稿を避け、次回以降に現れた記事から配信します。新しい配信元を追加した場合も、その配信元の最初の成功時に同じ動作をします。
- 記事見出しは配信元の言語のままです。要約・翻訳・記事本文の再配信はしません。

## 初期登録した配信元

| 国 | 配信元 | 区分 | 取得元 |
|---|---|---|---|
| 中国 | Xinhua China / Business | 中国国営通信社 | [RSS一覧](http://www.xinhuanet.com/english/rss/index.htm) |
| 中国 | South China Morning Post | 香港拠点の英字メディア | [China RSS](https://www.scmp.com/rss/4/feed) |
| ロシア | Government of Russia | ロシア政府公式 | [公式RSS購読案内](http://services.government.ru/en/subscribe/) |
| ロシア | President of Russia / Kremlin | ロシア大統領府公式 | [公式RSS購読案内](http://en.kremlin.ru/subscribe) |
| ロシア | TASS | ロシア国営通信社 | [RSS](https://tass.com/rss/v2.xml) |
| ロシア | The Moscow Times / Business | 独立系ロシア報道 | [RSS一覧](https://www.themoscowtimes.com/page/rss) |
| 北朝鮮 | KCNA Watch | 北朝鮮公式メディアのミラー／集約サイト | [最新記事](https://kcnawatch.org/) |
| 北朝鮮 | NK News | 北朝鮮専門の独立系報道 | [RSS](https://www.nknews.org/feed/) |
| アメリカ | U.S. Department of State | 米国政府・国務省公式 | [公式RSS一覧](https://www.state.gov/rss-feeds) |
| アメリカ | Federal Reserve | 米国中央銀行公式 | [公式RSS一覧](https://www.federalreserve.gov/feeds/feeds.htm) |
| アメリカ | NPR National / Business | 米国公共メディア | [National RSS](https://feeds.npr.org/1003/rss.xml) / [Business RSS](https://feeds.npr.org/1006/rss.xml) |

配信元は `config/sources.json` で管理します。停止したフィードは `"enabled": false` にできます。中国語・ロシア語・朝鮮語の現地語フィードは初期構成に含めず、確認できた英語フィードから開始します。必要な配信元は後から追加できます。情報源は編集方針や信頼性が同じではないため、投稿時に区分を付けています。公式発表と報道記事を区別して参照してください。

## Discord 側の設定

1. Discord Developer PortalでApplicationを作り、Botを追加してBot Tokenを発行します。トークンはチャットへ貼らず、後述のGitHub Secretに直接登録してください。
2. BotをDiscordサーバーへ招待します。OAuth2の`bot`スコープを選び、最低限 `View Channels` と `Send Messages` を許可してください。Botに管理者権限は不要です。
3. 投稿用のチャンネルを4つ作成し、Botが各チャンネルを閲覧・投稿できるようにします。
4. チャンネルIDを取得します。Discordのユーザー設定でDeveloper Modeを有効にし、各チャンネルを長押し／右クリックして「チャンネルIDをコピー」します。Bot TokenとチャンネルIDは公開リポジトリへ書き込まず、GitHub Secretsに設定します。

## GitHub Secrets とActions

リポジトリの **Settings → Secrets and variables → Actions → New repository secret** で、次の5件を登録します。

| Secret名 | 値 |
|---|---|
| `DISCORD_BOT_TOKEN` | Discord Developer Portalで発行したBot Token |
| `DISCORD_CHANNEL_CHINA` | 中国ニュース投稿先チャンネルID |
| `DISCORD_CHANNEL_RUSSIA` | ロシアニュース投稿先チャンネルID |
| `DISCORD_CHANNEL_NORTH_KOREA` | 北朝鮮ニュース投稿先チャンネルID |
| `DISCORD_CHANNEL_USA` | アメリカニュース投稿先チャンネルID |

Actionsが既読状態を書き戻せるように、**Settings → Actions → General → Workflow permissions** で `Read and write permissions` を有効にします。Actionsタブでワークフローが有効であることを確認し、最初は **Run workflow** で手動実行できます。最初の正常実行は既読登録だけを行い、次のポーリングから新着投稿を始めます。

## 無料運用と制約

この構成は公開リポジトリのGitHub Actions標準ランナーを使うため、ボット用の常時稼働PC・サーバー、LLM、要約API、ニュースAPIは不要です。公開リポジトリの標準ランナー利用はGitHubの公開リポジトリ向け無料枠の対象です。外部サービス側の仕様・利用条件が変わる可能性はあります。

GitHubの`schedule`は最短5分間隔ですが、混雑時に遅延したり、実行が抜けたりすることがあります。厳密なリアルタイム配信ではなくベストエフォートです。公開リポジトリでは長期間更新がないとscheduleが自動停止される場合があるため、Actionsタブで状態を確認してください。

KCNA WatchはKCNA等の公式メディアを集約・ミラーする第三者サイトで、KCNAそのものではありません。現時点では同サイトの公開トップページから記事見出しを取得します。トップページに表示される件数やサイト停止の影響を受けるため、RSSフィードと同じ完全性は保証できません。

既読状態は `state/seen.json` に保存されます。公開されるのは記事URLのハッシュ等で、Discord TokenやチャンネルIDは含めません。もしSecretを誤ってソースに登録・公開した場合は、直ちにDiscord側でTokenを再発行してください。

## ローカル確認

```bash
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
```

GitHub Actionsは `workflow_dispatch` による手動実行と5分ごとの定期実行を行います。
