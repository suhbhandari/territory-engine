"""
Weekly digest: post the trigger list's top changes to a Slack channel.

Usage:
  python3 src/notify.py [--vertical <name>] [--confirm] [--triggers PATH]

Design:
  - Reads outputs/raw/triggers.csv (written by src/triggers.py) and, for links, the
    scored file. Which tiers and change types are posted, the line cap and the header
    text come from the `notify` block of the vertical's triggers.yaml; the wording of each
    change is the trigger list's own label, so nothing here is vertical-specific
  - One line per account: tier, name (linked to its website), city, and each change as
    "label: before → after". Accounts are in rank order. A header gives the two dates
    compared; a footer says how many accounts were left out by the cap
  - When nothing changed it still posts one line saying so, so a quiet week is not
    mistaken for a job that did not run
  - Dry run by default: prints the message and sends nothing. --confirm posts it to the
    Slack incoming webhook in .env as SLACK_WEBHOOK_URL
  - The message carries real account names: post it to a private channel only
"""

import argparse
import os
import sys
from pathlib import Path

import pandas as pd
import requests
import yaml
from dotenv import load_dotenv

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

from src.paths import RAW  # noqa: E402
from src.settings import DEFAULT_VERTICAL  # noqa: E402

load_dotenv(ROOT / ".env")

TRIGGERS_PATH = RAW / "triggers.csv"
SCORED_PATH = RAW / "accounts_scored.csv"
DEFAULTS = {"tiers": ["A", "B"], "changes": ["changed", "new account"], "max_lines": 15,
            "header": "Changes in the territory"}


class NotifyError(RuntimeError):
    pass


def settings(cfg: dict) -> dict:
    return {**DEFAULTS, **(cfg.get("notify") or {})}


def escape(text) -> str:
    """Slack treats &, < and > as markup."""
    return str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def build_message(triggers: pd.DataFrame, websites: dict, opts: dict) -> str:
    tiers = [str(t) for t in opts["tiers"]]
    keep = triggers[triggers["tier"].isin(tiers) & triggers["change"].isin(opts["changes"])]
    if opts.get("what"):
        keep = keep[(keep["change"] != "changed") | keep["what"].isin(opts["what"])]
    before = _latest(triggers["before_checked"])
    after = _latest(triggers["after_checked"])
    span = f"between {before} and {after}" if before and after else "since the last saved run"
    tier_text = ", ".join(tiers)

    if keep.empty:
        return f"*{escape(opts['header'])}*: no changes in tiers {tier_text} {span}."

    accounts = []
    for eid, rows in keep.groupby("entity_id", sort=False):
        first = rows.iloc[0]
        name = escape(first["name"])
        site = websites.get(eid, "")
        if site:
            url = site if site.startswith(("http://", "https://")) else "https://" + site
            name = f"<{url}|{name}>"
        city = f" ({escape(first['city'])})" if first["city"] else ""
        parts = []
        for r in rows.to_dict("records"):
            if r["change"] == "changed":
                parts.append(f"{escape(r['what'])}: {escape(r['before'])} → {escape(r['after'])}")
            else:
                parts.append(escape(r["change"]))
        accounts.append(f"• Tier {escape(first['tier'])}, {name}{city}: " + "; ".join(parts))

    shown = accounts[: int(opts["max_lines"])]
    lines = [f"*{escape(opts['header'])}*: {len(accounts)} account{'s' if len(accounts) != 1 else ''} "
             f"in tiers {tier_text} changed {span}.", ""] + shown
    left = len(accounts) - len(shown)
    lines += ["", f"{left} more not shown. Full list: outputs/raw/triggers.csv" if left else
              "Full list: outputs/raw/triggers.csv"]
    return "\n".join(lines)


def _latest(dates: pd.Series) -> str:
    values = sorted(d for d in dates.astype(str) if d)
    return values[-1] if values else ""


def post(webhook: str, text: str, session=None) -> None:
    resp = (session or requests).post(webhook, json={"text": text}, timeout=15)
    if resp.status_code != 200:
        raise NotifyError(f"Slack answered {resp.status_code}: {resp.text[:200]}")


def main(vertical: str, confirm: bool, triggers_path: Path, scored_path: Path = SCORED_PATH, session=None) -> str:
    if not triggers_path.exists():
        raise SystemExit(f"[notify] {triggers_path} not found: run make triggers first")
    cfg = yaml.safe_load(open(ROOT / "config" / "verticals" / vertical / "triggers.yaml"))
    triggers = pd.read_csv(triggers_path, dtype=str, keep_default_na=False)
    websites = {}
    if scored_path.exists():
        scored = pd.read_csv(scored_path, dtype=str, keep_default_na=False)
        if "website" in scored.columns:
            websites = dict(zip(scored["entity_id"], scored["website"]))
    text = build_message(triggers, websites, settings(cfg))

    if not confirm:
        print(text)
        print("\n[notify] dry run: nothing sent. Add CONFIRM=1 to post to Slack.")
        return text
    webhook = os.environ.get("SLACK_WEBHOOK_URL", "").strip()
    if not webhook:
        raise SystemExit("[notify] SLACK_WEBHOOK_URL is not set in .env: add a Slack incoming webhook for a private channel")
    post(webhook, text, session)
    print(f"[notify] posted {len(text.splitlines())} lines to Slack")
    return text


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--vertical", default=DEFAULT_VERTICAL)
    parser.add_argument("--confirm", action="store_true", help="Post to Slack; without it, print only")
    parser.add_argument("--triggers", type=Path, default=TRIGGERS_PATH)
    args = parser.parse_args()
    try:
        main(args.vertical, args.confirm, args.triggers)
    except NotifyError as exc:
        raise SystemExit(f"[notify] {exc}")
