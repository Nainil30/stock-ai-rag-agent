# Getting started: from a fresh clone to your own paper portfolio

This guide assumes you have never seen the project. Follow it top to bottom the first time, then use
the [cheat sheet](#cheat-sheet) at the end.

> **Paper only.** Nothing here connects to a broker or places a real trade. The tool tells you what
> your rules would do. You decide whether to copy anything into your real brokerage account.
> Not investment or tax advice.

**Contents**

1. [What you need](#1-what-you-need)
2. [Install](#2-install)
3. [Try the demo (no personal data)](#3-try-the-demo-no-personal-data)
4. [How your data stays private](#4-how-your-data-stays-private)
5. [Set up your own portfolio](#5-set-up-your-own-portfolio)
6. [The daily loop](#6-the-daily-loop)
7. [Telegram bot (optional, free)](#7-telegram-bot-optional-free)
8. [Run it automatically every weekday](#8-run-it-automatically-every-weekday)
9. [Change your rules](#9-change-your-rules)
10. [Presenting or screen-sharing safely](#10-presenting-or-screen-sharing-safely)
11. [How it works](#11-how-it-works)
12. [Troubleshooting](#12-troubleshooting)
13. [Cheat sheet](#cheat-sheet)

---

## 1. What you need

| Thing | Needed? | Why |
|---|---|---|
| [git](https://git-scm.com) | yes | clone the repo |
| [uv](https://docs.astral.sh/uv/getting-started/installation/) | yes | installs Python 3.11+ and every dependency for you |
| [Ollama](https://ollama.com) | recommended | free local LLM for the rule compiler, research memos and weekly narration. Without it, use `LLM_PROVIDER=fake`. |
| Node 18+ | no | only to rebuild the dashboard. The API serves a prebuilt copy when one exists. |
| A Telegram account | no | phone notifications and approvals |

No API keys, no sign-ups, no paid data. Everything below costs $0.

## 2. Install

```bash
git clone https://github.com/Nainil30/stock-ai-rag-agent.git
cd stock-ai-rag-agent
uv sync
uv run stock-agent --help
```

If you plan to use the local LLM (about 5 GB download, one time):

```bash
ollama pull qwen3:8b
```

Every command below starts with `uv run`. Or activate the venv once (`.venv\Scripts\activate` on
Windows, `source .venv/bin/activate` on macOS/Linux) and drop the prefix.

## 3. Try the demo (no personal data)

```bash
uv run stock-agent demo
```

Then open http://127.0.0.1:8000.

The demo is fully separate from your own portfolio:

- It uses **built-in fixture data** (2018–2025) and a deterministic FakeLLM: no network, no Ollama.
- It writes to a **throwaway folder**, never to your `data/`.
- It **never reads your private config** (`config/local/`), even if you have one.
- It is labelled **DEMO** in the dashboard header.

This makes the demo the right thing to show in a talk, interview or LinkedIn video. Your real portfolio
cannot appear in it.

## 4. How your data stays private

Everything personal lives in folders that git ignores. The repo itself only holds **templates**
with made-up numbers.

| What | Where | In git? |
|---|---|---|
| Templates: watchlist, targets, rules, portfolio settings | `config/*.yaml`, `config/rules.md` | yes (examples only) |
| **Your** watchlist, targets, rules, settings | `config/local/` (created by `init`) | **no** |
| Your holdings CSV | `my-data/` (any name) | **no** |
| Ledger, prices, knowledge base | `data/` | **no** |
| Weekly reports | `reports/` | **no** |
| Telegram token, keys | `.env` | **no** (only `.env.example`) |

Three guards back this up:

1. `.gitignore` covers all of the above.
2. `uv run stock-agent privacy check` (also a pre-commit hook and a CI step) **fails** if any ledger,
   `.env`, `config/local`, holdings CSV, database or generated report is tracked by git.
3. `uv run stock-agent doctor` runs the same check and tells you exactly how to fix it.

If you fork the repo and push your changes, your portfolio stays on your laptop.

## 5. Set up your own portfolio

### 5.1 Create your private config

```bash
cp .env.example .env            # Windows PowerShell: Copy-Item .env.example .env
uv run stock-agent init
```

`init` copies the templates into `config/local/` (only the first time; it never overwrites your edits).
It also creates your ledger in `data/`. From now on, **edit the files in `config/local/`**, not the
ones in `config/`.

In `.env`, the defaults are fine. Set `LLM_PROVIDER=fake` if you don't have Ollama.

### 5.2 Tell it what you own

Copy the example and replace the rows with your holdings:

```bash
mkdir my-data
cp examples/holdings.example.csv my-data/holdings.csv
```

```csv
ticker,quantity,cost_basis_per_share,acquired_date
VOO,12,380.00,2023-03-15
MSFT,5,310.50,2022-11-01
CASH,2500,,
```

- One row per purchase lot. If you bought the same stock on different dates, use separate rows so
  short- and long-term taxes come out right. If you don't know the exact lots, one row per stock
  with your average cost is fine.
- `CASH` sets your uninvested cash.
- Your broker's "positions" or "cost basis" export usually has these columns. Rename the headers to match.

Then import:

```bash
uv run stock-agent portfolio import my-data/holdings.csv
```

The importer checks every row: real-looking tickers, positive numbers, no future dates. It lists all
problems at once and imports nothing until the file is clean. It refuses to import over a ledger that
already has orders. Use `--replace` to start over deliberately.

### 5.3 Your watchlist, targets and settings

Edit these three files:

- `config/local/watchlist.yaml`: the stocks you would consider buying. Held stocks are always managed
  by the rules (stops, trims, dividends). New buys only happen for watchlist tickers.
- `config/local/targets.yaml`: the allocation you want, for example `VOO: 0.60`. Weights are
  fractions of your total value. `band` is how far a holding may drift before it is flagged.
- `config/local/portfolio.yaml`:
  - `index_fund`: where spare cash goes.
  - `monthly_deposit`: what you add each month. Set `0` if you don't add money on a schedule.
  - `tax`: your marginal rates.

### 5.4 Get data

```bash
uv run stock-agent data sync     # prices, statements, rates, factors: a few minutes the first time
uv run stock-agent kb ingest     # Wikipedia history for your watchlist (used by research memos)
uv run stock-agent status        # your portfolio, valued at the latest close
uv run stock-agent targets       # how far each holding is from its target
uv run stock-agent doctor        # checks everything and says what to fix
```

### 5.5 Ask for buys

New stock purchases only start from an **intent**. You say what you'd like to buy and roughly how
much; all 20 rules still decide whether and when. Examples: profitable companies only, not right
before earnings, not in FOMC week, keep a cash floor.

```bash
uv run stock-agent intent add MSFT 500 --note "cloud growth"
uv run stock-agent targets --propose     # turn every underweight target into an intent
```

`targets` only *suggests* sells. Selling is left to your rules (stop-loss, trims) and to you.

## 6. The daily loop

```bash
uv run stock-agent run-daily --sync      # fetch today's data, run the rules, propose orders
uv run stock-agent approvals list        # each order shows the rule and the reasons
uv run stock-agent approvals approve 7
uv run stock-agent approvals reject 8 --reason "waiting for earnings"
```

What happens inside `run-daily`:

1. Yesterday's approved orders fill at today's open (with slippage), on paper.
2. Splits and dividends are applied.
3. All rules run on data up to the close (never the future).
4. Proposed orders wait for your approval.
5. On Fridays a weekly report is written to `reports/` (gitignored).

If you skip days, it catches up on the missed trading days first.

Optional extras:

```bash
uv run stock-agent research MSFT                          # cited memo, every claim sourced
uv run stock-agent copilot "What if the stop loss were 20%?"
uv run stock-agent taxes                                  # estimated realized gains and tax by year
uv run stock-agent portfolio export                       # CSVs into my-data/ for your spreadsheet
uv run stock-agent serve api                              # dashboard on http://127.0.0.1:8000
```

## 7. Telegram bot (optional, free)

This gets you a daily summary on your phone and lets you approve orders from Telegram.

1. In Telegram, open **@BotFather**, send `/newbot` and follow the prompts. It gives you a token like
   `123456:ABC...`. **Treat it like a password.**
2. Put it in `.env` (never in any other file):
   ```
   TELEGRAM_BOT_TOKEN=123456:ABC...
   ```
3. Open your new bot in Telegram, press **Start** and send `hi`.
4. Find your chat id and put it in `.env` as `TELEGRAM_CHAT_ID=...`:
   ```bash
   uv run stock-agent telegram chat-id
   ```
5. Test it:
   ```bash
   uv run stock-agent telegram test
   ```

From now on `run-daily` messages you the run summary, pending orders and (on Fridays) the weekly
report.

To answer commands from your phone, keep this running:

```bash
uv run stock-agent telegram listen
```

| Send | Get |
|---|---|
| `/status` | value, cash, positions |
| `/pending` | orders waiting for approval |
| `/approve 7`, `/reject 8 too early` | decide from your phone |
| `/targets` | drift from your targets |
| `/events` | upcoming earnings and FOMC days |
| `/help` | this list |

Safety built into the bot:

- It **only answers your chat id**. Messages from anyone else are ignored and logged.
- It can approve or reject proposed **paper** orders. It cannot create orders, change rules or edit
  your watchlist.
- With `SHOW_AMOUNTS=false`, dollar amounts in messages are replaced by `$•••`.
- The token is never printed in logs or errors.

## 8. Run it automatically every weekday

Everything runs on your own machine; there is no cloud service to set up.

**Windows (Task Scheduler)**, 6 pm on weekdays (after the US close):

```powershell
schtasks /create /tn "stock-agent daily" /sc weekly /d MON,TUE,WED,THU,FRI /st 18:00 /tr "cmd /c cd /d C:\path\to\stock-ai-rag-agent && uv run stock-agent run-daily --sync"
```

**macOS / Linux (cron)**: run `crontab -e` and add:

```
0 18 * * 1-5 cd ~/stock-ai-rag-agent && uv run stock-agent run-daily --sync >> data/run.log 2>&1
```

If the laptop is off, nothing is lost: the next run catches up.

## 9. Change your rules

1. Edit `config/local/rules.md` in plain English.
2. Run `uv run stock-agent rules compile`. The LLM maps each sentence to a rule type and extracts
   parameters. It **asks instead of guessing** when wording is vague, and it shows a diff.
3. Confirm, and the new spec is written to `config/local/rules.yaml`.
4. `uv run stock-agent rules show` lists what is active.

Not sure about a change? Ask the copilot first. It backtests the candidate against your current
rules and returns adopt / reject / inconclusive with confidence intervals.

## 10. Presenting or screen-sharing safely

- **Best:** use `uv run stock-agent demo`. It has fixture data only and is labelled DEMO.
- **Showing your own setup:** set `SHOW_AMOUNTS=false` in `.env` or the shell.
  - `status`, `taxes`, the dashboard and Telegram then show `$•••` instead of dollar amounts and
    share counts.
  - Weights and percentages stay visible, so the tool still makes sense.
  - The dashboard shows a **PRIVACY MODE** badge.

PowerShell:

```powershell
$env:SHOW_AMOUNTS="false"; uv run stock-agent serve api
```

macOS/Linux:

```bash
SHOW_AMOUNTS=false uv run stock-agent serve api
```

## 11. How it works

```
rules.md ──LLM compiler──▶ rules.yaml (validated)
                                 │
prices, statements, rates ──▶ point-in-time data ──▶ rule engine (code, not LLM) ──▶ proposed orders
                                 │                                                    │
your intents, targets ───────────┘                                     you approve (CLI / dashboard / Telegram)
                                                                                      │
                                                        paper ledger ◀── fills at next open
```

- **The LLM never decides or sizes a trade.**
  - It compiles your English rules.
  - It writes cited research memos.
  - It drafts what-if candidates.
  - It narrates the weekly report.
  - Code does all the deciding.
- **No look-ahead.** Decisions on day *t* only see data known by the close of *t*. Orders fill at the
  open of *t+1*.
- **Everything is audited.** Every rule evaluation, order, LLM call and tool call is logged with a
  trace id. See the *Rule Log* page of the dashboard.

Glossary:

| Term | Meaning |
|---|---|
| intent | "I'd like to buy X for about $Y", the only way a new stock gets bought |
| lot | one purchase of a stock (quantity, price, date), used for tax |
| NAV | total value: positions + cash + T-bills |
| reserve | cash and T-bills as a share of NAV |
| drift | current weight minus target weight |
| profile | `personal` (yours), `demo` (fixtures), `backtest`, `forward_test` |

## 12. Troubleshooting

Run `uv run stock-agent doctor` first. It checks:

- Python, your private config and `.env`
- data, the knowledge base and Ollama
- Telegram and git privacy

For anything it flags, it prints the fix.

| Symptom | Fix |
|---|---|
| `doctor` shows 0 price rows | `uv run stock-agent data sync` |
| Research memo has few or no citations | `uv run stock-agent kb ingest` |
| `doctor`: Ollama not reachable | start Ollama, or set `LLM_PROVIDER=fake` in `.env` |
| `this profile already has orders; use --replace` | `portfolio import ... --replace` (starts your paper ledger over) |
| A ticker is never bought | add it to `config/local/watchlist.yaml`, then `intent add` |
| Telegram says *chat not found* | press **Start** in your bot, send a message, rerun `telegram chat-id` |
| Windows: DLL load failed on a very long path | `set UV_PROJECT_ENVIRONMENT=C:\venvs\stock-agent` and `uv sync` again |

## Cheat sheet

```bash
uv run stock-agent demo                               # safe demo, no personal data
uv run stock-agent init                               # create config/local + ledger
uv run stock-agent portfolio import my-data/holdings.csv
uv run stock-agent data sync && uv run stock-agent kb ingest
uv run stock-agent status | targets | taxes | doctor
uv run stock-agent intent add TICKER 500
uv run stock-agent targets --propose
uv run stock-agent run-daily --sync
uv run stock-agent approvals list | approve ID | reject ID
uv run stock-agent telegram chat-id | test | listen
uv run stock-agent serve api                          # dashboard
uv run stock-agent privacy check
```
