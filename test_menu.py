import json
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path
from unittest.mock import Mock

import requests

import menu

FIXTURE = Path(__file__).with_name("homepage.html").read_text(encoding="utf-8")
FRIDAY = datetime(2026, 7, 3, 10, tzinfo=menu.TZ)
NEXT_FRIDAY = datetime(2026, 7, 10, 10, tzinfo=menu.TZ)


def response(status, text=""):
    result = requests.Response()
    result.status_code = status
    result.url = menu.URL
    result._content = text.encode("utf-8")
    result.headers["Content-Type"] = "text/html"
    result.encoding = "ISO-8859-1"
    return result


class MenuTests(unittest.TestCase):
    def test_real_repository_fixture(self):
        day, _, dishes = menu.parse_menu(FIXTURE)
        self.assertEqual(day, date(2026, 7, 3))
        self.assertEqual(dishes, [
            "Tomatensuppe", "Sommersalat mit Burrata & Tomaten",
            "Grillteller mit Kartoffelecken", "Wurstsalat",
        ])

    def test_newest_slide_selected_and_janner_supported(self):
        newer = FIXTURE.replace("3. Juli 2026", "8. Jänner 2027").replace(
            "Wurstsalat", "Salat &amp; Brot",
        )
        self.assertEqual(menu.parse_menu(FIXTURE + newer)[0], date(2027, 1, 8))
        self.assertIn("Salat & Brot", menu.parse_menu(newer)[2])

    def test_new_slider_format_and_unrelated_slide_are_handled(self):
        new = """
        <sr7-module data-alias="home-slider2">
          <sr7-slide id="SR7_2_1-4">
            <sr7-txt id="SR7_2_1-4-1">Freitag, 4. Dezember 2026</sr7-txt>
            <sr7-txt id="SR7_2_1-4-4">+ Suppe <br />-----<br />+ Salat &amp; Brot</sr7-txt>
          </sr7-slide>
          <image_lists><img data-src="/gabis_menue_logo.png"/></image_lists>
        </sr7-module>
        """
        self.assertEqual(menu.parse_menu(FIXTURE + new), (
            date(2026, 12, 4), "Freitag, 4. Dezember 2026", ["Suppe", "Salat & Brot"],
        ))
        with self.assertRaises(menu.MenuUnavailable):
            menu.parse_menu(new.replace("gabis_menue_logo", "other_logo"))

    def test_missing_or_unpublished_menu_is_not_saved_as_fresh(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            self.assertEqual(menu.run(directory, load=lambda: "<html></html>", now=FRIDAY)["menu"], [])
            first = menu.run(directory, load=lambda: FIXTURE, now=FRIDAY)
            self.assertEqual(first["status"], "published")
            self.assertEqual(first["valid_on"], "2026-07-03")
            self.assertNotIn("current", first)
            later = menu.run(directory, load=lambda: FIXTURE, now=NEXT_FRIDAY)
            self.assertEqual(later["status"], "past_menu")
            self.assertEqual(later["updated"], first["updated"])
            self.assertEqual(later["valid_on"], first["valid_on"])
            self.assertEqual(json.loads((directory / "menu.json").read_text()), later)
            self.assertIn("Nur gültig am 2026-07-03", (directory / "menu.txt").read_text())

    def test_failed_fetch_preserves_legacy_menu_and_removes_current(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            (directory / "menu.json").write_text(json.dumps({
                "updated": FRIDAY.isoformat(), "menu_date": "Freitag, 3. Juli 2026",
                "menu": ["Suppe"], "current": True,
            }))
            load = Mock(side_effect=menu.MenuUnavailable("HTTP 503"))
            result = menu.run(directory, load=load, now=NEXT_FRIDAY)
            self.assertEqual(result["menu"], ["Suppe"])
            self.assertEqual(result["status"], "unconfirmed")
            self.assertNotIn("current", result)

    def test_503_then_timeout_then_success_and_fresh_request(self):
        get = Mock(side_effect=[response(503), requests.Timeout(), response(200, "Jänner")])
        sleep = Mock()
        self.assertEqual(menu.fetch(get=get, sleep=sleep), "Jänner")
        self.assertEqual([call.args[0] for call in sleep.call_args_list], [5, 15])
        keys = [call.kwargs["params"]["_menu_check"] for call in get.call_args_list]
        self.assertEqual(len(set(keys)), 3)

    def test_permanent_http_error_does_not_retry(self):
        get = Mock(return_value=response(404))
        with self.assertRaisesRegex(menu.MenuUnavailable, "404"):
            menu.fetch(get=get, sleep=Mock())
        get.assert_called_once()

    def test_all_retries_fail_cleanly(self):
        get = Mock(return_value=response(503))
        with self.assertRaisesRegex(menu.MenuUnavailable, "503"):
            menu.fetch(get=get, sleep=Mock())
        self.assertEqual(get.call_count, 3)

    def test_date_and_dishes_are_not_joined_across_slides(self):
        invalid = (
            '<rs-slide>gabis_menue_logo.png Freitag, 3. Juli 2026</rs-slide>'
            '<rs-slide><rs-layer id="slide-layer-4">Suppe</rs-layer></rs-slide>'
        )
        with self.assertRaises(menu.MenuUnavailable):
            menu.parse_menu(invalid)


if __name__ == "__main__":
    unittest.main()
