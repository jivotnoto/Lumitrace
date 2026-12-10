from html.parser import HTMLParser
from pathlib import Path
import unittest


class DashboardLayout(HTMLParser):
    def __init__(self):
        super().__init__()
        self.stack = []
        self.elements = {}
        self.duplicate_ids = set()

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        element_id = attributes.get("id")
        if element_id:
            if element_id in self.elements:
                self.duplicate_ids.add(element_id)
            self.elements[element_id] = {
                "tag": tag,
                "attrs": attributes,
                "ancestors": tuple(self.stack),
            }
        if tag not in {"input", "img", "link", "meta", "br", "hr", "source"}:
            self.stack.append((tag, element_id))

    def handle_endtag(self, tag):
        for index in range(len(self.stack) - 1, -1, -1):
            if self.stack[index][0] == tag:
                del self.stack[index:]
                break


class DashboardLayoutTests(unittest.TestCase):
    def test_statistics_default_day_and_separate_battery_navigation(self):
        root = Path(__file__).parents[1] / "axpert_platform/backend/static"
        statistics = (root / "statistics.html").read_text(encoding="utf-8")
        self.assertIn('<option value="1" selected>1 day</option>', statistics)
        self.assertNotIn('<option value="30" selected>', statistics)
        self.assertNotIn('id="battery-history-title"', statistics)
        self.assertNotIn('src="/static/battery-statistics.js', statistics)
        self.assertIn('id="statistics-save-defaults"', statistics)
        self.assertIn('id="statistics-reset-defaults"', statistics)
        for filename in ("index.html", "statistics.html", "admin.html", "bms.html", "audit.html"):
            self.assertIn('href="/battery-history"', (root / filename).read_text(encoding="utf-8"))
        battery = (root / "battery-history.html").read_text(encoding="utf-8")
        parser = DashboardLayout()
        parser.feed(battery)
        self.assertFalse(parser.duplicate_ids)
        for element_id in ("battery-history-title", "battery-window-form", "battery-day-form", "battery-day-export"):
            self.assertIn(element_id, parser.elements)

    def test_schedule_controls_and_weather_fields_remain_in_one_form(self):
        parser = DashboardLayout()
        source = Path(__file__).parents[1] / "axpert_platform/backend/static/index.html"
        parser.feed(source.read_text(encoding="utf-8"))
        self.assertFalse(parser.duplicate_ids)
        form = ("form", "night-tariff-form")
        weather = ("details", "weather-automation-details")
        for element_id in (
            "night-tariff-night-ac-current", "night-tariff-apply-current",
            "night-tariff-charge-now", "night-tariff-stop-charging",
            "night-tariff-weather-provider", "night-tariff-weather-enabled",
            "night-tariff-weather-cloud", "night-tariff-weather-precipitation",
            "night-tariff-weather-sunshine", "night-tariff-save",
        ):
            self.assertIn(form, parser.elements[element_id]["ancestors"])
        self.assertIn(weather, parser.elements["night-tariff-weather-cloud"]["ancestors"])
        self.assertNotIn(weather, parser.elements["night-tariff-charge-now"]["ancestors"])
        self.assertNotIn(form, parser.elements["night-tariff-help"]["ancestors"])
        self.assertNotIn("open", parser.elements["weather-automation-details"]["attrs"])
        self.assertNotIn("night-tariff-morning-enabled", parser.elements)


if __name__ == "__main__":
    unittest.main()
