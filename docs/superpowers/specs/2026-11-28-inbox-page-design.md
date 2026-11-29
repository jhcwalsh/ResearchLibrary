# Inbox page: clear the discovery inbox from the app

*28 November 2026. Short design, approved by James in conversation.*

## Intent

The daily discovery run writes a digest every morning, but the only way to see it is to ask
Claude Desktop "What's new?". James rarely does, so papers expire unread: on 28 November the
ledger held 62 pending, 115 expired, 15 kept and 7 dismissed. An Inbox page in the Streamlit app
puts the pending papers where he already looks, with Keep and Dismiss one click away.

A weekly Saturday-morning email that points at this page is a separate piece of work, designed
after this one.

## Goals

- See every pending paper in the app, newest first, grouped by topic, with the same facts the
  Claude Desktop card shows: title and link, authors, source, date, fit, recommendation, summary,
  why it fits, nearest owned papers.
- Keep or dismiss a paper with one click, and see what happened.
- See how long each paper has before it expires, and how many go at the next run.

## Non-goals

- No change to the daily run, the scoring, the 14-day expiry or the Claude Desktop tools.
- No "consider this link" box and no followed-topics editor on the page. Those stay in Claude
  Desktop.
- No model calls from the page.

## Anti-goals

- A Zotero write James did not click for. Keep is the only write to Zotero and only ever
  follows a click on that paper's Keep button. There is no "keep all".
- Losing the inbox by accident. Bulk dismiss needs a confirm tick.

## Approaches

1. **Call the existing discovery functions from `app.py`** (picked). `store.pending_candidates`,
   `keep.keep_candidates` and `keep.dismiss_candidates` are plain functions already used by the
   Claude Desktop tools, so the page and the tools cannot drift apart.
2. Go through `handlers.handle` and show its text. Rejected: it returns formatted plain text
   for a chat pane, which cannot carry buttons.
3. A separate small app or a static HTML report. Rejected: a second thing to launch, and a
   report cannot keep or dismiss.

## Design

- **Sidebar.** A new "Inbox" mode, second, after "Contents".
- **Header.** "N pending", plus "M expire at the next run" when M > 0. With nothing pending, one
  line saying so and the date of the latest digest.
- **Filters.** Recommendation (keep, maybe, skip, and "none" for cards without one; all on by
  default) and topic (All by default).
- **Cards.** Grouped by topic; groups ordered by their newest paper, papers newest digest first
  then by fit. Each card: title linking to the paper, a facts line (short cite, venue or source,
  published date, fit, recommendation, days left), summary, why it fits, nearest owned papers.
  The same fallbacks as `cards.format_candidate` when there is no summary or no abstract.
- **Keep.** Calls `keep.keep_candidates([id])` with a spinner, then shows the outcome on the
  next render: Zotero key, PDF attached or not, index updated or not. When the index answer is
  `topic_missing` (a paper filed under a topic name from before the 20 November rename) it says
  the paper is in Zotero and will join the app's index at the next `research-admin refresh`.
  Errors show as an error line; the paper stays pending.
- **Dismiss.** Calls `keep.dismiss_candidates([id])`.
- **Dismiss everything shown.** At the foot of the page, disabled until a confirm tick is set;
  dismisses exactly the papers the current filters show.
- **Days left.** A paper expires when the daily run finds its digest more than 14 days old, so
  days left = 14 minus the digest's age in days; 0 means it goes at the next run.

## Code shape

- `src/research_library/discovery/inbox.py`: pure helpers, no Streamlit. `days_left`,
  `inbox_view` (filters, groups, ordering, counts) and `keep_message` (one result dict to a
  sentence and a level).
- The expiry window comes from the existing `run.EXPIRE_DAYS` (14), so the page and the daily
  run cannot disagree.
- `app.py`: the "Inbox" branch renders the view and wires the buttons.
- `tests/test_discovery_inbox.py` covers the helpers offline.

## Left to the builder

- Exact wording and layout of the cards.
- Whether keep outcomes persist for one render or until dismissed by the next action.
