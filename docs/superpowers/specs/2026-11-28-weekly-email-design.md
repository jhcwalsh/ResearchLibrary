# Weekly email: what is waiting in the Inbox

*28 November 2026. Short design. James chose Gmail, his own address as recipient, Saturdays at
07:00; the rest are my calls unless marked.*

## Intent

The Inbox page only helps when James opens the app. A short email on Saturday morning tells him
what is waiting and what is about to expire, so the week's papers get a look before they lapse.

## Goals

- One email on Saturday at 07:00 (James), sent through Gmail (James) to the address in `.env`.
- Readable in a minute: how many are waiting, the papers recommended "keep" with links, what
  expires before the next email, and what happened last week.
- No email when nothing is pending.

## Non-goals

- Keeping or dismissing from the email. That is the Inbox page's job; the email points at it.
- A daily email. The daily run and its 14-day expiry are unchanged.
- Model calls. The email is assembled from the stored digests and the ledger.

## Anti-goals

- Credentials or James's address in git. Both live in `.env`; `.env.example` shows the shape.
- A scheduled task that fails silently. A missing setting or an SMTP failure exits non-zero with
  one plain line in `refresh_log.txt`.

## Approaches

1. **SMTP from the PC through Gmail with an app password** (picked, James). Standard library
   only (`smtplib`, `email`), runs from the same kind of scheduled task as the daily run.
2. Gmail API with OAuth. Rejected: a consent flow and token refresh for one email a week.
3. A cloud scheduled agent. Rejected: it cannot read `.cache/discovery/` on this PC.

## Design

- **Settings in `.env`:** `GMAIL_USER` (the Gmail or Google Workspace account that sends),
  `GMAIL_APP_PASSWORD` (a Google app password for it), `DIGEST_TO` (recipient; defaults to
  `GMAIL_USER`).
- **Command:** `research-admin weekly [--dry-run]`. `--dry-run` prints the email and sends
  nothing, and works without any settings.
- **Content.** Subject: "Research Library: N papers waiting, K recommended". Body, in order:
  1. One line of counts: pending, new this week (digest in the last 7 days), expiring before the
     next email (fewer than 7 days left).
  2. "Recommended to keep": every pending paper marked `keep`, newest first: linked title,
     short cite, topic, fit, days left, summary.
  3. "Expiring before next Saturday": titles of the other papers with fewer than 7 days left,
     capped at 15 with "and N more".
  4. "Everything else": counts per topic.
  5. "Last week": kept, dismissed and expired counts from the ledger's dates.
  6. Footer: start the app from the desktop shortcut and open the Inbox at
     http://localhost:8501.
  Plain-text and HTML parts carry the same content. Everything from a paper is HTML-escaped.
- **Sending:** `smtp.gmail.com:465` over SSL.
- **Schedule:** a Windows task "ResearchLibrary Weekly", Saturdays 07:00, start when available
  (so it sends when the PC next wakes), same shape as "ResearchLibrary Discover". The 05:30
  daily run has already expired old papers by then.

## Code shape

- `src/research_library/discovery/weekly.py`: `build_weekly(cands, ledger, today)` (pure),
  `send_email(...)`, `send_weekly(...)` with the SMTP class and environment injected for tests.
- `cli.py`: the `weekly` subcommand.
- `tests/test_discovery_weekly.py`, offline, with a fake SMTP class.
