# ai-trading-analysis

Buy/sell signal alerts and an end-of-day portfolio report for US stocks and ETFs, delivered to
Telegram and run for free on GitHub Actions. It is built for a GoTrade portfolio, but works with
any broker: GoTrade has no public API, so the bot **only alerts** - you place trades yourself.

> Not financial advice. Signals are simple, transparent rules on delayed Yahoo Finance data.

## What you get

| When (New York time) | Message |
|---|---|
| Every 30 min, 9:35-15:35, trading days | **Market check.** Benchmarks, portfolio value and P&L, holdings table, notable news. New BUY/SELL/TRIM signals and strong news make a sound; routine checks are delivered silently. |
| 16:20 after the close | **End-of-day report.** Optional AI summary, P&L per holding, exposure across funds, technicals table for holdings and watchlist, all signals at the close, news sentiment, top new candidates from an S&P 500 scan, and the alerts sent during the day. |

US holidays and early closes are handled with the NYSE calendar. All amounts are in USD.

## How signals work

Each ticker is evaluated with the rules in [config/strategy.yaml](config/strategy.yaml)
(every threshold is editable).

**Long-term** (ETFs, and companies you hold for the long run)

| Signal | Rule |
|---|---|
| BUY - pullback | Price within 2% of its 50-day average, above the 200-day average, RSI <= 50 |
| BUY - dip | Fund 5/10/15/20/30% below its 52-week high; company 12/20/30% below with the 50-day still above the 200-day. Each deeper level alerts again. |
| BUY - golden cross | 50-day average crossed above the 200-day in the last 5 sessions |
| SELL (companies) | Closed below the 200-day average 3 sessions in a row, or a death cross |
| TRIM (portfolio) | One company > 25% of the portfolio counting fund look-through, or one sector fund > 30% |

Funds you hold are never told to sell on technicals; they get "add on the dip" signals instead.

**Swing** (volatile companies)

| Signal | Rule |
|---|---|
| BUY - oversold bounce | RSI was < 30 near the lower Bollinger band and is turning up; skipped when ADX >= 28 in a downtrend. Stop = price - 2 x ATR, target = middle band. |
| BUY - breakout | Close above the prior 20-day high on >= 1.5x average volume (projected intraday), above the 50-day average |
| SELL | +15% take-profit, stop-loss (2 x ATR, max 10%), or a 3 x ATR trailing stop from the 20-day high close |
| TRIM | RSI >= 70 and price above the upper Bollinger band |

**Growth score (companies, 0-100).** Revenue and earnings growth, ROE, free cash flow, PEG or
forward P/E, and analyst-target upside from Yahoo Finance. Long-term company BUYs scoring below 50
become **WATCH**. The end-of-day scan only lists S&P 500 names that have a BUY setup *and* score at
least 50.

Holdings use long-term rules by default. Add `styles: [swing]` (or `[long_term, swing]`) to a
holding to use the swing exit rules instead. Companies on the watchlist are checked for both styles.

**Alerts are not repeated.** A signal makes a sound once. While it stays active it is listed
silently under "Still active", and it alerts again only if it disappears for 20+ hours and comes
back.

## News sentiment

Every 30-minute check fetches the latest Yahoo Finance headlines (last 48 hours, up to 6 per
ticker) for your holdings and watchlist. Gemini scores them in one batched call. The end-of-day
report also scores the scan candidates.

- **Score** from -1 (very bearish) to +1 (very bullish), with the key headline (linked) and a
  one-line reason. Gemini ignores headlines that are not really about the company; Yahoo's ticker
  tags are unreliable. For funds, sector and market news counts.
- **Notes only.** Sentiment never changes a signal. A score of at least +/-0.4 shows as a
  `📰 News:` note under the signal, and in the "Holdings news" line of the 30-minute check.
- **News alerts** (with sound): a score of at least +/-0.6 on a holding or watchlist stock, once
  per story. Set `news.alert_watchlist: false` to alert on holdings only.
- **End-of-day:** a news section for every holding plus notable watchlist names. The AI summary
  also receives the scores.

**Staying within the free Gemini quota.** Google does not publish fixed free-tier limits; you can
see yours in Google AI Studio on the rate limits / usage page.

- News uses `gemini-flash-lite-latest`, the summary uses `gemini-flash-latest`. They are different
  models, so they use separate quotas.
- Headlines that have not changed since the last run are not sent again. Runs with no new
  headlines make no call.
- At most 14 news calls per trading day (13 checks + 1 at the close), and never more than
  `news.daily_call_budget` (20) per Pacific-time day, which is when Gemini quotas reset.
- If Gemini reports a quota error, news is scored at most once an hour for 7 days, and the
  messages say so. Signals keep working without news.

## Setup

### 1. Repository secrets

In GitHub: **Settings > Secrets and variables > Actions > New repository secret**.

| Secret | Value |
|---|---|
| `TELEGRAM_BOT_TOKEN` | Token from @BotFather |
| `TELEGRAM_CHAT_ID` | Your chat ID (send your bot a message first so it can reply) |
| `PORTFOLIO_YAML` | Your holdings in the format of [config/portfolio.example.yaml](config/portfolio.example.yaml) |
| `GEMINI_API_KEY` | Optional but recommended. Enables news sentiment and the AI summary (see below). |

Optional **variable** (same page, *Variables* tab): `GEMINI_MODEL`, default `gemini-flash-latest`.

**This repository is public. Keep holdings in the `PORTFOLIO_YAML` secret and never commit them.**
`config/portfolio.yaml` is git-ignored for local runs.

Example `PORTFOLIO_YAML`:

```yaml
holdings:
  - ticker: MSFT
    shares: 0.25
    avg_cost: 470          # average cost per share, USD
  - ticker: SPY
    shares: 0.87
    avg_cost: 670
    is_fund: true
    fund_type: broad_equity
    equity_holding_weights: {MSFT: 6}   # % of the fund in a company, for exposure
```

After each trade in GoTrade, update the `PORTFOLIO_YAML` secret with the new shares and average
cost.

### 2. Get a free Gemini API key (for news sentiment and the AI summary)

1. Open [Google AI Studio - API keys](https://aistudio.google.com/apikey) and sign in with a Google
   account.
2. Click **Create API key**. Let it create a new project, or pick an existing one.
3. Copy the key and save it as the `GEMINI_API_KEY` repository secret.
4. Do **not** enable billing. Without billing the key stays on the free tier. See
   [News sentiment](#news-sentiment) for how the bot stays within the quota. If the summary model
   is busy or over quota, the bot retries once with `gemini-flash-lite-latest`, then skips the
   summary.

Privacy: on the free tier Google may use prompts to improve its products. The bot therefore sends
only public headlines, percentages (weights, P&L %, day change), prices, indicators and signals -
never share counts or dollar values.

### 3. Turn it on

Scheduled workflows only run from the default branch, so merge to `main`. Then test from the
**Actions** tab: open *Intraday check* or *End-of-day report*, click **Run workflow**, and tick
**force** (and **dry_run** to see the message in the log without sending it).

## Running locally

Requires [uv](https://docs.astral.sh/uv/).

```powershell
uv sync
Copy-Item config\portfolio.example.yaml config\portfolio.yaml   # then edit it

uv run trading-analysis intraday --dry-run --force    # print the 30-minute check
uv run trading-analysis eod --dry-run --force          # print the end-of-day report
uv run trading-analysis eod --dry-run --force --no-scan --no-ai   # faster

uv run ruff check . ; uv run ruff format --check . ; uv run pytest
```

`--dry-run` prints instead of sending and does not save state (it still calls Gemini when
`GEMINI_API_KEY` is set). Without `--dry-run`, set `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` and
optionally `GEMINI_API_KEY` as environment variables. If `config/portfolio.yaml` does not exist,
the `PORTFOLIO_YAML` environment variable is used.

## How it runs

| Workflow | Purpose |
|---|---|
| [intraday.yml](.github/workflows/intraday.yml) | 30-minute checks (cron in `America/New_York`, so daylight saving is automatic) |
| [eod.yml](.github/workflows/eod.yml) | End-of-day report at 16:20, with a 17:30 backup (sent once per session) |
| [ci.yml](.github/workflows/ci.yml) | Lint and tests on every push |
| [keepalive.yml](.github/workflows/keepalive.yml) | Weekly: re-enables the schedules and pushes an empty commit if `main` has been quiet for 45 days (GitHub pauses schedules in public repos after 60 days of no activity) |

Alert history, the "report already sent" marker, cached fundamentals and news scores, and the
daily Gemini call count are kept in `.state/state.json` and carried between runs with the GitHub
Actions cache.

**Timing.** GitHub may start scheduled runs 5-30 minutes late at busy times, and the bot accepts
runs up to 30 minutes after the close. If you need runs exactly on time, a free
[cron-job.org](https://cron-job.org) job can call the GitHub API's `workflow_dispatch` endpoint
instead. That needs a fine-grained token limited to this repository with *Actions: write*.

## Project layout

```
config/strategy.yaml          thresholds, watchlist, scan settings
src/trading_analysis/
  cli.py                      intraday / eod entry points
  market_data.py              Yahoo Finance downloads, S&P 500 list
  indicators.py               SMA, RSI, MACD, Bollinger, ATR, ADX (via `ta`)
  signals.py                  long-term, swing and concentration rules
  fundamentals.py             growth score
  portfolio.py                holdings, P&L, look-through exposure
  market_clock.py             NYSE sessions, holidays, early closes
  news.py                     headlines, Gemini sentiment scoring, quota guard, news alerts
  state.py                    alert de-duplication
  reports.py                  Telegram HTML messages
  telegram.py, gemini.py      delivery and the Gemini REST client
  ai_summary.py               end-of-day AI summary
tests/                        offline unit tests
```

## Credits

The strategy logic, the growth checklist and parts of the Telegram sender are adapted from
[ZhuLinsen/daily_stock_analysis](https://github.com/ZhuLinsen/daily_stock_analysis) (MIT). See
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md). Market data comes from
[yfinance](https://github.com/ranaroussi/yfinance), indicators from
[ta](https://github.com/bukosabino/ta), and the NYSE calendar from
[exchange_calendars](https://github.com/gerrymanoim/exchange_calendars).
