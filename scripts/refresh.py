"""Append complete matched-tenor observations without replacing the chart UI."""
import calendar
import json
import math
import os
import re
from bisect import bisect_right
from datetime import date, datetime, timedelta
from html.parser import HTMLParser
from pathlib import Path
from urllib.request import Request, urlopen
from xml.etree import ElementTree

TENORS = (1, 3, 6, 12)
EUR_URL = ("https://reports.suomenpankki.fi/WebForms/ReportViewerPage.aspx?"
           "output=xml&report=%2Ftilastot%2Fmarkkina-_ja_hallinnolliset_korot%2Feuribor_korot_xml_short_en")


def fetch(url):
    with urlopen(Request(url, headers={"User-Agent": "Mozilla/5.0 (ARX ATF benchmark update)"}), timeout=60) as response:
        return response.read()


class TableRows(HTMLParser):
    def __init__(self):
        super().__init__()
        self.rows = []
        self.row = []
        self.cell = None

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self.row = []
        elif tag in ("th", "td"):
            self.cell = []

    def handle_data(self, text):
        if self.cell is not None:
            self.cell.append(text)

    def handle_endtag(self, tag):
        if tag in ("th", "td") and self.cell is not None:
            self.row.append("".join(self.cell).strip())
            self.cell = None
        elif tag == "tr" and self.row:
            self.rows.append(self.row)


def saron_chart_closes(html):
    """Read the longer history rendered by the public overnight chart."""
    chunks = re.findall(
        r'self\.__next_f\.push\(\[1,("(?:[^"\\]|\\.)*")\]\)', html
    )
    payload = "".join(json.loads(chunk) for chunk in chunks)
    decoder = json.JSONDecoder()
    candidates = []
    for match in re.finditer(r'\{"dates":', payload):
        try:
            chart, _ = decoder.raw_decode(payload, match.start())
        except ValueError:
            continue
        series = chart.get("series")
        if (isinstance(series, list) and len(series) == 1
                and isinstance(series[0], dict) and series[0].get("name") == "SARON"):
            candidates.append((chart["dates"], series[0].get("values")))
    if len(candidates) != 1:
        raise ValueError("Expected exactly one public SARON fixing chart")
    dates, values = candidates[0]
    if not (isinstance(dates, list) and isinstance(values, list) and dates
            and len(dates) == len(values)):
        raise ValueError("Invalid SARON chart lengths")
    days = [date.fromisoformat(raw) for raw in dates]
    if days != sorted(set(days)) or any(
        type(rate) not in (float, int) or not math.isfinite(rate) or abs(rate) >= 100
        for rate in values
    ):
        raise ValueError("Invalid SARON chart dates or rates")
    return dict(zip(days, values))


def from_rate_reader(since, url, key):
    """The same three series from RateReader, ARX's only collector of rates, which makes the checks below."""
    names = ["SOFR.INDEX", "SARON.ON", *(f"EURIBOR.{t}M" for t in TENORS)]
    # Never SHIBOR: this repository is public.
    request = Request(f"{url.rstrip('/')}/rates/series?name={','.join(names)}&from={since}&to={date.today()}", headers={"X-Api-Key": key})
    with urlopen(request, timeout=60) as response:
        rows = json.load(response)["rates"]
    series = {name: {} for name in names}
    for row in rows:
        series[row["series"]][date.fromisoformat(row["day"])] = float(row["value"])
    missing = [name for name, days in series.items() if not days]
    if missing:
        raise ValueError(f"RateReader has no {', '.join(missing)}")
    tenors = [series[f"EURIBOR.{t}M"] for t in TENORS]
    eur = {day: [tenor[day] for tenor in tenors] for day in set.intersection(*map(set, tenors))}
    return series["SOFR.INDEX"], series["SARON.ON"], eur


def load_sources(since):
    if os.environ.get("RATES_URL") and os.environ.get("RATES_KEY"):
        return from_rate_reader(since, os.environ["RATES_URL"], os.environ["RATES_KEY"])
    usd_json = json.loads(fetch("https://markets.newyorkfed.org/api/rates/secured/sofrai/search.json?startDate=" + since))
    usd = {date.fromisoformat(r["effectiveDate"]): float(r["index"]) for r in usd_json["refRates"]}
    swiss = json.loads(fetch("https://data.snb.ch/api/cube/zirepo/data/json/en?fromDate=" + since))
    history = next(s["values"] for s in swiss["timeseries"] if s["metadata"]["key"].endswith("{H0}"))
    chf = {date.fromisoformat(r["date"]): float(r["value"]) for r in history if r["value"] is not None}
    # Prefer the dedicated overnight table (15 publication days).
    # The compounded page only exposes ten days.
    closes = {}
    overnight_html = None
    for url, width in (
        ("https://www.bluegamma.io/fixings/saron", 2),
        ("https://www.bluegamma.io/compounded-rates/saron", 6),
    ):
        table = TableRows()
        html = fetch(url).decode()
        if width == 2:
            overnight_html = html
        table.feed(html)
        for cells in table.rows:
            if len(cells) != width:
                continue
            if not re.fullmatch(r"\d{1,2} [A-Z][a-z]{2} \d{4}", cells[0]):
                continue
            day = datetime.strptime(cells[0], "%d %b %Y").date()
            raw = "".join(cells[1].split()).replace("−", "-")
            if not raw.endswith("%"):
                raise ValueError(f"Missing SARON percent unit on {day}")
            rate = float(raw[:-1])
            if not math.isfinite(rate) or abs(rate) >= 100:
                raise ValueError(f"Invalid SARON close on {day}")
            if day in closes and abs(closes[day] - rate) > 0.00001:
                raise ValueError(f"Conflicting BlueGamma SARON close on {day}")
            closes[day] = rate
        overlap = sorted(chf.keys() & closes.keys())
        if overlap:
            break
    if not overlap and overnight_html is not None:
        historical = saron_chart_closes(overnight_html)
        table_overlap = historical.keys() & closes.keys()
        if not table_overlap:
            raise ValueError("Public SARON chart does not overlap the recent table")
        for day in table_overlap:
            if abs(historical[day] - closes[day]) > 0.00001:
                raise ValueError(f"SARON chart/table mismatch on {day}")
        closes = {**historical, **closes}
        overlap = sorted(chf.keys() & closes.keys())
    print("SARON official range:", min(chf, default=None), max(chf, default=None),
          "recent range:", min(closes, default=None), max(closes, default=None),
          "overlap:", len(overlap))
    if not overlap:
        raise ValueError("Recent SARON closes do not overlap the official history")
    # Allow at most one last-place rounding difference (rates in percent).
    for day in overlap:
        if not math.isfinite(chf[day]) or abs(chf[day] - closes[day]) > 0.00001:
            raise ValueError(f"SARON source mismatch on {day}: {chf[day]} vs {closes[day]}")
    official_last = max(chf)
    for day, rate in sorted(closes.items()):
        if day > official_last:
            chf[day] = rate
    eur = {}
    for period in ElementTree.fromstring(fetch(EUR_URL)).findall(".//{*}period"):
        entries = {r.get("name"): r.find("{*}intr").get("value") for r in period.findall(".//{*}rate")}
        values = [entries.get(f"{t} month (act/360)") for t in TENORS]
        if all(values):
            eur[date.fromisoformat(period.get("value"))] = list(map(float, values))
    return usd, chf, eur


def new_rows(usd, chf, eur, last):
    chf_index = {}
    level = 1
    previous = None
    for day, rate in sorted(chf.items()):
        if previous:
            days = (day - previous).days
            if days > 7:
                raise ValueError(f"Gap in SARON before {day}")
            level *= 1 + chf[previous] * days / 36000
        chf_index[day] = level
        previous = day
    joint = sorted(usd.keys() & chf.keys())
    for day in sorted(set(joint) & eur.keys()):
        if day <= last or (day.month, day.day) in {(1, 1), (5, 1), (12, 25), (12, 26)}:
            continue
        row = [day.isoformat()]
        for tenor, euro in zip(TENORS, eur[day]):
            year, month = divmod(day.year * 12 + day.month - 1 - tenor, 12)
            target = date(year, month + 1, min(day.day, calendar.monthrange(year, month + 1)[1]))
            start = joint[bisect_right(joint, target) - 1]
            if not 0 <= (target - start).days <= 6:
                raise ValueError(f"Missing start date for {day} {tenor}M")
            days = (day - start).days
            scale = 36000 / days
            rates = [(usd[day] / usd[start] - 1) * scale, euro, (chf_index[day] / chf_index[start] - 1) * scale]
            if not all(math.isfinite(v) and abs(v) < 100 for v in rates):
                raise ValueError(f"Invalid rates on {day}")
            row.extend([*(round(v * 1e6) for v in rates), days])
        yield row


def main():
    page = Path(__file__).resolve().parents[1] / "index.html"
    html = page.read_text()
    match = re.search(r"const observations=(\[.*?\]);", html)
    rows = json.loads(match[1])
    last = date.fromisoformat(rows[-1][0])
    usd, chf, eur = load_sources((last - timedelta(days=380)).isoformat())
    print("Latest dates:", max(usd), max(chf), max(eur))
    additions = list(new_rows(usd, chf, eur, last))
    if additions:
        encoded = json.dumps(additions, separators=(",", ":"))
        page.write_text(html[:match.end(1)-1] + "," + encoded[1:] + html[match.end(1):])
    print(f"Added {len(additions)} observations. Latest: {(rows + additions)[-1][0]}")


if __name__ == "__main__":
    main()

