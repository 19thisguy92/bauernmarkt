import json
import re
import sys
import time
from datetime import date, datetime
from html import unescape
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

URL = "http://www.bauernmarkt-wels.at/"
TZ = ZoneInfo("Europe/Vienna")
MONTHS = dict(zip(
    "Jänner Februar März April Mai Juni Juli August September Oktober November Dezember".split(),
    range(1, 13),
))
MONTHS["Januar"] = 1
DATE_RE = re.compile(r"Freitag,\s*(\d{1,2})\.\s*([^\W\d_]+)\s+(\d{4})")
RETRYABLE = {408, 429, 500, 502, 503, 504}
SLIDE_RE = re.compile(r"<rs-slide\b[^>]*>(.*?)</rs-slide>", re.I | re.S)
MENU_RE = re.compile(
    r'''<rs-layer\b[^>]*\bid=["'][^"']*-layer-4["'][^>]*>(.*?)</rs-layer>''',
    re.I | re.S,
)


class MenuUnavailable(ValueError):
    pass


def menu_date(label):
    match = DATE_RE.fullmatch(label.strip())
    if not match:
        raise ValueError(f"Unbekanntes Datumsformat: {label!r}")
    day, month, year = match.groups()
    if month not in MONTHS:
        raise ValueError(f"Unbekannter Monat: {month!r}")
    result = date(int(year), MONTHS[month], int(day))
    if result.weekday() != 4:
        raise ValueError(f"Menüdatum ist kein Freitag: {result}")
    return result


def plain(html):
    return unescape(re.sub(r"<[^>]*>", "", html))


def dated_menu(date_html, dishes_html):
    raw_date = DATE_RE.search(plain(date_html))
    if not raw_date:
        return None
    label = " ".join(raw_date.group().split())
    try:
        valid_on = menu_date(label)
    except ValueError:
        return None
    dishes = []
    for line in plain(re.sub(r"<br\s*/?>", "\n", dishes_html, flags=re.I)).splitlines():
        line = " ".join(line.strip().removeprefix("+").split())
        if line and not re.fullmatch(r"[-–—_= ]+", line):
            dishes.append(line)
    return (valid_on, label, dishes) if dishes else None


def parse_menu(html):
    candidates = []
    for slide in SLIDE_RE.findall(html):
        logo = re.search(r"gabis_menue_logo\.png", slide, re.I)
        if not logo:
            continue
        match = MENU_RE.search(slide, logo.end())
        if match:
            candidates.append(dated_menu(slide[logo.end():match.start()], match[1]))

    for module in re.findall(r"<sr7-module\b[^>]*>(.*?)</sr7-module>", html, re.I | re.S):
        if not re.search(r"gabis_menue_logo\.png", module, re.I):
            continue
        for slide in re.findall(r"<sr7-slide\b[^>]*>(.*?)</sr7-slide>", module, re.I | re.S):
            layers = re.findall(
                r'<sr7-txt\b[^>]*\bid="([^"]+)"[^>]*>(.*?)</sr7-txt>',
                slide, re.I | re.S,
            )
            for date_id, date_text in layers:
                for menu_id, dishes_text in layers:
                    if date_id.endswith("-1") and menu_id == date_id[:-1] + "4":
                        candidates.append(dated_menu(date_text, dishes_text))

    candidates = [candidate for candidate in candidates if candidate is not None]
    if not candidates:
        raise MenuUnavailable("Kein datiertes Freitagsmenü im veröffentlichten HTML gefunden.")
    return max(candidates, key=lambda item: (item[0], len(item[2])))


def fetch(url=URL, *, get=requests.get, sleep=time.sleep):
    delays = (0, 5, 15)
    for attempt, delay in enumerate(delays, 1):
        if delay:
            sleep(delay)
        try:
            response = get(
                url, params={"_menu_check": time.time_ns()},
                headers={"User-Agent": "Mozilla/5.0", "Cache-Control": "no-cache"},
                timeout=(8, 15),
            )
            response.raise_for_status()
            if response.encoding is None:
                response.encoding = "utf-8"
            if response.encoding.lower() == "iso-8859-1" and "charset" not in response.headers.get("Content-Type", "").lower():
                response.encoding = "utf-8"
            return response.text
        except (requests.ConnectionError, requests.Timeout, requests.HTTPError) as error:
            status = error.response.status_code if isinstance(error, requests.HTTPError) and error.response is not None else None
            reason = f"HTTP {status}" if status is not None else type(error).__name__
            print(f"Marktseite: Versuch {attempt}/{len(delays)} fehlgeschlagen ({reason}).", file=sys.stderr)
            if (status is not None and status not in RETRYABLE) or attempt == len(delays):
                raise MenuUnavailable(f"Marktseite nicht abrufbar ({reason}).") from error


def read_saved(path):
    if not path.exists():
        return {}
    saved = json.loads(path.read_text(encoding="utf-8"))
    return {key: saved[key] for key in ("updated", "menu_date", "menu") if key in saved}


def save(directory, data):
    text = ["Bauernmarkt Wels", "================", ""]
    if data["valid_on"]:
        text.extend([data["menu_date"], f"Nur gültig am {data['valid_on']} (Ortszeit Wels)."])
    else:
        text.append("Kein Menü gespeichert.")
    if data["status"] == "past_menu":
        text.append("Die Marktseite zeigt noch kein Menü für den nächsten Freitag.")
    elif data["status"] == "unconfirmed":
        text.append("Beim letzten Abruf wurde kein neueres Menü bestätigt.")
    text.extend(["", *[f"- {dish}" for dish in data["menu"]]])
    for name, content in (
        ("menu.json", json.dumps(data, ensure_ascii=False, indent=4) + "\n"),
        ("menu.txt", "\n".join(text).rstrip() + "\n"),
    ):
        target = directory / name
        temporary = target.with_suffix(target.suffix + ".tmp")
        temporary.write_text(content, encoding="utf-8")
        temporary.replace(target)


def run(directory=Path("."), *, load=fetch, now=None):
    now = datetime.now(TZ) if now is None else now.astimezone(TZ)
    saved = read_saved(directory / "menu.json")
    saved_date = menu_date(saved["menu_date"]) if saved.get("menu_date") else None
    status = "published"
    try:
        valid_on, label, dishes = parse_menu(load())
        if saved_date and valid_on < saved_date:
            raise MenuUnavailable("Die Marktseite zeigt ein älteres Menü als die gespeicherte Ausgabe.")
        if saved_date != valid_on or saved.get("menu") != dishes:
            saved = {"updated": now.isoformat(), "menu_date": label, "menu": dishes}
        saved_date = valid_on
        if valid_on < now.date():
            status = "past_menu"
            print(f"::warning::Die Marktseite zeigt nur ein abgelaufenes Menü ({valid_on}).", file=sys.stderr)
    except MenuUnavailable as error:
        status = "unconfirmed"
        print(f"::warning::{error}", file=sys.stderr)
    data = {
        "restaurant": "Bauernmarkt Wels",
        "url": URL,
        "updated": saved.get("updated"),
        "checked_at": now.isoformat(),
        "menu_date": saved.get("menu_date"),
        "valid_on": saved_date.isoformat() if saved_date else None,
        "status": status,
        "menu": saved.get("menu", []),
    }
    save(directory, data)
    return data


if __name__ == "__main__":
    run()
