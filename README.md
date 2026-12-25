# Kaynes short thesis tracker

The record behind https://kaynes.avanisai.com.

In December 2026 a team from Investment Circle, HKUST pitched a short on Kaynes Technology India (NSE: KAYNES) at the APAC Stock Pitch Competition. This page follows the call in public: every filing, news item, estimate change and price move is logged and tagged for or against the short, with a reason.

- `site/data.json` is the whole record. `site/index.html` only displays it.
- The call and the four theses are fixed as pitched. Log entries are added and never edited; a mistake is fixed by a new correction entry. This repository's history shows every change and when it was made.
- An AI model (Claude) adds entries each morning by following `DAILY_TASK.md`. Each update must pass `tools/check.py` before it goes live.

This is a paper position from a student competition. Nothing here is investment advice.

Where the data comes from:

- `tools/desk_inbox.py` runs every hour on a home server that hosts a private research database. It writes `inbox/desk.json`: NSE closing prices, the company's exchange announcements with the exchange's publish time, and each change in broker numbers. It tags nothing.
- The daily task reads the inbox, searches the news, tags what is new and adds it to `site/data.json`. `seen` in that file lists every inbox item already dealt with, logged or skipped with a reason.
- `.github/workflows/inbox-watch.yml` sends a phone alert if the inbox stops arriving.
- News headlines that name Kaynes are collected hourly from Indian outlets through a public news search feed. The daily task opens each story before tagging it and skips the rest with a written reason.
- Closing prices and announcements are read from the NSE's own public pages; announcements include the first part of the document's text.
