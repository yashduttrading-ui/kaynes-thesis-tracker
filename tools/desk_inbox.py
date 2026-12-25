#!/usr/bin/env python3
"""Writes inbox/desk.json: what a private research database holds about Kaynes since the call.

It runs on the machine that hosts the database, once an hour. It only reads the database
(opened read-only) and writes one file in this repository. It does no tagging: the daily task
reads the inbox and decides what each item means for the thesis.

Usage: desk_inbox.py OUTPUT_FILE

What it lists:
  - prices: NSE closing prices, one per trading day
  - filings: the company's exchange announcements, with the exchange's own publish time
  - broker_changes: each time the analyst count, the rating counts or the price targets moved
"""
from __future__ import annotations

import json
import sys
from datetime import date, datetime, timedelta, timezone

from researchdesk.core import read

COMPANY = "kaynes-technology-india"
START = date(2026, 12, 7)  # the day the call was entered
IST = timezone(timedelta(hours=5, minutes=30))
BROKER = {
    "rating_total_count": "Analysts covering the stock",
    "rating_buy_count": "Analysts rating it a buy",
    "rating_hold_count": "Analysts rating it a hold",
    "rating_sell_count": "Analysts rating it a sell",
    "price_target_mean": "Average price target (rupees)",
    "price_target_high": "Highest price target (rupees)",
    "price_target_low": "Lowest price target (rupees)",
}


def when(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def stamp(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def india(moment: datetime) -> str:
    local = moment.astimezone(IST)
    return local.strftime("%d %b %Y, %H:%M India time").lstrip("0")


def history(conn, measure: str) -> list[tuple[datetime, float]]:
    rows = conn.execute(
        "SELECT value, as_of_utc FROM facts WHERE company_id = ? AND measure_id = ? AND value IS NOT NULL "
        "ORDER BY as_of_utc", (COMPANY, measure)).fetchall()
    return [(when(r["as_of_utc"]), float(r["value"])) for r in rows]


def closes(conn, now: datetime) -> list[list]:
    """One close per trading day.

    The database saves the price each time it changes, including during the session. A day's
    close is the last value saved between 16:00 India time that day (the market shuts at 15:30)
    and 09:00 the next morning. A day with no value saved in that window is left out: a missing
    day is better than a wrong one.
    """
    seen = history(conn, "price_close")
    out, day = [], START
    while day <= now.date():
        opens = datetime(day.year, day.month, day.day, 10, 30, tzinfo=timezone.utc)
        shuts = opens + timedelta(hours=17)
        if day.weekday() < 5 and now >= opens + timedelta(hours=2, minutes=30):
            inside = [value for moment, value in seen if opens <= moment < shuts]
            if inside:
                out.append([day.isoformat(), round(inside[-1], 2)])
        day += timedelta(days=1)
    return out


def broker_changes(conn) -> tuple[list[dict], dict]:
    events: dict[str, list[dict]] = {}
    now_values = {}
    for measure, label in BROKER.items():
        rows = history(conn, measure)
        if rows:
            now_values[label] = round(rows[-1][1], 2)
        for (_, before), (moment, after) in zip(rows, rows[1:]):
            if moment.date() >= START and round(before, 2) != round(after, 2):
                events.setdefault(stamp(moment), []).append(
                    {"what": label, "from": round(before, 2), "to": round(after, 2)})
    out = [{"ref": "broker:" + seen_utc, "seen_utc": seen_utc, "seen_india": india(when(seen_utc)),
            "note": "Seen at this time by a daily snapshot; the change happened on or shortly before it.",
            "changes": changes} for seen_utc, changes in sorted(events.items())]
    return out, now_values


def filings(conn, now: datetime) -> list[dict]:
    days = (now.date() - START).days + 2
    out = []
    for item in read.news(conn, COMPANY, days=days, include_mentions=True, limit=300)["items"]:
        published = item.get("published_utc")
        if not published or when(published).astimezone(IST).date() < START:
            continue
        if item.get("kind") == "filing":
            out.append({"ref": f"filing:{item.get('document_id')}", "published_utc": stamp(when(published)),
                        "published_india": india(when(published)), "type": item.get("doc_type"),
                        "title": item.get("title"), "url": item.get("url"),
                        "source": "NSE company announcements"})
        else:
            out.append({"ref": f"news:{item.get('id')}", "published_utc": stamp(when(published)),
                        "published_india": india(when(published)), "type": "news",
                        "title": item.get("headline") or item.get("title"), "summary": item.get("summary"),
                        "url": item.get("url"), "source": "News headline"})
    return sorted(out, key=lambda row: row["published_utc"])


def main() -> None:
    now = datetime.now(timezone.utc)
    conn = read.open_readonly()
    changes, broker_now = broker_changes(conn)
    results = conn.execute(
        "SELECT value_text FROM facts WHERE company_id = ? AND measure_id = 'next_results_date' "
        "ORDER BY as_of_utc DESC LIMIT 1", (COMPANY,)).fetchone()
    inbox = {
        "about": "Collected automatically for Kaynes Technology India (NSE: KAYNES). Raw material only: "
                 "nothing here is tagged or judged. Rewritten every hour; items never change once listed.",
        "generated_utc": stamp(now),
        "prices": closes(conn, now),
        "filings": filings(conn, now),
        "broker_changes": changes,
        "broker_now": broker_now,
        "next_results_date": results["value_text"] if results else None,
    }
    with open(sys.argv[1], "w", encoding="utf-8") as handle:
        json.dump(inbox, handle, indent=1, ensure_ascii=False)
        handle.write("\n")
    print(f"prices {len(inbox['prices'])}, filings {len(inbox['filings'])}, broker changes {len(changes)}")


if __name__ == "__main__":
    main()
