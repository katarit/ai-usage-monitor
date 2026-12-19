# AI Usage Monitor

Local terminal monitor for Claude Code quota, shared ChatGPT/Codex allowance, local token activity, reset times, burn rate, and data freshness.

Designed for local use. `run.cmd` (Windows) and `run.command` (macOS) enable Claude online quota and shared ChatGPT/Codex quota by default. Token activity remains local Claude Code/Codex data. Shared quota requires an installed Codex CLI signed in with ChatGPT; the CLI manages its credentials, and the monitor does not put OAuth tokens in its quota cache.

## English

### Version

Current version: `1.2.0`

`1.2.0` adds online reads of the shared ChatGPT/Codex allowance, so quota can update while local Codex conversations are idle. It uses the installed Codex CLI's documented `account/rateLimits/read` method with a 60-second cache, CLI-managed authentication refresh, and retry backoff. Local token metrics and reported credit balances remain separate from quota percentages.

`1.1.4` fixes the Claude quota-end prediction and the `quota changed` age. The Claude online usage endpoint returns `resets_at` with sub-second jitter on every fetch, and the monitor compared reset times exactly, so earlier snapshots never matched the current window: the predicted end was never shown and `quota changed` reported the latest fetch instead of when the percentage actually moved. Reset times are now compared to the minute.

`1.1.4` also stops the Claude quota from freezing for minutes at a time. In our measurements the usage endpoint sustained roughly 28 requests per hour per OAuth token; the limit is not documented and may change. The 60-second cache TTL used since `1.1.1` used up that allowance in about 30 minutes, after which HTTP 429 backoffs left the percentages several minutes old over and over, even with a single machine. The default TTL is now 150 seconds, a 429 waits for the `Retry-After` the server sends, and each 429 is recorded in `claude-online-errors.jsonl`. When the Claude Code login token has expired, the monitor now skips the request and shows that it is waiting for Claude Code to refresh the token, and it fetches immediately once the token is refreshed. In our observation an expired token received HTTP 429 rather than 401, so retrying only kept the display stale; the token was refreshed when Claude Code was used and lasted about 8 hours. The usage history is now kept for 30 days and read from the end of the file, instead of growing without limit and being read in full on every refresh.

`1.1.3` makes the Claude online quota usable on macOS and finishes the `1.1.1` freshness fix. `run.cmd` still passed `--claude-online-ttl 300`, so the `5 hours`/`1 week` percentages could lag up to 5 minutes; the launcher now leaves the 60-second default in place. On macOS, where Claude Code stores its login in the Keychain instead of a credentials file, the monitor now reads the token from the Keychain. A `run.command` launcher is added for macOS.

`1.1.2` fixed a Codex rate-limit window misclassification. Codex's `primary`/`secondary` rate-limit keys do not reliably identify the 5-hour and weekly windows, but the monitor assumed `primary` always meant the 5-hour window and `secondary` always meant the weekly window. When an account currently reports only one window (for example, no active 5-hour window), the monitor now classifies each window by its actual length (`window_minutes`) instead of trusting the key it arrived under, so `5 hours` and `1 week` are labeled correctly no matter which slot the data arrives in.

`1.1.1` fixed two freshness regressions: the Claude online quota cache TTL is restored to 60 seconds (it had drifted to 300 seconds in `1.1.0`, delaying the `5 hours`/`1 week` percentages), and `run.cmd` no longer lets its default flags silently override a user-supplied `--claude-online-ttl` or `--codex-reset-credits-ttl`.

`1.1.0` improved freshness labeling and added Codex reset credit display. Claude token freshness and quota freshness are separated more clearly, and available Codex reset credits are shown as a supplemental line.

### Policy

This monitor prioritizes accurate remaining quota over guessed token limits.

| Policy | Reason |
| --- | --- |
| Show remaining percentage first | The main question during work is how much usable quota is left. |
| Use provider-reported quota data when available | Subscription limits are not reliably inferable from local token counts. |
| Keep token details local | Tokens, breakdown, burn rate, and activity can be read from local session/transcript files without calling model APIs. |
| Cache online quota briefly | Quota reads are not model calls; polling on every redraw is unnecessary. |
| Label stale data clearly | Old quota snapshots are useful only when the UI makes their age visible. |

### What It Shows

| Item | Meaning |
| --- | --- |
| `Status` | Quota risk, `STALE SNAPSHOT` for old data, or `UPDATE FAILED` when shared quota is displayed after a failed online read. It does not include `Projected`. |
| `5 hours` | Remaining and used percentage for the short usage window, plus reset time. |
| `1 week` | Remaining and used percentage for the weekly usage window, plus reset time. |
| `Projected` | Local Codex quota fallback only. It mirrors `5 hours` or adds a bounded token-based estimate; it is not applied to online shared quota. |
| `Predicted End` | Estimated time to reach 100% at the current rate, when enough history exists. |
| `Burn Rate` | Observed tokens per minute. |
| `Breakdown` | Input, output, cache creation, and cache read tokens. |
| `Tokens` | Observed local Claude Code/Codex tokens for the active source. This is not total ChatGPT activity or a billing total. |
| `Activity` | Last token activity time and number of parsed events. |
| `Quota Read` | Age of the quota snapshot read by the monitor. This can be fresh even when the value itself has not changed. |
| `Source` | Freshness of quota and token sources, including `quota changed`, `token_count`, `transcript`, and `file updated`. |
| `Credits` | Service-reported credit balance when supplied. Separate from quota percentages and earned reset credits. |
| `Reset Credits` | Codex supplemental lines shown only when available reset credits are found, with each credit's granted and expiration times. |

### Example Output

The following example uses dummy data only, including reset-credit counts and timestamps.

```text
AI LIMIT MONITOR
============================================================================
mode: WATCH    updated: 2031-01-10T12:30:00+09:00    refresh: 15s normal
rate limit percentages use the freshest provider quota snapshot available

CLAUDE CODE    plan: pro
----------------------------------------------------------------------------
Status      WATCH
5 hours     [##########------------------------]  30% left   70% used   reset 13:40
1 week      [####################--------------]  60% left   40% used   reset Jan 11
Predicted End 5 hours: after reset
Burn Rate   12,480 tokens/min
Breakdown   in 120,000 | out 18,400 | cache new 32,000 | cache read 410,000
Tokens      580,400 observed
Activity    last 12:29 | events 42
Quota Read  15s ago
Source      rate_limits online | quota changed 1m ago | context local transcript | transcript 20s ago

CHATGPT / CODEX    plan: plus
----------------------------------------------------------------------------
Status      OK
5 hours     [#############---------------------]  38% left   62% used   reset 16:58
1 week      [##########################--------]  75% left   25% used   reset Jan 17
Predicted End 5 hours: 15:25
Burn Rate   24,900 tokens/min
Breakdown   in 850,000 | out 26,000 | cache new 0 | cache read 1,200,000
Tokens      2,076,000 observed
Activity    last 12:29 | events 128
Quota Read  12s ago
Source      ChatGPT + Codex shared quota online | quota changed 1m ago | token_count 12s ago | file updated 3s ago
Credits     25.0 balance
Reset Credits 2 available
  #1  granted 2031-01-01 09:00:00 +0900 | expires 2031-02-01 09:00:00 +0900
  #2  granted 2031-01-05 18:30:00 +0900 | expires 2031-02-05 18:30:00 +0900
```

### Data Sources

| Feature | Claude Code source | ChatGPT/Codex source | Why this source |
| --- | --- | --- | --- |
| 5-hour quota percentage | `https://api.anthropic.com/api/oauth/usage` using the local Claude Code OAuth session | Online `account/rateLimits/read`, 300-minute window; local session fallback | Quota percentages must come from provider-reported account/session data. Local token totals alone cannot reproduce subscription limits. |
| Weekly quota percentage | Same Claude usage endpoint, `seven_day` | Online `account/rateLimits/read`, 10080-minute window; local session fallback | Weekly limits are account-window limits, not raw transcript totals. The monitor identifies windows by duration; `primary`/`secondary` slot names alone do not identify the period. |
| Reset time | Claude usage endpoint `resets_at` | Online `resetsAt`; local snapshot fallback | Reset timestamps are emitted with provider quota snapshots. |
| Token breakdown | Claude Code transcript files, plus statusLine context when present | Codex `token_count.info.total_token_usage` and usage records | These local files are the most direct low-cost source for active token activity. |
| Burn rate | Local timestamped Claude transcript/statusLine history | Local timestamped Codex session events | Burn rate needs multiple local observations; it does not require an online quota call. |
| Plan label | Claude Code credentials metadata when available | Online plan; local snapshot fallback | Plan labels are informational only and should not be guessed. |
| Projected quota | Not used | Local quota fallback only: Codex cumulative `token_count` delta, gated by staleness and token movement | Supplemental local estimate, never a replacement for online shared quota. Weekly quota is not projected. |
| Credit balance | Not used | `account/rateLimits/read` credit balance, when returned | Keep reported balances separate from allowance percentages and reset credits. |
| Reset credits | Not used | Optional ChatGPT account reset-credit endpoint, sanitized and cached | Reset credits are not quota windows. They are displayed separately and are never used to alter remaining percentage. |
| Freshness | Online cache age, statusLine capture age, transcript age | Successful online-read time; local token event age and session file mtime | Freshness explains whether the displayed data is live, cached, or stale. |

### Extraction Logic

- The monitor scans JSON/JSONL files only. Unknown or malformed records are skipped.
- In normal mode it reads the freshest session candidates instead of all historical files. `--full-scan` is available for diagnostics.
- Duplicate usage records are removed by message/request identity when available, otherwise by timestamp/model/token tuple.
- Claude token totals are taken from the latest active transcript source after local transcript parsing.
- Codex token totals prefer the latest cumulative `token_count.info.total_token_usage` from the active session file. This avoids summing old sessions into the current display.
- Claude quota snapshots prefer the online usage endpoint. Local statusLine `rate_limits` are fallback data when online quota is unavailable.
- Shared ChatGPT/Codex quota prefers online snapshots, then the last successful online cache, then local Codex snapshots if no online snapshot is available.
- Subscription quota percentages use provider-reported windows, not manual token limits.

### Claude Online Usage

`run.cmd` (and `run.command` on macOS) enables Claude online quota by default:

```cmd
run.cmd
```

It reads the access token from this priority order:

1. `CLAUDE_CODE_OAUTH_TOKEN`
2. macOS only: the Claude Code Keychain item (`Claude Code-credentials`), read with the `security` command. macOS may ask once to allow access. It is read before the credentials file because a file left on disk can hold an expired token.
3. Claude Code credentials file

The monitor calls the Claude usage endpoint with the existing Claude Code OAuth session. This is a usage/quota request, not a model inference request, so it should not consume conversation tokens. The response is cached here for 150 seconds by default (`--claude-online-ttl`). In our measurements the endpoint sustained about 28 requests per hour per token, so values below about 130 seconds are likely to hit HTTP 429:

```text
AI usage monitor cache directory / claude-online-usage-cache.json
```

The cache stores only sanitized quota fields and timestamps. It does not store the OAuth token. If the online request fails, the monitor falls back to the last cache or local statusLine snapshot and marks the source as stale. When online quota is available, it takes priority over local statusLine `rate_limits`.

The Claude online usage endpoint is an undocumented helper used for this local monitor. To avoid treating it like a high-frequency official API, HTTP 429 responses trigger a backoff that follows `Retry-After` when the server sends it (5 minutes otherwise), and each 429 is appended to `claude-online-errors.jsonl` in the same directory. If the Claude Code token has expired, no request is sent until Claude Code refreshes it.

### Claude Local Token Flow

Claude token details come from local transcript files:

```text
Claude Code transcript directory
```

The optional statusLine capture still helps when Claude Code provides context-window or rate-limit data locally:

```text
AI usage monitor cache directory / claude-statusline.json
AI usage monitor cache directory / claude-statusline-history.jsonl
AI usage monitor cache directory / claude-statusline-heartbeat.json
```

Diagnostic command:

```cmd
scripts\diagnose_claude_statusline.cmd
```

The statusLine capture and diagnostic scripts are Windows-only (`.cmd`). On macOS, Claude quota comes from the online usage endpoint only.

### ChatGPT / Codex Data Flow

For accounts with a [shared ChatGPT/Codex allowance](https://help.openai.com/en/articles/20001625-understanding-chatgpt-and-codex-shared-usage-limits), online reads include consumption from both products. The monitor queries the installed Codex CLI through the documented [app-server account interface](https://learn.chatgpt.com/docs/app-server), without starting a conversation or model turn.

The Codex CLI must be available as `codex` on `PATH` and signed in with the ChatGPT account whose quota you want to monitor. API-key-only authentication is not supported by this integration. The launchers enable online reads by default; direct module invocation requires `--codex-online-usage`.

| Option | Behavior |
| --- | --- |
| `--codex-online-usage` | Enable shared account quota reads. |
| `--no-codex-online-usage` | Use local Codex quota snapshots only; separate reset-credit lookup is unaffected. |
| `--codex-online-ttl N` | Cache successful reads for N seconds; default 60. |

On a cache miss, a short-lived stdio app-server reads account quota. The monitor requests CLI-managed authentication refresh on first use and after six hours while running, and retries once after an authentication error. The Codex CLI may update its own stored credentials; the monitor does not implement OAuth token refresh or put tokens in its quota cache.

A failed read keeps the last successful value and timestamp, or falls back to local quota when no successful online snapshot exists. Failures appear in `Notes`; if quota is displayed, `Status` becomes `UPDATE FAILED`. Retry backoff persists across restarts: initially 300 seconds for rate limiting or 60 seconds for other failures, increasing up to one hour. Successful quota history is limited to 240 reads.

Online quota does not add local token-based estimates or assume a refill just because a cached reset time has passed. Window availability depends on the account. `Credits` is the service-reported balance; `Reset Credits` are fetched separately and never change quota percentages.

Live account reads and forced authentication refresh were validated, including reads after refresh. The refresh-interval path was exercised with an aged isolated cache. Launcher syntax was checked. Live validation does not cover every supported platform; a wall-clock six-hour refresh interval and recovery across natural credential expiry remain unverified.

Token activity, breakdown, burn rate, and activity time still come from local Codex session JSONL files. They do not measure ChatGPT token activity or attribute shared allowance consumption to individual products:

```text
Codex session directory
```

The monitor reads several fresh session candidates on every refresh, then prefers the active source's latest cumulative `token_count`. This avoids summing old sessions while increasing the chance of catching the active session. Codex account UI can still be ahead of local JSONL writes; `Source` shows `quota changed`, `token_count` age, and file update age so this lag is visible.

`Projected` is a local-only fallback for the Codex 5-hour window. It is not applied to online shared quota:

- `from quota`: the projected line mirrors the provider 5-hour quota because the provider value is fresh enough or local token movement is too small to justify compensation.
- `from token_count`: the monitor adds a bounded local estimate when the 5-hour quota percentage has been unchanged for at least 3 minutes and cumulative `token_count` moved by at least 0.5 projected percentage points.

The token-to-percent conversion uses the median of previous quota-increase intervals in the same reset window, with broad outlier filtering. A single refresh can add at most 15 percentage points to the provider value. This keeps short bursts from dominating the estimate while still making likely quota lag visible during active development.

Codex reset credits are read separately when enabled by the launcher. The monitor stores only sanitized credit fields such as status, granted time, and expiration time in its local cache. Access tokens and account IDs are not printed or cached. If the reset-credit request fails, quota and token display continue normally.

### Refresh

`run.cmd` starts watch mode:

```cmd
run.cmd
```

On macOS, double-click `run.command` in Finder (or run `./run.command` with the same arguments).

One-shot:

```cmd
run.cmd --once
```

Profiles:

| Profile | Redraw interval |
| --- | --- |
| `fast` | 10 seconds |
| `normal` | 15 seconds |
| `slow` | 30 seconds |
| `--refresh N` | Custom seconds |

Claude online quota is cached for 150 seconds, shared ChatGPT/Codex quota for 60 seconds, and Codex reset credits for 300 seconds by default, even though the terminal redraws every 15 seconds. Local Claude/Codex files are reread every redraw.

### Commands

Run with real local data:

```cmd
run.cmd --once
```

Show source paths:

```cmd
run.cmd --once --details
```

Scan all historical files for diagnostics:

```cmd
run.cmd --once --full-scan
```

Use fixture data:

```cmd
run.cmd --once --no-claude-online-usage --no-codex-online-usage --no-codex-reset-credits --claude-path tests\fixtures\claude-statusline.json --codex-path tests\fixtures\codex
```

JSON output:

```cmd
run.cmd --once --json
```

Disable ANSI colors:

```cmd
run.cmd --once --no-color
```

Color rules are intentionally narrow:

- `quota changed ...` is highlighted as the key freshness point for the remaining percentage.
- `Projected` label always uses the token-source color. Projected values and `from token_count` use the token-source color only when token-count compensation is active; `from quota` values stay plain.
- Token numbers in `Burn Rate`, `Breakdown`, and `Tokens` use the token-source color. Labels stay plain.
- `token_count` and `transcript` use the same token-source color because they are the source for token data.
- The token-source color is blue/cyan so it does not collide with green status values such as `OK`.
- `Quota Read` and `file updated` stay plain because they are supporting timestamps, not proof that quota changed.

Run tests:

```cmd
cmd.exe /c "set PYTHONPATH=src&& python tests/test_parser.py"
cmd.exe /c "set PYTHONPATH=src&& python -m unittest discover -s tests -p test_codex_online.py -v"
```

### Privacy And Limits

- The monitor does not read browser cookies.
- The Claude OAuth token is read only to call the usage endpoint and is not saved, printed, or cached.
- The Claude online quota call is not a model inference call.
- The Codex reset-credit lookup uses the existing local Codex OAuth session, caches only sanitized credit metadata, and does not change quota percentages.
- Shared quota uses the installed Codex CLI over stdio, without browser cookies or model calls. Only quota windows, plan, service-reported credit balance, successful-read times, and retry state are cached. Use `--no-codex-online-usage` for local-only quota or `--codex-online-ttl N` to change the cache duration. The 60-second default is provisional; the service's polling allowance is not published, and rate limiting triggers an increasing backoff.
- Unknown or malformed local log records are skipped.

### License

MIT License. See `LICENSE`.

## 日本語

### バージョン

現在のバージョン: `1.2.0`

`1.2.0` ではChatGPT/Codex共通利用枠のオンライン取得を追加しました。Codexのローカル会話が止まっていても残量を更新できます。インストール済みCodex CLIの公式 `account/rateLimits/read` を使い、60秒キャッシュ・CLIに任せる認証更新・再試行待機を備えます。ローカルトークンの指標とサービスが返すクレジット残高は、quotaの％と分けて扱います。

`1.1.4` では Claude の枯渇予測と `quota changed` の経過時間を修正しました。Claude online usage endpoint は取得のたびに `resets_at` を1秒未満ずらして返しますが、モニターはリセット時刻を完全一致で比べていたため、過去のスナップショットが同じウィンドウと判定されず、予測が一度も表示されず、`quota changed` も％が実際に動いた時刻ではなく直近の取得時刻を示していました。リセット時刻を分単位で比べるようにしました。

`1.1.4` ではあわせて、Claude の％が数分単位で止まる問題を修正しました。実測では、usage endpoint は OAuth token ごとに1時間あたり約28回までしか続けて応答しませんでした（公開仕様ではなく、変わる可能性があります）。`1.1.1` からの cache TTL 60 秒ではこの上限を約30分で使い切り、以後は HTTP 429 の backoff で％が数分古いままになることを繰り返していました（1台だけで使っていても起きます）。既定の TTL を 150 秒にし、429 ではサーバーが返す `Retry-After` に従って待ち、429 を `claude-online-errors.jsonl` に記録するようにしました。また Claude Code の login token の期限が切れているときは取得せず「Claude Code による token の更新待ち」であることを表示し、token が更新されたらすぐ取得し直します。観測では、期限切れの token には 401 ではなく 429 が返り、再試行しても表示が古いままになっていました。token は Claude Code を使ったときに更新され、有効期間は約8時間でした。使用率の履歴は 30 日分だけ残し、ファイルの末尾から読むようにしました（以前は上限なく増え、更新のたびに全体を読んでいました）。

`1.1.3` では macOS で Claude online quota を使えるようにし、`1.1.1` の freshness 修正を完了しました。`run.cmd` が `--claude-online-ttl 300` を渡し続けていたため `5 hours`/`1 week` の％反映が最大5分遅れていましたが、launcher から指定を外し既定の 60 秒が効くようにしました。macOS の Claude Code は login を credentials file ではなく Keychain に保存するため、Keychain から token を読むようにしました。macOS 用の launcher `run.command` を追加しました。

`1.1.2` では Codex のレート制限ウィンドウの誤分類を修正しました。Codex の `primary`/`secondary` キーは、どちらが5時間でどちらが週次かを確実には表していませんが、モニターはこれまで `primary` を常に5時間ウィンドウ、`secondary` を常に週次ウィンドウとみなしていました。アカウントが現在ウィンドウを1つしか返さない場合（例: 5時間枠が存在しない場合）でも、キーをそのまま信用せず実際のウィンドウ長（`window_minutes`）で分類するようにしたため、どちらのキーにデータが来ても `5 hours` / `1 week` が正しく表示されます。

`1.1.1` では freshness に関する退行を2件修正しました。Claude online quota の cache TTL を 60 秒に戻し（`1.1.0` で 300 秒に伸びており、`5 hours`/`1 week` の％反映が遅れていました）、`run.cmd` の既定引数がユーザー指定の `--claude-online-ttl` / `--codex-reset-credits-ttl` を黙って上書きしていた問題を修正しました。

`1.1.0` では freshness 表示を改善し、Codex reset credit 表示を追加しました。Claude の token freshness と quota freshness をより明確に分け、利用可能な Codex reset credit は補助行として表示します。

### 方針

このモニターは、推測したトークン上限よりも、できるだけ正確な「残り使用量」を優先します。

| 方針 | 理由 |
| --- | --- |
| 残り％を先に表示 | 作業中に一番知りたいのは、あとどれだけ使えるかです。 |
| 可能な限り provider が出す quota 値を使う | サブスクリプション上限は、ローカルの token 合計だけでは正確に再現できません。 |
| token 詳細はローカルから読む | Tokens、Breakdown、Burn Rate、Activity はローカルの transcript/session から低負荷で取得できます。 |
| オンライン残量は短時間キャッシュ | 残量照会はmodel callではありませんが、画面更新のたびに呼ぶ必要はありません。 |
| 古いデータは明示 | 古い snapshot も、いつ取得したものかが分かるなら参考情報として使えます。 |

### 表示項目

| 項目 | 意味 |
| --- | --- |
| `Status` | quotaのリスク状態、古い記録なら `STALE SNAPSHOT`、共通残量を表示できる状態でオンライン取得に失敗したら `UPDATE FAILED`。`Projected` は混ぜません。 |
| `5 hours` | 5時間枠の残り％、使用済み％、reset 時刻。 |
| `1 week` | 週間枠の残り％、使用済み％、reset 時刻。 |
| `Projected` | Codexのローカル残量を使うときの補助行。quotaと同じ値か、トークンに基づく上限付きの推定を表示します。オンライン共通残量には適用しません。 |
| `Predicted End` | 現在の増加ペースで 100% に達する予測時刻。履歴が足りない場合は unavailable。 |
| `Burn Rate` | 観測された tokens/min。 |
| `Breakdown` | input、output、cache creation、cache read tokens。 |
| `Tokens` | active sourceで観測したClaude Code/Codexのローカルトークン数。ChatGPT全体の活動量や請求量ではありません。 |
| `Activity` | 最終 token activity と parsed event 数。 |
| `Quota Read` | monitor が quota snapshot を読んだ時刻からの経過時間。値自体が更新された時刻とは別です。 |
| `Source` | `quota changed`、`token_count`、`transcript`、`file updated` など、quota と token source の鮮度。 |
| `Credits` | サービスが返す場合のクレジット残高。quotaの％や獲得済みのReset Creditsとは別項目です。 |
| `Reset Credits` | Codex の利用可能な reset credit が見つかった場合だけ表示する補助行。各券の付与日時と期限を表示します。 |

### 表示例

以下は reset credit の件数・日時を含め、完全なダミーデータです。

```text
AI LIMIT MONITOR
============================================================================
mode: WATCH    updated: 2031-01-10T12:30:00+09:00    refresh: 15s normal
rate limit percentages use the freshest provider quota snapshot available

CLAUDE CODE    plan: pro
----------------------------------------------------------------------------
Status      WATCH
5 hours     [##########------------------------]  30% left   70% used   reset 13:40
1 week      [####################--------------]  60% left   40% used   reset Jan 11
Predicted End 5 hours: after reset
Burn Rate   12,480 tokens/min
Breakdown   in 120,000 | out 18,400 | cache new 32,000 | cache read 410,000
Tokens      580,400 observed
Activity    last 12:29 | events 42
Quota Read  15s ago
Source      rate_limits online | quota changed 1m ago | context local transcript | transcript 20s ago

CHATGPT / CODEX    plan: plus
----------------------------------------------------------------------------
Status      OK
5 hours     [#############---------------------]  38% left   62% used   reset 16:58
1 week      [##########################--------]  75% left   25% used   reset Jan 17
Predicted End 5 hours: 15:25
Burn Rate   24,900 tokens/min
Breakdown   in 850,000 | out 26,000 | cache new 0 | cache read 1,200,000
Tokens      2,076,000 observed
Activity    last 12:29 | events 128
Quota Read  12s ago
Source      ChatGPT + Codex shared quota online | quota changed 1m ago | token_count 12s ago | file updated 3s ago
Credits     25.0 balance
Reset Credits 2 available
  #1  granted 2031-01-01 09:00:00 +0900 | expires 2031-02-01 09:00:00 +0900
  #2  granted 2031-01-05 18:30:00 +0900 | expires 2031-02-05 18:30:00 +0900
```

### データ取得方法

| 機能 | Claude Code の取得元 | ChatGPT/Codex の取得元 | そのデータを使う理由 |
| --- | --- | --- | --- |
| 5時間 quota % | ローカル Claude Code OAuth session で `https://api.anthropic.com/api/oauth/usage` を呼ぶ | オンライン `account/rateLimits/read` の300分枠。失敗時はキャッシュまたはローカル記録 | quota % は provider が持つ account/session データが必要です。ローカル token 合計だけでは subscription limit を再現できません。 |
| 週間 quota % | 同じ Claude usage endpoint の `seven_day` | オンライン `account/rateLimits/read` の10080分枠。失敗時はキャッシュまたはローカル記録 | 週間上限はaccount windowの値です。5時間・週間の区別は実際の長さで行い、`primary`/`secondary` の名前だけでは決めません。 |
| reset 時刻 | Claude usage endpoint の `resets_at` | オンラインの `resetsAt`、またはローカル記録 | reset は provider quota snapshot と一緒に出る値です。 |
| token breakdown | Claude Code transcript files と、存在する場合は statusLine context | Codex `token_count.info.total_token_usage` と usage records | active な token activity を低負荷に見るには、ローカルファイルが最も直接的です。 |
| Burn Rate | timestamp 付き Claude transcript/statusLine history | timestamp 付き Codex session events | burn rate は複数のローカル観測点から計算でき、online quota call は不要です。 |
| plan 表示 | 取得できる場合のみ Claude Code credentials metadata | オンライン取得値、またはローカル記録 | plan は参考表示であり、推測表示は避けます。 |
| Projected quota | 使いません | ローカル残量を使うときだけ、Codex cumulative `token_count` 差分を経過時間とトークン増分で制御して使用 | ローカル取得時の補助推定であり、オンライン共通残量を置き換えません。週間枠は推定しません。 |
| クレジット残高 | 使いません | `account/rateLimits/read` が返す場合の残高 | quotaの％やReset Creditsと混同しないため別項目で表示します。 |
| Reset credits | 使いません | 任意の ChatGPT account reset-credit endpoint。sanitize して cache | Reset credit は quota window ではありません。別表示し、残り％の計算には使いません。 |
| 鮮度 | online cache age、statusLine capture age、transcript age | オンライン取得の成功時刻、ローカルtoken eventの経過時間とsession file更新時刻 | 表示値が live、cached、stale のどれか判断するためです。 |

### 抽出ロジック

- monitor は JSON/JSONL のみを scan します。不明または壊れた record は skip します。
- 通常モードでは全履歴ではなく、新しい session candidate を優先して読みます。診断時は `--full-scan` を使えます。
- usage record は、message/request identity がある場合はそれで重複排除し、ない場合は timestamp/model/token tuple で重複排除します。
- Claude token totals は local transcript を解析したうえで、最新の active transcript source を使います。
- Codex token totals は active session file の最新 cumulative `token_count.info.total_token_usage` を優先します。これにより古い session を現在値へ合算しないようにします。
- Claude quota snapshot は online usage endpoint を優先します。local statusLine の `rate_limits` は、online quota が使えない場合の fallback data として扱います。
- ChatGPT/Codex共通残量は、オンライン成功値、最後に成功したオンラインキャッシュ、オンライン記録がない場合のローカル記録の順に選びます。
- subscription quotaの％はproviderが返すウィンドウから取得し、manual token limitでは算出しません。

### Claude Online Usage

`run.cmd`（macOS では `run.command`）は既定で Claude online quota を有効にします。

```cmd
run.cmd
```

access token は次の順で読みます。

1. `CLAUDE_CODE_OAUTH_TOKEN`
2. macOS のみ: Claude Code の Keychain 項目（`Claude Code-credentials`）を `security` コマンドで読みます。初回に macOS がアクセス許可を求めることがあります。ディスクに残った credentials file が期限切れの token を持つことがあるため、Keychain を先に読みます。
3. Claude Code credentials file

既存の Claude Code OAuth session を使って Claude usage endpoint を呼びます。これは usage/quota 確認であり、model inference ではないため、会話 token を消費する類の呼び出しではありません。レスポンスは既定で 150 秒だけキャッシュします（`--claude-online-ttl`）。実測では token ごとに1時間あたり約28回までしか続けて応答しなかったため、約130秒より短くすると HTTP 429 になりやすくなります。

```text
AI usage monitor cache directory / claude-online-usage-cache.json
```

キャッシュするのは quota と timestamp だけです。OAuth token は保存しません。online request が失敗した場合は、最後の cache または local statusLine snapshot にフォールバックし、source を stale として表示します。online quota が使える場合は、local statusLine の `rate_limits` より優先します。

Claude online usage endpoint は、このローカル monitor のために使っている undocumented helper です。高頻度の公式 API のように扱わないため、HTTP 429 ではサーバーが `Retry-After` を返せばそれに従い（無ければ5分）backoff し、429 を同じディレクトリの `claude-online-errors.jsonl` に追記します。Claude Code の token が期限切れのあいだは、Claude Code が更新するまで取得しません。

### Claude Local Token Flow

Claude の token 詳細は local transcript から読みます。

```text
Claude Code transcript directory
```

statusLine capture は、Claude Code が local に context-window や rate-limit を渡す場合の補助として引き続き使えます。

```text
AI usage monitor cache directory / claude-statusline.json
AI usage monitor cache directory / claude-statusline-history.jsonl
AI usage monitor cache directory / claude-statusline-heartbeat.json
```

診断コマンド:

```cmd
scripts\diagnose_claude_statusline.cmd
```

statusLine capture と診断スクリプトは Windows 専用（`.cmd`）です。macOS では Claude quota は online usage endpoint からのみ取得します。

### ChatGPT / Codex Data Flow

利用枠を共有するアカウントでは、オンライン取得した共通残量にChatGPTとCodexの両方の消費が反映されます。[共通利用枠の公式説明](https://help.openai.com/en/articles/20001625-understanding-chatgpt-and-codex-shared-usage-limits)に従い、インストール済みCodex CLIの[公式app-server accountインターフェース](https://learn.chatgpt.com/docs/app-server)で照会します。会話やモデルのturnは開始しません。

前提条件は、`codex` が `PATH` から実行でき、残量を確認したいChatGPTアカウントでCLIにログイン済みであることです。この取得処理はAPIキーだけの認証には対応しません。ランチャーでは既定で有効ですが、Pythonモジュールを直接起動する場合は `--codex-online-usage` を指定します。

| オプション | 動作 |
| --- | --- |
| `--codex-online-usage` | 共通残量のオンライン取得を有効にします。 |
| `--no-codex-online-usage` | 残量をCodexのローカル記録だけから取得します。別機能のReset Credits照会には影響しません。 |
| `--codex-online-ttl N` | 取得成功値をN秒キャッシュします。既定は60秒です。 |

キャッシュが切れたら、短時間起動するstdio app-serverから共通残量を取得します。初回と、動作中に前回の認証更新から6時間以上経過した場合は、公式CLIへ認証更新を依頼します。認証エラー時も更新して1回だけ再試行します。CLI自身が保存済みの認証情報を更新することはありますが、モニターはOAuth tokenの更新処理を実装せず、tokenをquotaキャッシュに保存しません。

取得失敗時は最後の成功値と成功時刻を保持し、成功済みのオンライン記録がなければローカル記録を使います。失敗理由は `Notes` に表示し、quotaが表示できる場合は `Status` を `UPDATE FAILED` にします。再起動後も待機状態を保持し、取得制限なら初回300秒、その他の失敗なら60秒から待機を始め、最大1時間まで増やします。成功履歴は最大240件です。

オンライン残量にローカルトークン由来の推定を加えず、キャッシュのリセット時刻を過ぎただけで回復したとも仮定しません。返されるウィンドウはアカウントによって異なります。`Credits` はサービスが返す残高です。獲得済みの `Reset Credits` は別途照会し、quotaの残り％には加算しません。

実アカウントの取得・強制認証更新・更新後の再取得を確認しました。定期認証更新の分岐は、隔離したキャッシュの更新確認時刻を古くして検証しています。ランチャーの構文は検査済みですが、対応プラットフォームすべての実動作、実時間6時間の定期更新、認証情報の自然失効を跨ぐ復旧は未検証です。

トークン数・内訳・burn rate・活動時刻は、引き続きCodexのローカルsession JSONLから取得します。ChatGPTのトークン数や、共通枠の消費を製品別に分けた内訳ではありません。

```text
Codex session directory
```

monitor は毎回、複数の新しい session candidate を読み、active source の最新 cumulative `token_count` を優先します。これにより古い session を合算せず、active session を拾える確度を上げます。ただし Codex の account UI が local JSONL より先に更新される場合があります。その差は `Source` の `quota changed`、`token_count` age、file update age で見えるようにします。

`Projected` はCodex 5時間枠のローカル取得時の補助表示です。オンライン共通残量には適用しません。

- `from quota`: provider の 5時間 quota が十分新しい、または local token movement が小さいため、`Projected` は公式 5時間 quota と同じ値を表示します。
- `from token_count`: 5時間 quota % が3分以上変わらず、かつ cumulative `token_count` が履歴換算で0.5%以上動いた場合だけ、local estimate を加算します。

token から percent への換算は、同じ reset window 内で過去に quota % が増えた複数区間の中央値を使い、大きな外れ値を除外します。1回の補正幅は provider 値から最大 +15% までに制限します。これにより、作業中の短い token burst で推定が暴れすぎることを防ぎつつ、active development 中の quota 反映遅れを見えるようにします。

Codex reset credit は launcher で有効な場合に別途読みます。monitor は status、granted time、expiration time など表示に必要な sanitized credit field だけを local cache に保存します。access token と account ID は表示・キャッシュしません。reset-credit request が失敗しても、quota と token 表示は通常通り継続します。

### 更新頻度

`run.cmd` は watch mode で起動します。

```cmd
run.cmd
```

macOS では Finder で `run.command` をダブルクリックします（ターミナルから `./run.command` に同じ引数を渡しても使えます）。

1回だけ実行:

```cmd
run.cmd --once
```

profiles:

| Profile | 画面更新間隔 |
| --- | --- |
| `fast` | 10秒 |
| `normal` | 15秒 |
| `slow` | 30秒 |
| `--refresh N` | 任意秒数 |

画面は 15 秒ごとに更新しますが、Claude online quota は既定で150秒、ChatGPT/Codex共通残量は60秒、Codex reset creditは300秒キャッシュします。Claude/Codex の local file は画面更新ごとに読み直します。

### Commands

実データで実行:

```cmd
run.cmd --once
```

source path を表示:

```cmd
run.cmd --once --details
```

診断用に全履歴を scan:

```cmd
run.cmd --once --full-scan
```

fixture data で実行:

```cmd
run.cmd --once --no-claude-online-usage --no-codex-online-usage --no-codex-reset-credits --claude-path tests\fixtures\claude-statusline.json --codex-path tests\fixtures\codex
```

JSON output:

```cmd
run.cmd --once --json
```

ANSI color を無効化:

```cmd
run.cmd --once --no-color
```

色のルールは意図的に絞っています。

- `quota changed ...` は、残り％が最後に変化した重要ポイントとして強調します。
- `Projected` の項目名は常に token-source 色で表示します。値と `from token_count` は token-count 補正が有効なときだけ token-source 色にし、`from quota` の値は通常色のままにします。
- `Burn Rate`、`Breakdown`、`Tokens` の token 数値だけを token 系 source 色にします。項目名は通常表示のままです。
- `token_count` と `transcript` は token data の取得元なので同じ token 系 source 色にします。
- token-source 色は青系にし、`OK` などの緑 status と混同しないようにします。
- `Quota Read` と `file updated` は補助時刻であり、quota が変化した根拠ではないため強調しません。

テスト:

```cmd
cmd.exe /c "set PYTHONPATH=src&& python tests/test_parser.py"
cmd.exe /c "set PYTHONPATH=src&& python -m unittest discover -s tests -p test_codex_online.py -v"
```

### Privacy And Limits

- browser cookie は読みません。
- Claude OAuth token は usage endpoint 呼び出しにだけ使い、保存・表示・キャッシュしません。
- Claude online quota call は model inference call ではありません。
- Codex reset-credit lookup は既存の local Codex OAuth session を使い、sanitized credit metadata だけを cache し、quota % は変更しません。
- 共通残量はインストール済みCodex CLIとstdioで通信して取得し、ブラウザーのCookieやモデル呼び出しは使いません。保存対象はquota window・plan・サービスが返すクレジット残高・取得成功時刻・再試行状態だけです。ローカル取得だけに戻す場合は `--no-codex-online-usage`、キャッシュ期間の変更は `--codex-online-ttl N` を使います。既定60秒は暫定値です。サービスの取得回数上限は公開されていないため、制限時は待機時間を増やします。
- 不明または壊れた local log record は skip します。

### License

MIT License です。詳細は `LICENSE` を参照してください。
