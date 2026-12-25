#!/usr/bin/env python3
"""Checks site/data.json before it goes live.

Usage: check.py NEW_FILE [OLD_FILE]

With OLD_FILE it also enforces the rules of the page:
  - the call and the four theses never change
  - log entries are only ever added, never edited or removed
  - past prices never change
  - a dated test keeps its wording; only "result" and "verdict" may be filled in
  - every new entry carries the time it was logged, and that time must be now
  - the "seen" list (inbox items already dealt with) is only ever added to
Prints the titles of new High entries as lines starting with "HIGH: ".
Exit code 0 = fine, 1 = rejected.
"""
import datetime as dt
import json
import sys

STANCES = {"for", "against", "neutral"}
WEIGHTS = {"High", "Medium", "Low"}
VERDICTS = {"pending", "right", "wrong"}
ITEM_FIELDS = ["id", "date", "logged", "title", "type", "thesis", "stance", "weight", "why", "source", "url"]
MAX_NEW_ITEMS = 12

errors = []


def bad(msg):
    errors.append(msg)


def day(s, what):
    try:
        return dt.date.fromisoformat(s)
    except Exception:
        bad(f"{what}: '{s}' is not a date like 2026-12-25")
        return None


def moment(s, what):
    try:
        m = dt.datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        if m.tzinfo is None:
            raise ValueError
        return m
    except Exception:
        bad(f"{what}: '{s}' is not a time like 2026-12-26T02:01:00Z")
        return None


IST = dt.timezone(dt.timedelta(hours=5, minutes=30))


def main():
    new = json.load(open(sys.argv[1], encoding="utf-8"))
    old = json.load(open(sys.argv[2], encoding="utf-8")) if len(sys.argv) > 2 else None
    now = dt.datetime.now(dt.timezone.utc)
    today = now.date() + dt.timedelta(days=1)  # allow for time zones ahead of UTC

    for key in ["updated", "call", "theses", "items", "tests", "wrongIf", "prices", "priceSource"]:
        if key not in new:
            bad(f"missing section '{key}'")
    if errors:
        return

    up = day(new["updated"], "updated")
    if up and up > today:
        bad("'updated' is in the future")

    thesis_ids = {t["id"] for t in new["theses"]} | {0}
    seen = set()
    for it in new["items"]:
        label = it.get("id", it.get("title", "?"))
        for f in ITEM_FIELDS:
            if f not in it:
                bad(f"entry {label}: missing '{f}'")
        if errors:
            continue
        if it["id"] in seen:
            bad(f"entry {label}: id used twice")
        seen.add(it["id"])
        if it["stance"] not in STANCES:
            bad(f"entry {label}: stance must be for, against or neutral")
        if it["weight"] not in WEIGHTS:
            bad(f"entry {label}: weight must be High, Medium or Low")
        if it["thesis"] not in thesis_ids:
            bad(f"entry {label}: thesis must be 0 (the trade) or 1 to 4")
        for f in ["date", "logged"]:
            d = day(it[f], f"entry {label} {f}")
            if d and d > today:
                bad(f"entry {label}: {f} is in the future")
        if it["url"] and not it["url"].startswith("https://"):
            bad(f"entry {label}: url must start with https:// or be empty")
        for f in ["title", "why", "source", "type"]:
            if not str(it[f]).strip():
                bad(f"entry {label}: '{f}' is empty")
            if "\u2014" in str(it[f]):
                bad(f"entry {label}: no long dashes in '{f}'")
        if len(it["why"]) > 600:
            bad(f"entry {label}: reason is over 600 characters")
        for f in ["published", "loggedAt"]:
            if f in it:
                m = moment(it[f], f"entry {label} {f}")
                if m and m > now + dt.timedelta(minutes=15):
                    bad(f"entry {label}: {f} is in the future")
        if "ref" in it and new.get("seen", {}).get(it["ref"]) != it["id"]:
            bad(f"entry {label}: its inbox item '{it['ref']}' must be listed in 'seen' against this entry")
        if "corrects" in it and it["corrects"] not in {i.get("id") for i in new["items"]}:
            bad(f"entry {label}: 'corrects' points at an entry that does not exist")

    seen_list = new.get("seen", {})
    if not isinstance(seen_list, dict) or not all(isinstance(k, str) and isinstance(v, str) and v.strip() for k, v in seen_list.items()):
        bad("'seen' must map each inbox item to an entry id or to 'skip: reason'")
        seen_list = {}
    for ref, value in seen_list.items():
        if not errors and not value.startswith("skip: ") and value not in seen:
            bad(f"'seen' item {ref} points at an entry that does not exist")

    last = None
    for row in new["prices"]:
        if not (isinstance(row, list) and len(row) == 2 and isinstance(row[1], (int, float))):
            bad(f"price row {row} is not [date, number]")
            continue
        d = day(row[0], "price date")
        if d and last and d <= last:
            bad(f"price dates must go forward ({row[0]})")
        if d and d.weekday() > 4:
            bad(f"price on a weekend ({row[0]})")
        if not 500 <= row[1] <= 10000:
            bad(f"price {row[1]} on {row[0]} looks wrong")
        last = d or last

    for t in new["tests"]:
        if t.get("verdict") not in VERDICTS:
            bad(f"test '{t.get('test')}': verdict must be pending, right or wrong")
        if t.get("verdict") != "pending" and not t.get("result"):
            bad(f"test '{t.get('test')}': a verdict needs a result")

    if old is None:
        return

    if new["call"] != old["call"]:
        bad("the call has been changed; it is fixed as pitched")
    if new["theses"] != old["theses"]:
        bad("the theses have been changed; they are fixed as pitched")

    new_by_id = {i["id"]: i for i in new["items"] if "id" in i}
    for o in old["items"]:
        n = new_by_id.get(o["id"])
        if n is None:
            bad(f"entry {o['id']} was removed; entries are never removed")
        elif n != o:
            bad(f"entry {o['id']} was edited; add a correction entry instead")
    added = [i for i in new["items"] if i.get("id") not in {o["id"] for o in old["items"]}]
    for i in added:
        if "loggedAt" not in i:
            bad(f"entry {i.get('id')}: a new entry needs 'loggedAt', the time it was logged")
            continue
        m = moment(i["loggedAt"], f"entry {i.get('id')} loggedAt")
        if m and now - m > dt.timedelta(hours=36):
            bad(f"entry {i.get('id')}: 'loggedAt' must be the time of this update, not an earlier one")
        if m and i.get("logged") != m.astimezone(IST).date().isoformat():
            bad(f"entry {i.get('id')}: 'logged' must be the India date of 'loggedAt'")
    for ref, value in old.get("seen", {}).items():
        if new.get("seen", {}).get(ref) != value:
            bad(f"'seen' item {ref} was changed or removed")
    if len(added) > MAX_NEW_ITEMS:
        bad(f"{len(added)} new entries in one update; the limit is {MAX_NEW_ITEMS}")

    if new["prices"][: len(old["prices"])] != old["prices"]:
        bad("a past price was changed or removed")

    if len(new["tests"]) != len(old["tests"]):
        bad("the list of dated tests has changed length")
    else:
        for n, o in zip(new["tests"], old["tests"]):
            for f in ["when", "thesis", "test", "we", "they"]:
                if n.get(f) != o.get(f):
                    bad(f"test '{o['test']}': '{f}' was changed")
            if o.get("verdict") != "pending" and (n.get("verdict") != o.get("verdict") or n.get("result") != o.get("result")):
                bad(f"test '{o['test']}': a settled verdict was changed")

    if [w["signal"] for w in new["wrongIf"]] != [w["signal"] for w in old["wrongIf"]]:
        bad("the 'what would prove us wrong' signals were changed")

    if not errors:
        for i in added:
            if i["weight"] == "High":
                print("HIGH: " + i["title"])
        for n, o in zip(new["tests"], old["tests"]):
            if n.get("verdict") != o.get("verdict"):
                print("HIGH: Test settled: " + n["test"] + " (" + ("we were closer" if n["verdict"] == "right" else "they were closer") + ")")
        for n, o in zip(new["wrongIf"], old["wrongIf"]):
            if n.get("seen") and not o.get("seen"):
                print("HIGH: Signal seen: " + n["signal"])
        print(f"OK: {len(added)} new entries, {len(new['prices']) - len(old['prices'])} new prices")


try:
    main()
except Exception as e:  # a broken file must be rejected, not crash through
    bad(f"could not read the data file: {e}")

if errors:
    for e in errors:
        print("REJECTED: " + e)
    sys.exit(1)
if len(sys.argv) <= 2:
    print("OK")
