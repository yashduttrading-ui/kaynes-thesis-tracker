"""Public sources read straight from the web for the Kaynes inbox.

Three things, all free and public:
  - official NSE closing prices, one per trading day
  - the company's NSE announcements, with the first part of each document's text
  - news headlines that name Kaynes, from a news search feed that gathers the Indian outlets

The exchange refuses plain scripts, so requests are sent the way a Chrome browser sends them.
Each function raises on failure; the caller records the problem and falls back.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
import time
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from html import unescape
from urllib.parse import quote, quote_plus

from curl_cffi import requests

SYMBOL = "KAYNES"
IST = timezone(timedelta(hours=5, minutes=30))
QUOTE_PAGE = "https://www.nseindia.com/get-quotes/equity?symbol=" + SYMBOL
TEXT_LIMIT = 6000
EXCERPT_LIMIT = 2000  # opening of a news article: enough to tag it, short enough to stay an excerpt
NEWS_QUERIES = ['"Kaynes Technology" when:30d', "Kaynes when:2d"]
NEWS_FEED = "https://news.google.com/rss/search?hl=en-IN&gl=IN&ceid=IN:en&q="


def stamp(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def india(moment: datetime) -> str:
    return moment.astimezone(IST).strftime("%d %b %Y, %H:%M India time").lstrip("0")


def nse_session():
    session = requests.Session(impersonate="chrome")
    session.get(QUOTE_PAGE, timeout=30)
    session.headers.update({"Referer": QUOTE_PAGE, "Accept": "application/json"})
    return session


def nse_closes(session, start: date, now: datetime) -> list[list]:
    """Official closing prices. A day is listed only from 18:30 India time, well after the close."""
    url = ("https://www.nseindia.com/api/NextApi/apiClient/GetQuoteApi?functionName=getHistoricalTradeData"
           f"&symbol={SYMBOL}&series=EQ&fromDate={start:%d-%m-%Y}&toDate={now.astimezone(IST):%d-%m-%Y}")
    reply = session.get(url, timeout=30)
    reply.raise_for_status()
    out = []
    for row in reply.json():
        day = datetime.strptime(row["mtimestamp"], "%d-%b-%Y").date()
        settled = datetime(day.year, day.month, day.day, 13, 0, tzinfo=timezone.utc)
        if day >= start and now >= settled and row.get("chClosingPrice"):
            out.append([day.isoformat(), round(float(row["chClosingPrice"]), 2)])
    if not out:
        raise ValueError("the exchange returned no closing prices")
    return sorted(out)


def pdf_text(session, url: str) -> str:
    reply = session.get(url, timeout=45)
    reply.raise_for_status()
    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as handle:
        handle.write(reply.content)
        path = handle.name
    try:
        done = subprocess.run(["pdftotext", "-l", "6", path, "-"], capture_output=True, text=True, timeout=60)
    finally:
        os.unlink(path)
    text = re.sub(r"[ \t]+", " ", done.stdout)
    text = re.sub(r"\n\s*\n+", "\n", text).strip()
    return text[:TEXT_LIMIT]


def nse_filings(session, start: date, known_text: dict[str, str]) -> list[dict]:
    """Announcements since the start date. known_text holds text already read, by ref."""
    reply = session.get(
        f"https://www.nseindia.com/api/corporate-announcements?index=equities&symbol={SYMBOL}", timeout=30)
    reply.raise_for_status()
    out = []
    for row in reply.json():
        published = datetime.strptime(row["an_dt"], "%d-%b-%Y %H:%M:%S").replace(tzinfo=IST)
        if published.date() < start:
            continue
        ref = "nse:" + str(row["seq_id"])
        url = row.get("attchmntFile") or ""
        item = {"ref": ref, "published_utc": stamp(published), "published_india": india(published),
                "type": row.get("desc"), "title": f"{row.get('desc')}: {row.get('attchmntText') or ''}".strip(),
                "url": url, "source": "NSE company announcements"}
        text = known_text.get(ref)
        if text is None and url.lower().endswith(".pdf"):
            try:
                time.sleep(1)
                text = pdf_text(session, url)
            except Exception as error:  # the title and link still go out; the text is tried again next hour
                item["text_problem"] = f"{type(error).__name__}: {str(error)[:120]}"
        if text:
            item["text"] = text
            item["text_note"] = f"First {TEXT_LIMIT} characters of the document at most; open the link for the rest."
        out.append(item)
    return sorted(out, key=lambda item: item["published_utc"])


def news(start: date) -> tuple[list[dict], int]:
    """Headlines that name Kaynes. Returns the items and how many feed rows were dropped as unrelated."""
    session = requests.Session(impersonate="chrome")
    found, dropped, titles = {}, 0, set()
    for query in NEWS_QUERIES:
        reply = session.get(NEWS_FEED + quote_plus(query), timeout=30)
        reply.raise_for_status()
        for block in re.findall(r"<item>(.*?)</item>", reply.text, re.S):
            def field(tag: str) -> str:
                match = re.search(rf"<{tag}[^>]*>(.*?)</{tag}>", block, re.S)
                return unescape(re.sub(r"<!\[CDATA\[|\]\]>", "", match.group(1))).strip() if match else ""
            title, publisher, guid = field("title"), field("source"), field("guid")
            if publisher and title.endswith(" - " + publisher):
                title = title[: -len(" - " + publisher)]
            title = re.sub(r"\s+", " ", title)
            try:
                published = parsedate_to_datetime(field("pubDate"))
            except (TypeError, ValueError):
                continue
            if not guid or guid in found or published.astimezone(IST).date() < start:
                continue
            if "kaynes" not in title.lower() or title.lower() in titles:
                dropped += 1
                continue
            titles.add(title.lower())
            found[guid] = {"ref": "news:" + guid[-24:], "published_utc": stamp(published),
                           "published_india": india(published), "publisher": publisher, "title": title,
                           "url": field("link"), "source": "News search feed"}
        time.sleep(1)
    return sorted(found.values(), key=lambda item: item["published_utc"]), dropped


def unwrap(session, link: str) -> str:
    """The news feed links to its own redirect page. This asks the feed for the publisher's address."""
    article = re.search(r"/articles/([^?/]+)", link).group(1)
    page = session.get(f"https://news.google.com/rss/articles/{article}", timeout=30)
    signature = re.search(r'data-n-a-sg="([^"]+)"', page.text)
    moment = re.search(r'data-n-a-ts="([^"]+)"', page.text)
    if not (signature and moment):
        raise ValueError(f"no signature on the feed page (status {page.status_code})")
    inner = json.dumps(["garturlreq", [["X", "X", ["X", "X"], None, None, 1, 1, "US:en", None, 1, None, None, None,
                                        None, None, 0, 1], "X", "X", 1, [1, 1, 1], 1, 1, None, 0, 0, None, 0],
                        article, int(moment.group(1)), signature.group(1)])
    body = "f.req=" + quote(json.dumps([[["Fbv4je", inner, None, "generic"]]]))
    reply = session.post("https://news.google.com/_/DotsSplashUi/data/batchexecute", data=body, timeout=30,
                         headers={"Content-Type": "application/x-www-form-urlencoded;charset=UTF-8"})
    reply.raise_for_status()
    address = json.loads(json.loads(reply.text.split("\n\n", 1)[1])[0][2])[1]
    if not str(address).startswith("http"):
        raise ValueError("the feed gave no publisher address")
    return address


def read_article(session, url: str) -> tuple[str, str]:
    """The opening paragraphs of an article, and the publish time the page itself states (or '')."""
    page = session.get(url, timeout=30)
    page.raise_for_status()
    stated = re.search(r'"datePublished"\s*:\s*"([^"]+)"', page.text)
    html = re.sub(r"(?is)<(script|style|noscript|svg|figure|nav|footer|header|form)\b.*?</\1>", " ", page.text)
    paragraphs = [unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", block)).strip())
                  for block in re.findall(r"(?is)<p\b[^>]*>(.*?)</p>", html)]
    text = "\n".join(block for block in paragraphs if len(block) > 60)
    if len(text) < 200:
        raise ValueError("the page had no readable article text")
    return text[:EXCERPT_LIMIT], stated.group(1) if stated else ""


def add_articles(items: list[dict], most: int = 12, tries: int = 3) -> int:
    """Adds the publisher's address and an opening excerpt to headlines that lack them. Returns how many."""
    waiting = [item for item in items if "excerpt" not in item and item.get("article_tries", 0) < tries]
    if not waiting:
        return 0
    session = requests.Session(impersonate="chrome")
    done = 0
    for item in waiting[-most:]:  # newest first matters most; older ones follow in later hours
        item["article_tries"] = item.get("article_tries", 0) + 1
        try:
            if not item.get("article_url"):
                item["article_url"] = unwrap(session, item["url"])
            item["excerpt"], stated = read_article(session, item["article_url"])
            if stated:
                item["article_states_published"] = stated
            item["excerpt_note"] = (f"Opening of the article, {EXCERPT_LIMIT} characters at most, read by a script. "
                                    "Open article_url for the rest.")
            item.pop("article_problem", None)
            done += 1
        except Exception as error:
            item["article_problem"] = f"{type(error).__name__}: {str(error)[:120]}"
        time.sleep(2)
    return done
