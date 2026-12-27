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
MAX_TOP = 30  # top picks listed in full; the rest are counted and left to the Inbox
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
                 overview_writer=None, decided: list[dict] | None = None, follow: dict | None = None) -> dict | None:
    """Subject, plain text and HTML for the week's email, or None when nothing is pending.

    Papers are sorted by how likely James is to want them (`taste`, against `decided`, the papers
    he has already kept or dismissed): top picks in full, the middle a line each by topic, the
    least likely as counts. Every pending paper is in exactly one of the three.
    `app_url` is the app's public address (the Mini); without it the footer explains the PC route.
    `overview_writer`, given this week's new papers, returns the "This week in brief" paragraph;
    if it is missing, fails or returns nothing, the email is built without that section.
    """
    view = inbox.inbox_view(cands, today, decided=decided, follow=follow)
    cards = [c for _topic, group in view["groups"] for c in group]
    if not cards:
        return None

    top = view["top"]
    listed, more = top[:MAX_TOP], max(0, len(top) - MAX_TOP)
    middle = sorted(view["middle_groups"], key=lambda g: g[0])
    low = sorted((topic, len(group)) for topic, group in view["low_groups"])
    new = sum(1 for c in cards if c["days_left"] > inbox.EXPIRE_DAYS - WEEK)
    going = sum(1 for c in cards if c["days_left"] < WEEK)
    week = _last_week(ledger, today)
    this_week = [c for c in cards if c["days_left"] > inbox.EXPIRE_DAYS - WEEK]
    overview = None
    if overview_writer and this_week:
        try:
            overview = overview_writer(this_week)
        except Exception:  # the model call is a nicety; the list of papers is the email
            overview = None

    if top:
        subject = f"Research Library: {len(top)} top pick{'s' if len(top) != 1 else ''}, {len(cards)} waiting"
    else:
        subject = f"Research Library: {len(cards)} waiting, no top picks"
    counts = f"{len(cards)} pending · {new} new this week · {going} expire before the next email"
    last_week = f"Last week: {week['kept']} kept, {week['dismissed']} dismissed, {week['expired']} expired unread"
    more_line = f"and {more} more in the Inbox"
    low_line = "Counted here, listed in the Inbox:"
    if app_url:
        footer = f"To keep or dismiss, open the Inbox: {app_url}"
        footer_html = f'To keep or dismiss, open the <a href="{html.escape(app_url)}">Inbox</a>.'
    else:
        footer = f"To keep or dismiss: start the app from the Research Library shortcut, then open the Inbox at {APP_URL}"
        footer_html = ('To keep or dismiss: start the app from the Research Library shortcut, '
                       f'then open the <a href="{APP_URL}">Inbox</a>.')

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
        if c["days_left"] < WEEK:
            bits.append(_days_phrase(c["days_left"]))
        return " · ".join(bits)

    def why(c):
        return " · ".join(((c.get("interest") or {}).get("reasons") or [])[:3])

    # ── Plain text ──
    lines = [counts, ""]
    if overview:
        lines += ["This week in brief", "", overview, ""]
    if listed:
        lines += ["Top picks", ""]
        for c in listed:
            lines += [title(c), "  " + facts(c)]
            if why(c):
                lines.append("  " + why(c))
            if _first_sentence(c.get("summary")):
                lines.append("  " + _first_sentence(c.get("summary")))
            if inbox.safe_url(c.get("url")):
                lines.append("  " + inbox.safe_url(c.get("url")))
            lines.append("")
        if more:
            lines += [more_line, ""]
    if middle:
        lines += ["Worth a look", ""]
        for topic, group in middle:
            lines.append(topic)
            for c in group:
                lines.append(f"- {title(c)} ({brief(c)})")
                if _first_sentence(c.get("summary")):
                    lines.append("  " + _first_sentence(c.get("summary")))
                if inbox.safe_url(c.get("url")):
                    lines.append("  " + inbox.safe_url(c.get("url")))
            lines.append("")
    if low:
        lines += ["Less likely", "", low_line] + [f"- {t}: {n}" for t, n in low] + [""]
    lines += [last_week, "", footer]
    text = "\n".join(lines)

    # ── HTML ── (every string that came from a paper goes through html.escape)
    e = html.escape
    grey = 'style="color:#666"'

    def linked(c):
        url = inbox.safe_url(c.get("url"))
        return f'<a href="{e(url)}">{e(title(c))}</a>' if url else e(title(c))

    parts = [f"<p>{e(counts)}</p>"]
    if overview:
        parts.append(f"<h3>This week in brief</h3><p>{e(overview)}</p>")
    if listed:
        parts.append("<h3>Top picks</h3>")
        for c in listed:
            reasons = f"<br><span {grey}>{e(why(c))}</span>" if why(c) else ""
            line = _first_sentence(c.get("summary"))
            summary = f"<br>{e(line)}" if line else ""
            parts.append(f"<p><b>{linked(c)}</b><br><span {grey}>{e(facts(c))}</span>{reasons}{summary}</p>")
        if more:
            parts.append(f"<p>{e(more_line)}</p>")
    if middle:
        parts.append("<h3>Worth a look</h3>")
        for topic, group in middle:
            items = ""
            for c in group:
                line = _first_sentence(c.get("summary"))
                items += (f"<li>{linked(c)} <span {grey}>({e(brief(c))})</span>"
                          + (f"<br>{e(line)}" if line else "") + "</li>")
            parts.append(f"<p><b>{e(topic)}</b></p><ul>{items}</ul>")
    if low:
        items = "".join(f"<li>{e(t)}: {n}</li>" for t, n in low)
        parts.append(f"<h3>Less likely</h3><p {grey}>{e(low_line)}</p><ul>{items}</ul>")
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
                        app_url=(env.get("PUBLIC_URL") or "").strip() or None, overview_writer=overview_writer,
                        decided=store.decided_candidates(root), follow=store.load_follow(root))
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
