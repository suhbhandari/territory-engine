import pandas as pd
import pytest

from src import notify
from src.settings import DEFAULT_VERTICAL

COLS = ["group_rank", "tier", "name", "city", "entity_id", "change", "what", "before", "after", "because",
        "before_checked", "after_checked"]


def triggers(rows):
    base = {"group_rank": "1", "tier": "A", "name": "Acme Co", "city": "Springfield", "entity_id": "1",
            "change": "changed", "what": "Tier", "before": "B", "after": "A", "because": "",
            "before_checked": "2026-11-26", "after_checked": "2026-12-03"}
    return pd.DataFrame([dict(base, **r) for r in rows], columns=COLS)


OPTS = notify.settings({"notify": {"header": "Weekly changes", "max_lines": 2}})


def test_one_line_per_account_with_link_and_changes():
    t = triggers([{}, {"what": "Payroll vendor on website", "before": "none seen", "after": "Bolt & Co"}])
    text = notify.build_message(t, {"1": "acme.example"}, OPTS)
    assert text.splitlines()[0] == "*Weekly changes*: 1 account in tiers A, B changed between 2026-11-26 and 2026-12-03."
    assert "• Tier A, <https://acme.example|Acme Co> (Springfield): Tier: B → A; " \
           "Payroll vendor on website: none seen → Bolt &amp; Co" in text


def test_tier_and_change_filters():
    t = triggers([{"entity_id": "1", "tier": "C"}, {"entity_id": "2", "tier": "B", "change": "gone"},
                  {"entity_id": "3", "tier": "B", "change": "new account", "name": "Newco"}])
    text = notify.build_message(t, {}, OPTS)
    assert "Newco" in text and "Acme" not in text and text.count("•") == 1


def test_label_filter_keeps_new_accounts():
    opts = dict(OPTS, what=["Tier"])
    t = triggers([{"entity_id": "1", "what": "Website responds"}, {"entity_id": "2", "change": "new account"}])
    assert notify.build_message(t, {}, opts).count("•") == 1


def test_line_cap_counts_what_was_left_out():
    t = triggers([{"entity_id": str(i), "name": f"N{i}"} for i in range(5)])
    text = notify.build_message(t, {}, OPTS)
    assert text.count("•") == 2 and "3 more not shown" in text


def test_quiet_week_still_says_so():
    text = notify.build_message(triggers([{"tier": "D"}]), {}, OPTS)
    assert text == "*Weekly changes*: no changes in tiers A, B between 2026-11-26 and 2026-12-03."


def test_dry_run_sends_nothing(tmp_path, monkeypatch, capsys):
    path = tmp_path / "triggers.csv"
    triggers([{}]).to_csv(path, index=False)

    class Boom:
        def post(self, *a, **k):
            raise AssertionError("dry run must not post")

    notify.main(DEFAULT_VERTICAL, False, path, tmp_path / "none.csv", session=Boom())
    assert "dry run: nothing sent" in capsys.readouterr().out


def test_missing_webhook_fails_plainly(tmp_path, monkeypatch):
    path = tmp_path / "triggers.csv"
    triggers([{}]).to_csv(path, index=False)
    monkeypatch.delenv("SLACK_WEBHOOK_URL", raising=False)
    with pytest.raises(SystemExit, match="SLACK_WEBHOOK_URL"):
        notify.main(DEFAULT_VERTICAL, True, path, tmp_path / "none.csv")


def test_missing_trigger_list_fails_plainly(tmp_path):
    with pytest.raises(SystemExit, match="make triggers"):
        notify.main(DEFAULT_VERTICAL, False, tmp_path / "triggers.csv")


class Resp:
    def __init__(self, status, text=""):
        self.status_code, self.text = status, text


def test_posts_and_reports_slack_errors(tmp_path, monkeypatch):
    path = tmp_path / "triggers.csv"
    triggers([{}]).to_csv(path, index=False)
    monkeypatch.setenv("SLACK_WEBHOOK_URL", "https://hooks.slack.test/x")
    sent = []

    class Ok:
        def post(self, url, json, timeout):
            sent.append((url, json["text"]))
            return Resp(200, "ok")

    notify.main(DEFAULT_VERTICAL, True, path, tmp_path / "none.csv", session=Ok())
    assert sent and sent[0][0] == "https://hooks.slack.test/x"

    class Bad:
        def post(self, *a, **k):
            return Resp(404, "no_service")

    with pytest.raises(notify.NotifyError, match="404"):
        notify.main(DEFAULT_VERTICAL, True, path, tmp_path / "none.csv", session=Bad())
