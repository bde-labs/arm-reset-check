import io
import json
import os
import unittest
from typing import Any, Dict, List, Optional, Tuple

from arm_reset_check.calc import Bounds, clamp
from arm_reset_check.checks import check_change
from arm_reset_check.cli import main
from arm_reset_check.load import parse_document
from arm_reset_check.model import D, ChangeResult, Finding, InputError

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SAMPLES = os.path.join(ROOT, "samples")
NL = chr(10)
EARLY = {"2010-01-01": "3.91000"}


def change(day: str = "2031-03-01", due: str = "2031-04-01", **kw: Any) -> Dict[str, Any]:
    row: Dict[str, Any] = {
        "change_date": day, "first_adjusted_payment_due": due, "balance_at_change": "373348.92", "remaining_months": 300,
        "prior_rate": "6.25", "prior_payment": "2300.00",
    }
    row.update(kw)
    return row


def loan(changes: Optional[List[Dict[str, Any]]] = None, **kw: Any) -> Dict[str, Any]:
    row: Dict[str, Any] = {
        "id": "L-1", "consummation_date": "2026-03-02", "origination_date": "2026-03-02", "term_months": 360, "plan": "4927",
        "initial_rate": "6.25", "margin": "2.75", "tie_rule": "down",
    }
    row.update(kw)
    row["changes"] = changes if changes is not None else [change()]
    return row


def payload(item: Dict[str, Any], table: Optional[Dict[str, str]] = None) -> bytes:
    return json.dumps({"index_table": table or EARLY, "loans": [item]}).encode("utf-8")


def check(item: Dict[str, Any], table: Optional[Dict[str, str]] = None, number: int = 0) -> ChangeResult:
    document = parse_document(payload(item, table))
    return check_change("t.json", document.index, document.loans[0], number)


def with_index(value: str, **kw: Any) -> ChangeResult:
    return check(loan(**kw), {"2010-01-01": value})


def fig(result: ChangeResult, name: str) -> str:
    return dict(result.figures)[name]


def of(result: ChangeResult, check_id: str, severity: str) -> List[Finding]:
    return [f for f in result.findings if f.check == check_id and f.severity == severity]


def rate_of(index: str, **kw: Any) -> str:
    return fig(with_index(index, **kw), "rate")


def second(index: str, prior: str, **kw: Any) -> ChangeResult:
    rows = [change(), change("2031-09-01", "2031-10-01", prior_rate=prior, prior_payment="2550.12", balance_at_change="370374.59", remaining_months=294)]
    return check(loan(rows, **kw), {"2010-01-01": "3.91000", "2031-07-17": index}, 1)


def notice_errors(result: ChangeResult) -> List[Finding]:
    return of(result, "notice-timing", "error")


def notices(due_day: Tuple[str, str], d: Optional[str], c: Optional[str], **kw: Any) -> ChangeResult:
    block: Dict[str, str] = {}
    if d:
        block["d_sent"] = d
    if c:
        block["c_sent"] = c
    return check(loan([change(due_day[0], due_day[1], notices=block)], **kw))


def run(data: bytes, *flags: str) -> Tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    code = main(list(flags) + ["t.json"], out, err, lambda path: data)
    return code, out.getvalue(), err.getvalue()


def sample(name: str) -> bytes:
    with open(os.path.join(SAMPLES, name), "rb") as handle:
        return handle.read()


class RoundingTests(unittest.TestCase):
    def test_round_to_eighth(self) -> None:
        result = with_index("3.92601", changes=[change(stated={"rate": "6.67601"})])
        self.assertEqual(fig(result, "rate"), "6.625")
        found = of(result, "rate-calc", "error")
        self.assertEqual(len(found), 1)
        self.assertIn("margin plus index not rounded to the nearest 1/8 (CFPB Supervisory Highlights Issue 30)", found[0].message)

    def test_tie_down(self) -> None:
        result = with_index("3.93750")
        self.assertEqual(fig(result, "rate"), "6.625")
        found = of(result, "rate-calc", "warning")
        self.assertEqual(len(found), 1)
        self.assertIn("note is silent on ties", found[0].message)

    def test_tie_up(self) -> None:
        result = with_index("3.93750", tie_rule="up")
        self.assertEqual(fig(result, "rate"), "6.750")
        self.assertEqual(len(of(result, "rate-calc", "warning")), 1)

    def test_negative_index_is_zero(self) -> None:
        result = with_index("-0.05000", initial_rate="2.75")
        self.assertEqual((fig(result, "index"), fig(result, "rate")), ("0.000", "2.750"))


class LookbackTests(unittest.TestCase):
    TABLE = {"2031-01-14": "3.91000", "2031-01-16": "3.99000"}

    def test_latest_entry_on_or_before_lookback(self) -> None:
        result = check(loan(), self.TABLE)
        self.assertEqual((fig(result, "index_date"), fig(result, "index"), fig(result, "rate")), ("2031-01-14", "3.910", "6.625"))
        self.assertEqual([f for f in result.findings if f.severity != "info"], [])

    def test_stated_index_date_after_lookback(self) -> None:
        result = check(loan([change(stated={"index_date": "2031-01-16", "rate": "6.75"})]), self.TABLE)
        found = of(result, "index-lookback", "error")
        self.assertEqual(len(found), 1)
        self.assertIn("index from after the lookback date", found[0].message)
        self.assertEqual(len(of(result, "rate-calc", "error")), 1)

    def test_missing_entry_exits_2(self) -> None:
        code, out, err = run(payload(loan(), {"2031-01-16": "3.99000"}))
        self.assertEqual(code, 2)
        self.assertIn("no index_table entry on or before 2031-01-15", err)


class BoundsTests(unittest.TestCase):
    def test_plan_4927_bounds_pass(self) -> None:
        stated = {"first_min": "4.25", "first_max": "8.25", "life_min": "2.75", "life_max": "11.25"}
        self.assertEqual(of(with_index("3.91000", stated_bounds=stated), "rate-calc", "error"), [])

    def test_first_change_cap(self) -> None:
        self.assertEqual(rate_of("9.00000"), "8.250")

    def test_first_change_floor(self) -> None:
        self.assertEqual(rate_of("0.00000"), "4.250")

    def test_initial_below_margin_floor(self) -> None:
        stated = {"first_min": "2.75", "life_max": "9.50", "life_min": "2.75"}
        result = with_index("0.00000", initial_rate="4.50", stated_bounds=stated)
        self.assertEqual(of(result, "rate-calc", "error"), [])
        self.assertEqual(fig(result, "rate"), "2.750")

    def test_stated_first_min_wrong(self) -> None:
        result = with_index("3.91000", initial_rate="4.50", stated_bounds={"first_min": "2.50"})
        found = of(result, "rate-calc", "error")
        self.assertEqual(len(found), 1)
        self.assertIn("first_min", found[0].message)

    def test_plan_4928_bounds(self) -> None:
        stated = {"first_min": "2.75", "first_max": "11.00", "life_min": "2.75", "life_max": "11.00"}
        result = with_index("9.00000", plan="4928", initial_rate="6.00", stated_bounds=stated)
        self.assertEqual(of(result, "rate-calc", "error"), [])
        self.assertEqual(fig(result, "rate"), "11.000")

    def test_later_change_down_limit(self) -> None:
        self.assertEqual(fig(second("1.00000", "6.625"), "rate"), "5.625")

    def test_later_change_up_limit(self) -> None:
        self.assertEqual(fig(second("5.50000", "6.625"), "rate"), "7.625")

    def test_lifetime_cap(self) -> None:
        self.assertEqual(fig(second("9.00000", "11.00"), "rate"), "11.250")

    def test_margin_floor(self) -> None:
        item = loan([change(prior_rate="3.50", stated={"rate": "2.75"})], margin="2.80", initial_rate="3.50")
        result = check(item, {"2010-01-01": "0.00000"})
        self.assertEqual(fig(result, "rate"), "2.800")
        found = of(result, "rate-calc", "error")
        self.assertEqual(len(found), 1)
        self.assertIn("margin floor skipped", found[0].message)

    def test_cap_skipped_message(self) -> None:
        result = with_index("3.91000", initial_rate="4.50", changes=[change(stated={"rate": "6.625"})])
        found = of(result, "rate-calc", "error")
        self.assertEqual(len(found), 1)
        self.assertIn("first-change cap skipped", found[0].message)

    def test_custom_first_cap_exceeds_lifetime_cap(self) -> None:
        common = dict(plan="custom", initial_rate="6.25", margin="2.75", first_cap="5", periodic_cap="1", lifetime_cap="2")
        result = with_index("9.00000", stated_bounds={"first_max": "8.25", "life_max": "8.25"}, **common)
        self.assertEqual(of(result, "rate-calc", "error"), [])
        self.assertEqual(fig(result, "rate"), "8.250")
        bad = with_index("9.00000", stated_bounds={"first_max": "11.25"}, **common)
        found = of(bad, "rate-calc", "error")
        self.assertEqual(len(found), 1)
        self.assertIn("stated_bounds.first_max 11.250 differs from derived 8.250", found[0].message)


class PaymentTests(unittest.TestCase):
    def pay(self, index: str) -> str:
        return fig(with_index(index), "payment")

    def test_payment_6_625(self) -> None:
        self.assertEqual(self.pay("3.87500"), "2550.12")

    def test_payment_8_25(self) -> None:
        self.assertEqual(self.pay("5.50000"), "2943.67")

    def test_payment_4_25(self) -> None:
        self.assertEqual(self.pay("1.50000"), "2022.57")

    def test_payment_6_75(self) -> None:
        self.assertEqual(self.pay("4.00000"), "2579.51")

    def test_unrounded_rate_payment(self) -> None:
        result = with_index("3.92601", changes=[change(stated={"payment": "2562.09"})])
        found = of(result, "payment-recast", "error")
        self.assertEqual(len(found), 1)
        self.assertIn("computed at the unrounded rate", found[0].message)

    def test_one_cent_tolerance(self) -> None:
        result = with_index("3.87500", changes=[change(stated={"payment": "2550.13"})])
        self.assertEqual(of(result, "payment-recast", "error"), [])

    def test_payment_294_months(self) -> None:
        self.assertEqual(fig(second("1.00000", "6.625"), "payment"), "2323.71")

    def test_first_due_equal_to_change_date(self) -> None:
        result = with_index("3.91000", changes=[change("2031-03-01", "2031-03-01")])
        found = of(result, "payment-recast", "error")
        self.assertEqual(len(found), 1)
        self.assertIn("first payment date after", found[0].message)


class NoticeTests(unittest.TestCase):
    FIRST = ("2031-03-01", "2031-04-01")

    def d_errors(self, sent: str) -> int:
        return len([f for f in notice_errors(notices(self.FIRST, sent, "2030-12-15")) if "20(d)" in f.message])

    def c_errors(self, sent: str) -> int:
        return len([f for f in notice_errors(notices(self.FIRST, "2030-08-20", sent)) if "20(c)" in f.message])

    def test_20d_window(self) -> None:
        self.assertEqual([self.d_errors(s) for s in ("2030-08-04", "2030-09-03", "2030-08-03", "2030-09-04")], [0, 0, 1, 1])

    def test_20c_window_first_change(self) -> None:
        self.assertEqual([self.c_errors(s) for s in ("2030-12-02", "2031-01-31", "2030-12-01", "2031-02-01")], [0, 0, 1, 1])

    def test_20c_window_second_change(self) -> None:
        rows = [change(notices={"d_sent": "2030-08-20", "c_sent": "2030-12-15"}),
                change("2031-09-01", "2031-10-01", prior_rate="6.625", prior_payment="2600.00", balance_at_change="370374.59", remaining_months=294)]
        counts = []
        for sent in ("2031-06-03", "2031-08-02", "2031-06-02", "2031-08-03"):
            rows[1]["notices"] = {"c_sent": sent}
            counts.append(len(notice_errors(check(loan(rows), None, 1))))
        self.assertEqual(counts, [0, 0, 1, 1])

    def test_missing_c_notice(self) -> None:
        found = notice_errors(notices(self.FIRST, "2030-08-20", None))
        self.assertEqual(len(found), 1)
        self.assertIn("required 20(c) notice is missing", found[0].message)

    def test_notices_omitted_prints_windows(self) -> None:
        result = check(loan())
        self.assertEqual(result.findings[0].severity, "info")
        text = " ".join(f.message for f in result.findings)
        self.assertIn("2030-08-04 to 2030-09-03", text)
        self.assertIn("2030-12-02 to 2031-01-31", text)

    def monthly(self, sent: str) -> int:
        item = loan([change("2027-04-15", "2027-05-01", notices={"d_sent": "2026-09-20", "c_sent": sent})],
                    consummation_date="2025-01-10", origination_date="2025-01-10", adjustment_interval_months=1)
        return len(notice_errors(check(item)))

    def test_monthly_arm_window(self) -> None:
        self.assertEqual([self.monthly(s) for s in ("2027-01-01", "2027-04-06", "2026-12-31", "2027-04-07")], [0, 0, 1, 1])

    def test_two_month_interval_warning(self) -> None:
        item = loan([change(notices={"d_sent": "2030-08-20", "c_sent": "2031-02-15"})], adjustment_interval_months=2)
        self.assertEqual(notice_errors(check(item)), [])
        late = loan([change(notices={"d_sent": "2030-08-20", "c_sent": "2031-03-08"})], adjustment_interval_months=2)
        self.assertEqual(len(notice_errors(check(late))), 1)
        found = of(check(item), "notice-timing", "warning")
        self.assertEqual(len(found), 1)
        self.assertIn("declared convention", found[0].message)

    def pre2015(self, sent: str, **kw: Any) -> int:
        item = loan([change("2019-06-01", "2019-07-01", notices={"d_sent": "2018-11-20", "c_sent": sent})],
                    consummation_date="2014-06-01", origination_date="2014-06-01", **kw)
        return len(notice_errors(check(item)))

    def test_pre_2015_lookback_30_window(self) -> None:
        self.assertEqual([self.pre2015(s, lookback_days=30) for s in ("2019-03-03", "2019-06-06", "2019-03-02", "2019-06-07")], [0, 0, 1, 1])

    def test_pre_2015_lookback_45_window(self) -> None:
        self.assertEqual([self.pre2015(s) for s in ("2019-03-03", "2019-05-02", "2019-03-02", "2019-05-03")], [0, 0, 1, 1])

    def test_post_2015_lookback_30_info(self) -> None:
        item = loan([change("2020-06-01", "2020-07-01", notices={"d_sent": "2019-11-20", "c_sent": "2020-05-02"})],
                    consummation_date="2015-01-10", origination_date="2015-01-10", lookback_days=30)
        result = check(item)
        self.assertEqual(notice_errors(result), [])
        found = of(result, "notice-timing", "info")
        self.assertEqual(len([f for f in found if "60-day minimum" in f.message]), 1)
        late = loan([change("2020-06-01", "2020-07-01", notices={"d_sent": "2019-11-20", "c_sent": "2020-05-03"})],
                    consummation_date="2015-01-10", origination_date="2015-01-10", lookback_days=30)
        self.assertEqual(len(notice_errors(check(late))), 1)

    def test_term_12_has_no_notices(self) -> None:
        result = check(loan([change("2026-09-01", "2026-10-01", remaining_months=6)], term_months=12))
        self.assertEqual(notice_errors(result), [])
        found = of(result, "notice-timing", "info")
        self.assertEqual(len(found), 1)
        self.assertIn("12 months or less", found[0].message)

    def early(self, d: Optional[str], c: Optional[str], **kw: Any) -> ChangeResult:
        block: Dict[str, str] = {}
        if d:
            block["d_sent"] = d
        if c:
            block["c_sent"] = c
        return check(loan([change("2026-06-01", "2026-07-01", notices=block)], consummation_date="2026-01-15", origination_date="2026-01-15", **kw))

    def test_early_first_change_20d_at_consummation(self) -> None:
        self.assertEqual(notice_errors(self.early("2026-01-15", None)), [])
        found = notice_errors(self.early("2026-01-16", None))
        self.assertEqual(len(found), 1)
        self.assertIn("2026-01-15", found[0].message)

    def test_early_20c_not_required(self) -> None:
        result = self.early("2026-01-15", None)
        self.assertEqual(notice_errors(result), [])
        self.assertEqual(len([f for f in of(result, "notice-timing", "info") if "no 20(c) notice is required" in f.message]), 1)

    def test_early_20c_required_with_estimate(self) -> None:
        counts = [len(notice_errors(self.early("2026-01-15", s, rdz_d_estimate=True))) for s in ("2026-03-03", "2026-05-02", "2026-03-02", "2026-05-03", None)]
        self.assertEqual(counts, [0, 0, 1, 1, 1])

    def test_unchanged_payment_is_info(self) -> None:
        item = loan([change(prior_payment="2550.12", notices={"d_sent": "2030-08-20"})])
        result = check(item, {"2010-01-01": "3.87500"})
        self.assertEqual(notice_errors(result), [])
        self.assertEqual(len([f for f in of(result, "notice-timing", "info") if "payment did not change" in f.message]), 1)


class InputTests(unittest.TestCase):
    def bad(self, data: bytes) -> str:
        code, out, err = run(data)
        self.assertEqual((code, out), (2, ""))
        return err

    def test_invalid_json(self) -> None:
        self.assertIn("t.json", self.bad(b"{not json"))

    def test_missing_margin(self) -> None:
        item = loan()
        del item["margin"]
        self.assertIn("margin", self.bad(payload(item)))

    def test_plan_9999(self) -> None:
        self.assertIn("plan", self.bad(payload(loan(plan="9999"))))

    def test_bad_date(self) -> None:
        self.assertIn("change_date", self.bad(payload(loan([change("2031-02-30")]))))

    def test_negative_balance(self) -> None:
        self.assertIn("balance_at_change", self.bad(payload(loan([change(balance_at_change="-1.00")]))))

    def test_unknown_key(self) -> None:
        self.assertIn("surprise", self.bad(payload(loan(surprise=1))))

    def test_changes_out_of_order(self) -> None:
        rows = [change("2031-09-01", "2031-10-01"), change()]
        self.assertIn("order", self.bad(payload(loan(rows))))

    def test_contradictory_first_change_bounds_rejected(self) -> None:
        err = self.bad(payload(loan(initial_rate="0.5", margin="2.75"), {"2010-01-01": "0.00000"}))
        self.assertIn("contradictory rate bounds", err)
        self.assertIn("margin floor 2.750 exceeds first-change cap 2.500", err)

    def test_contradictory_lifetime_and_periodic_bounds_rejected(self) -> None:
        custom = loan(plan="custom", initial_rate="1.0", margin="4.0", first_cap="5", periodic_cap="1", lifetime_cap="2")
        err = self.bad(payload(custom, {"2010-01-01": "0.00000"}))
        self.assertIn("margin floor 4.000 exceeds lifetime cap 3.000", err)
        later = loan([
            change(),
            change("2031-09-01", "2031-10-01", prior_rate="1.5", prior_payment="2550.12", balance_at_change="370374.59", remaining_months=294),
        ], initial_rate="1.5", margin="2.75")
        err_later = self.bad(payload(later, {"2010-01-01": "0.00000"}))
        self.assertIn("margin floor 2.750 exceeds periodic cap 2.500", err_later)
        high_prior = loan([
            change(),
            change("2031-09-01", "2031-10-01", prior_rate="12.5", prior_payment="2550.12", balance_at_change="370374.59", remaining_months=294),
        ], initial_rate="5.0", margin="2.75")
        err_high = self.bad(payload(high_prior, {"2010-01-01": "0.00000"}))
        self.assertIn("periodic cap 11.500 exceeds lifetime cap 10.000", err_high)
        with self.assertRaises(InputError):
            clamp(D("2.0"), Bounds(D("2.75"), "margin floor", D("2.5"), "first-change cap"))

    def test_equal_rate_bounds_allowed(self) -> None:
        result = with_index("0.00000", initial_rate="0.75", margin="2.75")
        self.assertEqual(fig(result, "rate"), "2.750")

    def test_no_files_is_usage_error(self) -> None:
        out, err = io.StringIO(), io.StringIO()
        self.assertEqual(main([], out, err), 2)
        self.assertIn("FILE", err.getvalue())


class SampleTests(unittest.TestCase):
    def test_valid_sample_exits_0(self) -> None:
        code, out, err = run(sample("valid.json"))
        self.assertEqual((code, err), (0, ""))
        self.assertIn("files: 1, changes: 5, errors: 0, warnings: 0", out)
        self.assertIn("A-1:2031-09-01 summary: index_date=2031-07-17 index=1.000 rate=5.625 payment=2323.71", out)

    def test_fail_sample_exits_1(self) -> None:
        code, out, err = run(sample("fail.json"))
        self.assertEqual((code, err), (1, ""))
        self.assertIn("errors: 11", out)
        for key in ("F-1", "F-2", "F-3", "F-4", "F-5", "F-6"):
            self.assertIn(":" + key + ":", out)
        for check_id in ("index-lookback error", "rate-calc error", "payment-recast error", "notice-timing error"):
            self.assertIn(check_id, out)

    def test_json_output(self) -> None:
        code, out, err = run(sample("fail.json"), "--json")
        data = json.loads(out)
        self.assertEqual(code, 1)
        self.assertEqual(sorted(data), ["changes", "findings", "summary"])
        self.assertEqual(len(data["changes"]), 6)
        self.assertEqual(data["findings"][0]["check"], "rate-calc")


if __name__ == "__main__":
    unittest.main()
