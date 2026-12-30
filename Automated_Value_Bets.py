"""Value-bet scanner.

    python Automated_Value_Bets.py            scan until stopped
    python Automated_Value_Bets.py --once     one pass, then exit
    python Automated_Value_Bets.py --report   closing-line value by EV bucket

Settings come from environment variables or a .env file; see .env.example.
"""
import argparse

from value_bets.betlog import BetLog
from value_bets.config import Settings, load_dotenv
from value_bets.notify import Notifier
from value_bets.runner import Runner
from value_bets.sources import get_source


def main() -> None:
    parser = argparse.ArgumentParser(description="Scan sportsbooks for +EV bets.")
    parser.add_argument("--once", action="store_true", help="run a single pass and exit")
    parser.add_argument("--report", action="store_true", help="print CLV by EV bucket and exit")
    parser.add_argument("--env-file", default=".env", help="path to a .env file (default: .env)")
    args = parser.parse_args()

    load_dotenv(args.env_file)
    try:
        settings = Settings.from_env()
        log = BetLog(settings.bet_log_path)
        if args.report:
            print(log.report())
            return
        source = get_source(settings.source)
    except (RuntimeError, ValueError) as exc:  # missing key, unknown source, old log format
        raise SystemExit(f"Setup problem: {exc}")

    runner = Runner(source, settings, log, Notifier(settings.timezone))
    if args.once:
        bets = runner.run_pass()
        print(f"{len(bets)} new value bet(s).")
        return
    try:
        runner.run_forever()
    except KeyboardInterrupt:
        print("\nStopped.")


if __name__ == "__main__":
    main()
