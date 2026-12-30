from dataclasses import replace
from datetime import timedelta

import pytest

from value_bets.betlog import FIELDS, BetLog
from value_bets.models import Event, Market, Quote
from value_bets.notify import Notifier, format_bet
from value_bets.runner import Runner
from value_bets.scanner import find_value_bets
from value_bets.sources.base import OddsSource


def make_event(start, pin=(2.39, 1.6494), book=(2.50, 1.58), event_id="e1"):
    m = Market(key="h2h", name="Moneyline", outcomes=("Jays", "Yankees"))
    for name, (home, away) in {"pinnacle": pin, "b": book}.items():
        m.add(name, "Jays", Quote(home, link="https://b/e1"))
        m.add(name, "Yankees", Quote(away))
    return Event(id=event_id, sport="MLB", home="Jays", away="Yankees", start=start, markets=[m])


# --- bet log -----------------------------------------------------------------

def test_log_roundtrip_and_closing_price(tmp_path, now, settings):
    path = tmp_path / "bet_log.csv"
    start = now + timedelta(minutes=10)
    bet = find_value_bets(make_event(start), settings, now)[0]

    log = BetLog(path)
    log.add(bet, "test")
    assert log.has(bet.key)
    assert path.read_text().splitlines()[0].split(",") == FIELDS

    # Pinnacle shortens the Jays to 2.30 / 1.70 before the start: the bet beat the close.
    later = now + timedelta(minutes=5)
    assert log.update_closing([make_event(start, pin=(2.30, 1.70))], later, settings) == 1
    row = BetLog(path).rows[0]  # re-read from disk
    closing = 1 / ((1 / 2.30) / (1 / 2.30 + 1 / 1.70))
    assert float(row["closing_fair_odds"]) == pytest.approx(closing, abs=1e-3)
    assert float(row["clv_pct"]) == pytest.approx((2.50 / closing - 1) * 100, abs=0.01)
    assert float(row["clv_pct"]) > 0

    # After the start the closing price is frozen.
    after = start + timedelta(seconds=1)
    assert log.update_closing([make_event(start, pin=(3.00, 1.40))], after, settings) == 0
    assert BetLog(path).rows[0]["closing_fair_odds"] == row["closing_fair_odds"]


def test_closing_price_needs_a_usable_reference(tmp_path, now, settings):
    log = BetLog(tmp_path / "bet_log.csv")
    start = now + timedelta(minutes=10)
    log.add(find_value_bets(make_event(start), settings, now)[0], "test")
    event = make_event(start)
    del event.markets[0].quotes["pinnacle"]
    assert log.update_closing([event], now, settings) == 0
    assert log.rows[0]["clv_pct"] == ""


def test_report_buckets(tmp_path, now, settings):
    log = BetLog(tmp_path / "bet_log.csv")
    assert "No logged bets" in log.report()
    start = now + timedelta(minutes=10)
    small = find_value_bets(make_event(start, event_id="e1"), settings, now)[0]  # ~2.1% EV
    big = find_value_bets(make_event(start, book=(2.60, 1.55), event_id="e2"), settings, now)[0]  # ~6.2%
    log.add(small, "test")
    log.add(big, "test")
    log.update_closing([make_event(start, pin=(2.30, 1.70), event_id="e1")], now, settings)
    report = log.report()
    assert "2-3%" in report and "5%+" not in report  # e2 has no closing price yet
    assert "(1 logged bets have no closing price)" in report


def test_original_headerless_csv_is_refused(tmp_path):
    path = tmp_path / "bet_list.csv"
    path.write_text("123,2024-08-12 19:05,Jays vs. Yankees,baseball\n")
    with pytest.raises(ValueError, match="BET_LOG_PATH"):
        BetLog(path)


# --- notifier ----------------------------------------------------------------

def test_alert_text_and_no_sms_without_credentials(monkeypatch, now, settings, capsys):
    for name in ("TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "TWILIO_FROM", "TWILIO_TO"):
        monkeypatch.delenv(name, raising=False)
    bet = find_value_bets(make_event(now + timedelta(minutes=10)), settings, now)[0]
    text = format_bet(bet, settings.timezone)
    assert "Match: Jays vs. Yankees" in text and "Bookmaker: b" in text
    assert "Time: Wed Jul 01 07:10 PM" in text  # 23:10 UTC shown in Toronto time
    assert "Price age: unknown" in text and "Link: https://b/e1" in text
    notifier = Notifier(settings.timezone)
    assert not notifier.sms_enabled
    notifier.send(bet)
    assert "VALUE BET" in capsys.readouterr().out


# --- runner ------------------------------------------------------------------

class FakeSource(OddsSource):
    name = "fake"

    def __init__(self, events):
        self.events = {e.id: e for e in events}
        self.schedule_calls = 0
        self.fetched = []

    def list_events(self, start, end):
        self.schedule_calls += 1
        return {e.id: e.start for e in self.events.values() if start <= e.start <= end}

    def fetch_odds(self, event_ids):
        self.fetched.append(sorted(event_ids))
        return [self.events[i] for i in event_ids]


class Recorder:
    def __init__(self):
        self.sent = []

    def send(self, bet):
        self.sent.append(bet)


def test_runner_window_dedupe_and_closing(tmp_path, now, settings):
    soon = make_event(now + timedelta(minutes=10), event_id="soon")
    far = make_event(now + timedelta(hours=3), event_id="far")
    imminent = make_event(now + timedelta(seconds=30), event_id="imminent")
    started = make_event(now - timedelta(minutes=5), event_id="started")
    source = FakeSource([soon, far, imminent, started])
    log, recorder = BetLog(tmp_path / "bet_log.csv"), Recorder()
    runner = Runner(source, settings, log, recorder)

    bets = runner.run_pass(now)
    # Only games inside the 20-minute window are fetched at all.
    assert source.fetched == [["imminent", "soon"]]
    # Inside the last 90 seconds nothing is alerted.
    assert [b.event_id for b in bets] == ["soon"]
    assert [b.event_id for b in recorder.sent] == ["soon"]
    assert log.rows[0]["closing_fair_odds"] != ""  # closing price tracked from the first pass

    # Same edge on the next pass: no second alert, schedule not re-read.
    assert runner.run_pass(now + timedelta(seconds=30)) == []
    assert len(recorder.sent) == 1 and source.schedule_calls == 1

    # The line moves; the closing price follows until the start.
    soon.markets[0].quotes["pinnacle"]["Jays"] = Quote(2.30)
    soon.markets[0].quotes["pinnacle"]["Yankees"] = Quote(1.70)
    runner.run_pass(now + timedelta(minutes=9))
    assert float(log.rows[0]["clv_pct"]) > 0

    # A restart does not re-alert on bets already in the log.
    runner2 = Runner(source, settings, BetLog(tmp_path / "bet_log.csv"), recorder)
    assert runner2.run_pass(now + timedelta(minutes=9, seconds=10)) == []

    # The schedule is re-read after the refresh interval.
    runner.run_pass(now + timedelta(minutes=settings.schedule_refresh_minutes + 1))
    assert source.schedule_calls == 3  # runner twice, runner2 once


def test_runner_respects_threshold(tmp_path, now, settings):
    source = FakeSource([make_event(now + timedelta(minutes=10))])
    runner = Runner(source, replace(settings, min_ev=0.05), BetLog(tmp_path / "l.csv"), Recorder())
    assert runner.run_pass(now) == []
