"""The Saturday email: what is waiting in the inbox, what to keep, the week's new papers, what is about to expire.

Built from the stored digests and the ledger and sent through Gmail with an app password.
The one model call is the short "This week in brief" paragraph; without it the email still goes. Settings come from .env: GMAIL_USER, GMAIL_APP_PASSWORD
and DIGEST_TO (which defaults to GMAIL_USER).
"""
import html
import os
import re
import smtplib
from datetime import date, timedelta
from email.message import EmailMessage
from pathlib import Path

from ..contents import short_cite
from ..llm import HAIKU, response_text
from . import inbox, store

SMTP_HOST, SMTP_PORT = "smtp.gmail.com", 465
SMTP_TIMEOUT = 30  # seconds; without one a dead network hangs until the task is killed, unlogged
APP_URL = "http://localhost:8501"
MAX_EXPIRING = 15
WEEK = 7
MIN_FIRST_LINE = 40  # a shorter "sentence" is an abbreviation ("U.S."), so keep reading


def _plural(n: int, word: str) -> str:
    return f"{n} {word}" if n == 1 else f"{n} {word}s"


def _days_phrase(left: int) -> str:
    return "expires at the next run" if left == 0 else f"{_plural(left, 'day')} left"


def _first_sentence(summary) -> str:
    """The opening sentence of a paper's summary: the one line the weekly list has room for."""
    out = ""
    for piece in re.split(r"(?<=[.!?])\s+", " ".join(str(summary or "").split())):
        out = f"{out} {piece}".strip()
        if len(out) >= MIN_FIRST_LINE:
            break
    return out


def _last_week(ledger: dict, today: date) -> dict[str, int]:
    # Six days back: the Saturday before was already covered by that morning's email.
    since = (today - timedelta(days=WEEK - 1)).isoformat()
    counts = {"kept": 0, "dismissed": 0, "expired": 0}
    for entry in ledger.values():
        if entry.get("status") in counts and (entry.get("date") or "")[:10] >= since:
            counts[entry["status"]] += 1
    return counts


def write_overview(papers: list[dict], client=None) -> str | None:
    """A few plain sentences on what this week's new papers are about (one Haiku call)."""
    if not papers:
        return None
    if client is None:
        import anthropic
        client = anthropic.Anthropic()
    listing = "\n".join(f"- [{p.get('topic') or 'Unsorted'}] {inbox.clean_title(p.get('title')) or 'Untitled'}: "
                        f"{' '.join(str(p.get('summary') or '').split())}" for p in papers)
    prompt = ("These working papers arrived this week in an investor's research inbox, each with its topic "
              "and a summary:\n\n" + listing + "\n\nWrite three or four plain sentences, as one paragraph, on "
              "what the week's papers are about: the main themes, and anything unusual or that several papers "
              "share. Name a paper only where it helps. No headings, no lists, no preamble, no advice.")
    response = client.messages.create(model=HAIKU, max_tokens=2000, output_config={"effort": "low"},
                                      messages=[{"role": "user", "content": prompt}])
    return " ".join(response_text(response).split()) or None


def build_weekly(cands: list[dict], ledger: dict, today: date, app_url: str | None = None,
                 overview_writer=None) -> dict | None:
    """Subject, plain text and HTML for the week's email, or None when nothing is pending.

    `app_url` is the app's public address (the Mini); without it the footer explains the PC route.
    `overview_writer`, given this week's new papers, returns the "This week in brief" paragraph;
    if it is missing, fails or returns nothing, the email is built without that section.
    """
    view = inbox.inbox_view(cands, today)
    cards = [c for _topic, group in view["groups"] for c in group]
    if not cards:
        return None
    cards.sort(key=lambda c: c["digest"], reverse=True)

    keep = [c for c in cards if inbox.rec_of(c) == "keep"]
    others = [c for c in cards if inbox.rec_of(c) != "keep"]
    expiring = sorted((c for c in others if c["days_left"] < WEEK), key=lambda c: c["days_left"])
    rest = [c for c in others if c["days_left"] >= WEEK]
    new = sum(1 for c in cards if c["days_left"] > inbox.EXPIRE_DAYS - WEEK)
    going = sum(1 for c in cards if c["days_left"] < WEEK)
    # This week's arrivals, by topic. Recommended ones are already listed in full above them.
    fresh: dict[str, list[dict]] = {}
    for c in rest:
        if c["days_left"] > inbox.EXPIRE_DAYS - WEEK:
            fresh.setdefault(c.get("topic") or "Unsorted", []).append(c)
    by_topic: dict[str, int] = {}
    for c in rest:
        if c["days_left"] > inbox.EXPIRE_DAYS - WEEK:
            continue  # named in the list above, so not counted again
        topic = c.get("topic") or "Unsorted"
        by_topic[topic] = by_topic.get(topic, 0) + 1
    week = _last_week(ledger, today)
    this_week = [c for c in cards if c["days_left"] > inbox.EXPIRE_DAYS - WEEK]
    overview = None
    if overview_writer and this_week:
        try:
            overview = overview_writer(this_week)
        except Exception:  # the model call is a nicety; the list of papers is the email
            overview = None

    subject = f"Research Library: {_plural(len(cards), 'paper')} waiting, {len(keep)} recommended"
    counts = f"{len(cards)} pending · {new} new this week · {going} expire before the next email"
    last_week = f"Last week: {week['kept']} kept, {week['dismissed']} dismissed, {week['expired']} expired unread"
    if app_url:
        footer = f"To keep or dismiss, open the Inbox: {app_url}"
        footer_html = f'To keep or dismiss, open the <a href="{html.escape(app_url)}">Inbox</a>.'
    else:
        footer = f"To keep or dismiss: start the app from the Research Library shortcut, then open the Inbox at {APP_URL}"
        footer_html = ('To keep or dismiss: start the app from the Research Library shortcut, '
                       f'then open the <a href="{APP_URL}">Inbox</a>.')
    shown, hidden = expiring[:MAX_EXPIRING], len(expiring) - MAX_EXPIRING

    def title(c):
        return inbox.clean_title(c.get("title")) or "Untitled"

    def facts(c):
        bits = [short_cite({**c, "title": title(c)}), c.get("topic") or "Unsorted"]
        if inbox.fit_of(c) is not None:
            bits.append(f"fit {inbox.fit_of(c):.2f}")
        return " · ".join(bits + [_days_phrase(c["days_left"])])

    def brief(c):
        bits = [short_cite({**c, "title": title(c)})]
        if inbox.fit_of(c) is not None:
            bits.append(f"fit {inbox.fit_of(c):.2f}")
        return " · ".join(bits)

    # ── Plain text ──
    lines = [counts, ""]
    if overview:
        lines += ["This week in brief", "", overview, ""]
    if keep:
        lines += ["Recommended to keep", ""]
        for c in keep:
            lines += [title(c), "  " + facts(c)]
            if c.get("summary"):
                lines.append("  " + str(c["summary"]))
            if inbox.safe_url(c.get("url")):
                lines.append("  " + inbox.safe_url(c.get("url")))
            lines.append("")
    if fresh:
        lines += ["New this week", ""]
        for topic in sorted(fresh):
            lines.append(topic)
            for c in fresh[topic]:
                lines.append(f"- {title(c)} ({brief(c)})")
                if _first_sentence(c.get("summary")):
                    lines.append("  " + _first_sentence(c.get("summary")))
                if inbox.safe_url(c.get("url")):
                    lines.append("  " + inbox.safe_url(c.get("url")))
            lines.append("")
    if shown:
        lines += ["Expiring before next Saturday", ""]
        lines += [f"- {title(c)} ({_days_phrase(c['days_left'])})" for c in shown]
        if hidden > 0:
            lines.append(f"and {hidden} more")
        lines.append("")
    if by_topic:
        lines += ["Everything else", ""] + [f"- {t}: {n}" for t, n in sorted(by_topic.items())] + [""]
    lines += [last_week, "", footer]
    text = "\n".join(lines)

    # ── HTML ── (every string that came from a paper goes through html.escape)
    e = html.escape

    def linked(c):
        url = inbox.safe_url(c.get("url"))
        return f'<a href="{e(url)}">{e(title(c))}</a>' if url else e(title(c))

    parts = [f"<p>{e(counts)}</p>"]
    if overview:
        parts.append(f"<h3>This week in brief</h3><p>{e(overview)}</p>")
    if keep:
        parts.append("<h3>Recommended to keep</h3>")
        for c in keep:
            summary = f"<br>{e(str(c['summary']))}" if c.get("summary") else ""
            parts.append(f'<p><b>{linked(c)}</b><br><span style="color:#666">{e(facts(c))}</span>{summary}</p>')
    if fresh:
        parts.append("<h3>New this week</h3>")
        for topic in sorted(fresh):
            items = ""
            for c in fresh[topic]:
                line = _first_sentence(c.get("summary"))
                items += (f'<li>{linked(c)} <span style="color:#666">({e(brief(c))})</span>'
                          + (f"<br>{e(line)}" if line else "") + "</li>")
            parts.append(f"<p><b>{e(topic)}</b></p><ul>{items}</ul>")
    if shown:
        items = "".join(f"<li>{linked(c)} ({e(_days_phrase(c['days_left']))})</li>" for c in shown)
        more = f"<p>and {hidden} more</p>" if hidden > 0 else ""
        parts.append(f"<h3>Expiring before next Saturday</h3><ul>{items}</ul>{more}")
    if by_topic:
        items = "".join(f"<li>{e(t)}: {n}</li>" for t, n in sorted(by_topic.items()))
        parts.append(f"<h3>Everything else</h3><ul>{items}</ul>")
    parts.append(f"<p>{e(last_week)}</p>")
    parts.append(f'<p style="color:#666">{footer_html}</p>')
    body = "\n".join(parts)
    page = f'<html><body style="font-family:Segoe UI,Arial,sans-serif;font-size:14px;max-width:720px">{body}</body></html>'

    return {"subject": subject, "text": text, "html": page, "pending": len(cards)}


def send_email(subject: str, text: str, html_body: str, to: str, user: str, password: str,
               smtp_factory=smtplib.SMTP_SSL) -> None:
    msg = EmailMessage()
    msg["Subject"], msg["From"], msg["To"] = subject, user, to
    msg.set_content(text)
    msg.add_alternative(html_body, subtype="html")
    with smtp_factory(SMTP_HOST, SMTP_PORT, timeout=SMTP_TIMEOUT) as smtp:
        smtp.login(user, password)
        smtp.send_message(msg)


def send_weekly(today: date | None = None, dry_run: bool = False, env=None, root: Path | None = None,
                smtp_factory=smtplib.SMTP_SSL, overview_writer=None) -> dict:
    """Build the email and send it. Status is sent, dry_run, nothing_pending or not_configured."""
    env = os.environ if env is None else env
    mail = build_weekly(store.pending_candidates(root), store.load_ledger(root), today or date.today(),
                        app_url=(env.get("PUBLIC_URL") or "").strip() or None, overview_writer=overview_writer)
    if mail is None:
        return {"status": "nothing_pending"}
    if dry_run:
        return {"status": "dry_run", **mail}

    user = (env.get("GMAIL_USER") or "").strip()
    password = "".join((env.get("GMAIL_APP_PASSWORD") or "").split())  # Google shows it in four spaced groups
    missing = [name for name, value in (("GMAIL_USER", user), ("GMAIL_APP_PASSWORD", password)) if not value]
    if missing:
        return {"status": "not_configured", "missing": missing}
    to = (env.get("DIGEST_TO") or "").strip() or user
    send_email(mail["subject"], mail["text"], mail["html"], to, user, password, smtp_factory)
    return {"status": "sent", "to": to, "subject": mail["subject"], "pending": mail["pending"]}
