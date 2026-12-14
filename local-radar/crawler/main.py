import hashlib
import json
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse, urljoin
from urllib.robotparser import RobotFileParser
from zoneinfo import ZoneInfo

import feedparser
import requests
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parents[1]
ZONE = ZoneInfo("America/Los_Angeles")
USER_AGENT = "LocalRadar/0.4.1"
SESSION = requests.Session()
SESSION.headers.update({"User-Agent": USER_AGENT})
ROBOTS = {}

WORDS = {
    "Car shows & automotive": [
        "car show", "cars and coffee", "automotive",
        "motorsport", "classic car", "raceway", "hot rod"
    ],
    "Outdoor activities & hiking": [
        "hiking", "hike", "trail", "outdoor",
        "climbing", "nature walk"
    ],
    "Fishing & outdoor expos": [
        "fishing", "angling", "sportsmen",
        "outdoor expo", "boat show"
    ],
    "Festivals & seasonal events": [
        "festival", "fair", "holiday", "parade",
        "celebration", "christmas"
    ],
    "Farmers & vintage markets": [
        "farmers market", "flea market",
        "vintage market", "craft market"
    ],
    "Sports": [
        "football", "baseball", "basketball",
        "soccer", "hockey", "sports"
    ],
    "Pool & billiards": [
        "billiards", "pool tournament",
        "nine ball", "8-ball", "9-ball"
    ],
    "Gaming & technology": [
        "gaming", "esports", "technology",
        "comic con", "video game", "board game", "lan party", "lan parties",
        "halofest", "halo fest", "byoc", "retro gaming", "system link",
        "xbox", "gaming convention", "gaming tournament", "arcade",
        "speedrunning", "lanfest", "pax west", "halo tournament"
    ],
    "Antiques & swap meets": [
        "antique", "swap meet", "collectibles"
    ],
    "Community events": [
        "community", "neighborhood",
        "open house", "volunteer"
    ],
    "Comedy": [
        "comedy", "stand-up", "standup", "improv"
    ],
    "Live music": [
        "concert", "live music", "live band",
        "music festival", "orchestra"
    ]
}

CITIES = {
    "seattle", "tacoma", "maple valley", "bellevue",
    "renton", "kent", "auburn", "covington",
    "black diamond", "enumclaw", "puyallup",
    "sumner", "bonney lake", "federal way",
    "issaquah", "snoqualmie", "north bend",
    "fall city", "redmond", "kirkland",
    "woodinville", "everett", "monroe",
    "snohomish", "bothell", "burien", "tukwila",
    "des moines", "lakewood", "gig harbor",
    "fife", "orting", "buckley", "dupont",
    "steilacoom", "shoreline", "edmonds",
    "lynnwood", "mercer island", "newcastle",
    "sammamish", "carnation", "duvall",
    "seatac", "milton", "edgewood", "ruston",
    "university place", "mountlake terrace"
}


def allowed(url):
    p = urlparse(url)
    if p.scheme != "https" or not p.hostname:
        return False

    origin = f"{p.scheme}://{p.netloc}"

    if origin not in ROBOTS:
        rp = RobotFileParser()
        try:
            r = SESSION.get(
                origin + "/robots.txt",
                timeout=10,
                allow_redirects=False
            )
            if r.status_code == 200:
                rp.parse(r.text.splitlines())
            elif r.status_code in (404, 410):
                rp.parse(["User-agent: *", "Disallow:"])
            else:
                return False
            ROBOTS[origin] = rp
        except requests.RequestException:
            return False

    return ROBOTS[origin].can_fetch(USER_AGENT, url)


def fetch(url):
    if not allowed(url):
        raise ValueError("Automated access unavailable or disallowed")

    time.sleep(1)

    with SESSION.get(
        url,
        timeout=15,
        allow_redirects=False,
        stream=True
    ) as response:
        response.raise_for_status()

        if response.status_code != 200:
            raise ValueError("Unexpected HTTP response")

        data = bytearray()
        for chunk in response.iter_content(65536):
            data.extend(chunk)
            if len(data) > 3000000:
                raise ValueError("Response too large")

        return bytes(data)


def graph(obj):
    if isinstance(obj, list):
        for child in obj:
            yield from graph(child)

    elif isinstance(obj, dict):
        types = obj.get("@type", [])
        if isinstance(types, str):
            types = [types]

        if isinstance(types, list) and any(
            isinstance(t, str) and t.endswith("Event")
            for t in types
        ):
            yield obj

        for child in obj.values():
            if isinstance(child, (dict, list)):
                yield from graph(child)


def classify(title, description):
    blob = (title + " " + description).lower()

    scores = {
        category: sum(word in blob for word in words)
        for category, words in WORDS.items()
    }

    category = max(scores, key=scores.get)

    if not scores[category]:
        return "Community events", 10

    return category, min(100, 30 + scores[category] * 15)


def admission(obj, description):
    offers = obj.get("offers") or []
    if isinstance(offers, dict):
        offers = [offers]
    prices = []
    for offer in offers if isinstance(offers, list) else []:
        if not isinstance(offer, dict):
            continue
        if str(offer.get("priceCurrency", "USD")).upper() != "USD":
            continue
        try:
            value = float(offer.get("price", offer.get("lowPrice")))
            if 0 <= value < 100000:
                prices.append(value)
        except (TypeError, ValueError):
            pass
    free = str(obj.get("isAccessibleForFree", "")).lower()
    if prices:
        low = min(prices)
        high = max(prices)
        if low == high == 0:
            return {"kind": "free"}
        return {"kind": "paid", "amount": low, "mixed": low == 0 or high != low}
    if free == "true":
        return {"kind": "free"}
    if free == "false":
        return {"kind": "paid"}
    if re.search(r"\b(free admission|no cover charge|no admission fee|admission is free)\b", description, re.I):
        return {"kind": "free"}
    return {"kind": "unknown"}


def parse_event(obj, link, source, now):
    title = obj.get("name", "")
    raw = obj.get("startDate", "")

    if not isinstance(title, str) or not title.strip():
        return None

    if not isinstance(raw, str):
        return None

    status = str(obj.get("eventStatus", "")).lower()

    if any(x in status for x in (
        "cancelled", "canceled", "postponed", "movedonline"
    )):
        return None

    try:
        start = datetime.fromisoformat(
            raw.replace("Z", "+00:00")
        )

        if start.tzinfo is None:
            start = start.replace(tzinfo=ZONE)

        local = start.astimezone(ZONE)

    except ValueError:
        return None

    if not now.date() <= local.date() <= (
        now.date() + timedelta(days=min(365, max(30, int(source.get("lookahead_days", 30)))))
    ):
        return None

    location = obj.get("location") or {}

    if isinstance(location, list):
        location = location[0] if location else {}

    if not isinstance(location, dict):
        location = {"name": str(location)}

    address = location.get("address") or {}

    if not isinstance(address, dict):
        address = {}

    city = str(address.get("addressLocality") or "").strip()
    region = str(address.get("addressRegion") or "").strip()
    venue = str(location.get("name") or "").strip()

    if region and region.lower() not in (
        "wa", "washington", "us-wa"
    ):
        return None

    if not city:
        city = source.get("city", "")

    if city.lower() not in CITIES:
        return None

    description = obj.get("description") or ""

    if not isinstance(description, str):
        description = ""

    description = BeautifulSoup(
        description, "html.parser"
    ).get_text(" ", strip=True)

    category, score = classify(title, description)

    if source.get("category") in WORDS:
        category = source["category"]
        score = max(score, 50)

    event_url = obj.get("url") or link

    if not isinstance(event_url, str):
        event_url = link

    event_url = urljoin(link, event_url)

    if urlparse(event_url).scheme not in ("https", "http"):
        event_url = link

    normalized = re.sub(r"\W+", " ", title.lower()).strip()

    key = hashlib.sha256(
        (
            normalized + "|" +
            local.date().isoformat() + "|" +
            city.lower()
        ).encode()
    ).hexdigest()[:20]

    return {
        "major": bool(source.get("lookahead_days", 30) > 30),
        "id": key,
        "title": title.strip()[:180],
        "start": local.isoformat(),
        "city": city,
        "venue": venue[:120],
        "category": category,
        "score": score,
        "description": description[:350],
        "admission": admission(obj, description),
        "url": event_url,
        "source": source["name"]
    }


def extract(html, url, source, now):
    soup = BeautifulSoup(html, "html.parser")
    events = []

    for script in soup.find_all(
        "script", type="application/ld+json"
    ):
        try:
            data = json.loads(
                script.string or script.get_text()
            )
        except (ValueError, TypeError):
            continue

        for obj in graph(data):
            event = parse_event(obj, url, source, now)
            if event:
                events.append(event)


    cards = soup.select(".tribe-events-calendar-list__event, .tribe-events-calendar-month__calendar-event, .tribe-events-calendar-day__event, [itemtype$='/Event']")
    for card in cards:
        heading = card.select_one(".tribe-events-calendar-list__event-title a, .tribe-events-calendar-month__calendar-event-title a, .tribe-events-calendar-day__event-title a, [itemprop='name'], h2 a, h3 a")
        date = card.select_one("[itemprop='startDate'], time[datetime]")
        if not heading or not date:
            continue
        raw = date.get("datetime") or date.get("content")
        if not raw:
            continue
        city = card.select_one("[itemprop='addressLocality'], .tribe-locality")
        obj = {
            "name": heading.get_text(" ", strip=True),
            "startDate": raw,
            "url": heading.get("href") or url,
            "location": {"address": {"addressLocality": city.get_text(" ", strip=True) if city else source.get("city", "")}}
        }
        if re.search(r"\b(cancelled|canceled|postponed)\b", card.get_text(" ", strip=True), re.I):
            continue
        event = parse_event(obj, url, source, now)
        if event:
            events.append(event)
    print(f"Extract {url}: {len(cards)} HTML cards, {len(events)} accepted events", flush=True)

    return events, soup



def collect_ical(source, now):
    from icalendar import Calendar
    calendar = Calendar.from_ical(fetch(source["url"]))
    results = []
    warnings = []
    for item in calendar.walk("VEVENT"):
        try:
            if str(item.get("STATUS", "")).upper() == "CANCELLED":
                continue
            start = item.decoded("DTSTART")
            location = str(item.get("LOCATION", ""))
            city = next((c for c in sorted(CITIES, key=len, reverse=True)
                         if re.search(r"\b" + re.escape(c) + r"\b", location, re.I)), "")
            if not city:
                title = str(item.get("SUMMARY", ""))
                city = next((c for c in sorted(CITIES, key=len, reverse=True)
                             if re.match(r"^" + re.escape(c) + r"\b", title, re.I)), "")
            obj = {
                "name": str(item.get("SUMMARY", "")),
                "startDate": start.isoformat(),
                "description": str(item.get("DESCRIPTION", "")),
                "url": str(item.get("URL", source["url"])),
                "location": {"name": location, "address": {"addressLocality": city or source.get("city", "")}}
            }
            event = parse_event(obj, source["url"], source, now)
            if event:
                results.append(event)
            else:
                print("Rejected calendar entry:", obj["name"], obj["startDate"], city, flush=True)
        except Exception as exc:
            warnings.append(str(exc)[:160])
    print("Calendar entries:", len(calendar.walk("VEVENT")), "accepted:", len(results), flush=True)
    return results, warnings


def collect(source, now):
    url = source["url"]
    kind = source.get("type", "rss")
    results = []
    errors = []

    if kind == "ical":
        return collect_ical(source, now)

    if kind == "rss":
        feed = feedparser.parse(fetch(url))
        links = []

        for item in feed.entries[:25]:
            link = item.get("link", "")
            if not link.startswith("https://"):
                continue

            fragments = [item.get("summary", "")]
            fragments += [
                c.get("value", "")
                for c in item.get("content", [])
            ]

            for fragment in fragments:
                events, _ = extract(
                    fragment, link, source, now
                )
                results.extend(events)

            if source.get("follow_links", False):
                links.append(link)

    elif kind == "html":
        events, soup = extract(
            fetch(url), url, source, now
        )
        results.extend(events)
        links = []

        if source.get("follow_links", False):
            for anchor in soup.find_all("a", href=True):
                link = urljoin(url, anchor["href"])
                parsed = urlparse(link)

                if parsed.netloc != urlparse(url).netloc:
                    continue

                if parsed.scheme != "https":
                    continue

                if link == url:
                    continue

                if re.search(
                    r"/(event|events|calendar|shows?)/",
                    parsed.path,
                    re.I
                ):
                    links.append(link.split("#")[0])

    else:
        raise ValueError("Unsupported source type: " + kind)

    for link in list(dict.fromkeys(links))[:15]:
        try:
            events, _ = extract(
                fetch(link), link, source, now
            )
            results.extend(events)
        except Exception as exc:
            errors.append(str(exc)[:120])

    return results, errors


def main():
    config = json.loads(
        (ROOT / "config/sources.json").read_text()
    )

    sources = config.get("feeds", [])
    now = datetime.now(ZONE)

    output = {}
    errors = []
    reports = []

    for source in sources:
        name = source.get("name", "Unnamed")
        print("Scanning:", name, flush=True)

        try:
            events, warnings = collect(source, now)

            for event in events:
                if event["id"] in output and event["admission"]["kind"] == "unknown":
                    event["admission"] = output[event["id"]].get("admission", event["admission"])
                if event["id"] in output and output[event["id"]].get("major"):
                    event["major"] = True
                output[event["id"]] = event

            reports.append({
                "name": name,
                "events": len(events),
                "warnings": warnings
            })

            print("Found:", len(events), flush=True)

        except Exception as exc:
            errors.append(name + ": " + str(exc)[:160])

    data = sorted(
        output.values(),
        key=lambda e: e["start"]
    )

    (ROOT / "public/events.json").write_text(
        json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    )

    status = {
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "source_count": len(sources),
        "events_count": len(data),
        "errors": errors,
        "sources": reports
    }

    (ROOT / "public/status.json").write_text(
        json.dumps(status, indent=2) + "\n"
    )

    print(json.dumps(status, indent=2))


if __name__ == "__main__":
    main()
