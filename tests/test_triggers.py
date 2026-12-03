import pandas as pd

from src.triggers import band, compare

CFG = {"watch": [{"column": "tier", "label": "Tier"}, {"column": "status", "label": "Status"},
                 {"column": "roles", "label": "Roles", "bands": [1, 5, 20]}, {"column": "added_later", "label": "New"}],
       "ignore_values": ["unreachable"]}


def frame(rows):
    base = {"group_rank": "1", "tier": "A", "name": "N", "city": "C", "status": "ok", "roles": "",
            "pts_x": "10", "signals_fetched_at": "2026-10-09T00:00:00"}
    return pd.DataFrame([dict(base, **r) for r in rows])


def test_bands():
    assert [band(v, [1, 5, 20]) for v in ("", "0", "4", "5", "19", "20", "161")] == \
        ["", "under 1", "1-4", "5-19", "5-19", "20+", "20+"]


def test_changes_new_gone_and_ignored():
    prev = frame([{"entity_id": "1", "roles": "4"}, {"entity_id": "2", "status": "ok"}, {"entity_id": "3"}])
    cur = frame([{"entity_id": "1", "roles": "7", "tier": "B", "pts_x": "4", "added_later": "y"},
                 {"entity_id": "2", "status": "unreachable"},
                 {"entity_id": "4"}])
    out = compare(prev, cur, CFG)
    got = {(r["entity_id"], r["change"], r["what"], r["before"], r["after"], r["because"]) for r in out.to_dict("records")}
    assert got == {("1", "changed", "Tier", "A", "B", "x -6"), ("1", "changed", "Roles", "1-4", "5-19", ""),
                   ("4", "new account", "", "", "", ""), ("3", "gone", "", "", "", "")}


def test_small_moves_inside_a_band_are_not_triggers():
    prev, cur = frame([{"entity_id": "1", "roles": "161"}]), frame([{"entity_id": "1", "roles": "158"}])
    assert compare(prev, cur, CFG).empty


VENDOR_CFG = {"watch": [{"column": "vendor_payroll", "label": "Payroll vendor on website",
                         "require": {"column": "vendors_status", "in": ["detected", "none_found"]},
                         "blank": "none seen"}],
              "ignore_values": ["site_unreachable"]}


def test_vendor_change_is_one_trigger():
    prev = frame([{"entity_id": "1", "vendors_status": "detected", "vendor_payroll": "Acme"}])
    cur = frame([{"entity_id": "1", "vendors_status": "detected", "vendor_payroll": "Bolt Pay"}])
    out = compare(prev, cur, VENDOR_CFG)
    assert [(r["what"], r["before"], r["after"]) for r in out.to_dict("records")] == \
        [("Payroll vendor on website", "Acme", "Bolt Pay")]


def test_vendor_appearing_or_going_counts_but_a_failed_read_does_not():
    prev = frame([{"entity_id": "1", "vendors_status": "none_found", "vendor_payroll": ""},
                  {"entity_id": "2", "vendors_status": "detected", "vendor_payroll": "Acme"}])
    cur = frame([{"entity_id": "1", "vendors_status": "detected", "vendor_payroll": "Acme"},
                 {"entity_id": "2", "vendors_status": "site_unreachable", "vendor_payroll": ""}])
    out = compare(prev, cur, VENDOR_CFG)
    assert [(r["entity_id"], r["before"], r["after"]) for r in out.to_dict("records")] == [("1", "none seen", "Acme")]


def test_first_run_with_vendors_is_a_baseline_not_a_change():
    prev = frame([{"entity_id": "1"}])
    cur = frame([{"entity_id": "1", "vendors_status": "detected", "vendor_payroll": "Acme"}])
    assert compare(prev, cur, VENDOR_CFG).empty
