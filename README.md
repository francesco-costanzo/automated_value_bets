# Automated value bets

Finds positive-expected-value bets by treating a sharp book's no-vig price as the
fair price and shopping every other book for something better.

For each game about to start:

1. Take the reference book's (Pinnacle's) price on every outcome of a market.
2. Remove the vig to get fair probabilities.
3. Find the best price on each outcome at the books you can bet at.
4. If `fair probability x best price - 1` clears the threshold, alert (console,
   and text if Twilio is configured), size the stake with Kelly, and log it.
5. Keep tracking the reference price until the game starts, and record the
   closing no-vig price next to the bet.

## Setup

```
pip install -r requirements.txt
cp .env.example .env        # then fill in a key for the source you use
python Automated_Value_Bets.py            # scan until stopped
python Automated_Value_Bets.py --once     # one pass
python Automated_Value_Bets.py --report   # closing-line value by EV bucket
python -m pytest                          # tests
```

Every setting is an environment variable and is documented in `.env.example`.
Keys and phone numbers live in `.env`, which is git-ignored.

## Sources

Pick one with `SOURCE`. The pricing, scanning and logging code never sees a
vendor's format; each source converts its feed into the same `Event` / `Market`
/ `Quote` objects (`value_bets/models.py`).

| `SOURCE` | Feed | Notes |
|---|---|---|
| `oddspapi_rapidapi` | "Odds API" on RapidAPI (`odds-api1`), the original feed | Polling. Generic book feeds, not Ontario-specific. No price ages. |
| `oddspapi_v4` | OddsPapi v4, the same vendor's current API | Polling. Same market ids. Some Canada-specific books. Flags inactive prices. Paid self-serve keys get Pinnacle 30 s late (`pinnacle+30`). |
| `the_odds_api` | The Odds API v4 | Polling. Ontario-tagged books (`*_ca_on`). Reports when each market was last checked, so the age filter works. Pinnacle is read from its public site and can lag. |

None of the three has been run against a live key in this rewrite. The RapidAPI
adapter reproduces the requests and response paths of the original script; the
other two were written from the vendors' public docs. All three are tested
against sample payloads (`tests/test_sources.py`). Expect to adjust a field name
or two on first contact with real data.

### Adding a feed

Subclass `OddsSource` (`value_bets/sources/base.py`), implement `list_events`
and `fetch_odds`, and register it in `value_bets/sources/__init__.py`. A
streaming feed fits the same interface: keep the latest prices in memory, return
that snapshot from `fetch_odds`, stamp each `Quote.checked_at` with the time of
the last message, and set `POLL_SECONDS=1`.

Using one feed for Pinnacle and another for the books needs a step this repo
does not have yet: matching the same game across two feeds by team names and
start time.

## What changed from the original script

- **Structure:** maths, scanning, sources, logging and alerts are separate
  modules. The entry point is still `Automated_Value_Bets.py`.
- **Three-way markets** no longer crash (the original returned nothing for them).
- **Every market on every game** in the window is checked on each pass. The
  original stopped at the first hit and dropped the game.
- **One alert per game, market, line and side**, remembered across restarts.
- **Best price per outcome:** each outcome is priced at the best book, then
  tested against the threshold.
- **Same line only:** a book quoting a total of 9 is never compared with a
  reference quoting 8.5.
- **Age filter:** prices the feed last checked more than `MAX_QUOTE_AGE_SECONDS`
  ago are dropped, where the feed reports that time.
- **Book allowlist:** `BOOKS` restricts alerts to books you can use, with
  wildcards.
- **Poll interval** is a setting, default 30 s (was 90 s).
- **Closing-price log:** `bet_log.csv` records the reference book's closing
  no-vig price and the closing-line value for each bet. It is a new file with a
  header; the original headerless `bet_list.csv` is left alone.
- **No secrets in code:** keys and phone numbers come from the environment.
- **Unused imports removed** (pandas, numpy, pandas_datareader, pytz).

Unchanged by default: the 20-minute window, the 1% threshold, multiplicative
devig, full Kelly on a 5,000 bankroll, MLB, and the original market ids.

## Reading the report

`--report` groups logged bets by their EV at alert time and shows the average
closing-line value: `odds taken / closing fair odds - 1`. If a bucket beats the
close on average, the edge measured at alert time was real. If the 1-2% bucket
does not, raise `MIN_EV`.

## Caveats

- A polling feed is always some seconds behind. The window just before the start
  is when prices move most, so check the price at the book before betting.
- Automated access to sportsbook sites is against most books' terms. This code
  only reads third-party odds feeds and does not place bets.
