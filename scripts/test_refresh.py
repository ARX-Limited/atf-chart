"""Regression tests for SARON source validation without network access."""
import io
import json
import unittest
from datetime import date
from unittest.mock import patch

import refresh


def chart(dates, values):
    payload = json.dumps({"dates": dates, "series": [{"name": "SARON", "values": values}]})
    return "self.__next_f.push(" + json.dumps([1, payload], separators=(",", ":")) + ")"


class SaronSourceTests(unittest.TestCase):
    def load(self, official_rate, chart_rate, chart_recent=0.05):
        def fake_fetch(url):
            if "newyorkfed" in url:
                return b'{"refRates":[]}'
            if "data.snb.ch" in url:
                return json.dumps({"timeseries": [{
                    "metadata": {"key": "{H0}"},
                    "values": [{"date": "2026-11-13", "value": official_rate}],
                }]}).encode()
            if "/fixings/saron" in url:
                return (chart(["2026-11-13", "2026-11-16"], [chart_rate, chart_recent])
                        + "<table><tr><td>16 Nov 2026</td><td>0.05%</td></tr></table>").encode()
            if "/compounded-rates/saron" in url:
                return b"<html></html>"
            if url == refresh.EUR_URL:
                return b"<test/>"
            raise AssertionError(url)

        with patch.object(refresh, "fetch", side_effect=fake_fetch):
            return refresh.load_sources("2026-11-01")[1]

    def test_validated_history_bridges_short_table(self):
        self.assertEqual(self.load(0.04, 0.04), {
            date(2026, 11, 13): 0.04, date(2026, 11, 16): 0.05,
        })

    def test_rejects_disagreement_with_official_history(self):
        with self.assertRaisesRegex(ValueError, "SARON source mismatch"):
            self.load(0.04, 0.03)

    def test_rejects_disagreement_with_visible_table(self):
        with self.assertRaisesRegex(ValueError, "SARON chart/table mismatch"):
            self.load(0.04, 0.04, chart_recent=0.06)

    def test_rejects_unknown_chart_shape(self):
        with self.assertRaises(ValueError):
            refresh.saron_chart_closes("<html></html>")
        with self.assertRaises(ValueError):
            refresh.saron_chart_closes(chart(["2026-11-13"], []))


class RateReaderTests(unittest.TestCase):
    def ask(self, rows):
        answer = io.BytesIO(json.dumps({"rates": [{"series": s, "day": d, "value": v} for s, d, v in rows]}).encode())
        with patch.dict("os.environ", {"RATES_URL": "https://rates/", "RATES_KEY": "k"}), \
                patch.object(refresh, "urlopen", return_value=answer) as opened:
            result = refresh.load_sources("2026-11-01")
        self.assertNotIn("SHIBOR", opened.call_args.args[0].full_url)
        return result

    def test_same_shape_and_only_complete_euribor_days(self):
        day, other = "2026-11-13", "2026-11-16"
        rows = [("SOFR.INDEX", day, 1.25), ("SARON.ON", day, 0.04), ("EURIBOR.1M", other, 2)]
        rows += [(f"EURIBOR.{t}M", day, t) for t in refresh.TENORS]
        self.assertEqual(self.ask(rows), ({date(2026, 11, 13): 1.25}, {date(2026, 11, 13): 0.04}, {date(2026, 11, 13): [1, 3, 6, 12]}))

    def test_a_missing_series_stops_the_refresh(self):
        with self.assertRaisesRegex(ValueError, "SARON.ON"):
            self.ask([("SOFR.INDEX", "2026-11-13", 1.25)])


if __name__ == "__main__":
    unittest.main()
