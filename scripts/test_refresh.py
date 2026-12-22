"""Regression tests for SARON source validation without network access."""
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


if __name__ == "__main__":
    unittest.main()
