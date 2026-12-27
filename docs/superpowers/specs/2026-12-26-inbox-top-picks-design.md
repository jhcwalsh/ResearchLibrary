# Top picks: rank the inbox by what James keeps

*26 December 2026. Full design. James asked for rules that highlight the papers most likely
to interest him, asked for them to be drafted from his history, and said the four rules and
the three tiers below match his sense of what he keeps. Everything else is my call unless
marked (James).*

## Intent

Discovery shows about 100 papers a week and about as many expire unread. James cannot read
100, and nothing tells him which 30 to open first. He has now kept or dismissed 227 papers,
which is enough evidence to sort the rest: mark the likely keeps, fold the unlikely ones away.

## Goals

- Every pending paper gets an interest score and one of three tiers: **top pick**, **middle**,
  **low**.
- The Inbox page, the Saturday email and the Claude Desktop inbox all lead with top picks and
  fold the low tier away.
- The weekly "read these" list drops from about 100 to about 30.
- The score says why, in one short line per paper, so a wrong call is easy to spot.
- The main rule learns: every keep or dismiss changes later scores, with no retraining step.
- A command reports how well the tiers have matched his decisions, so drift is visible.

## Non-goals

- Changing which papers the nightly run picks. It still shows up to 15 a night by fit; the
  rules only rank what it shows. (All 227 decisions are on papers the run already picked, so
  the rules are untested on the 900 a week it passes over. That is a later project.)
- Changing the 14-day expiry, or dismissing anything automatically.
- New model calls. The score uses what is already stored on each paper.
- A trained model or a new dependency. Numpy, which is already used, is enough.

## Anti-goals

- Hiding a paper so that it cannot be found. Low-tier papers stay one click away and are
  counted wherever they are folded.
- A score nobody can explain. No rule may be added without a line in the reasons.
- Rules that silently stop applying when topics are renamed (`refresh --retopic`).

## Evidence

From the Mini's ledger and digests on 26 December: 92 kept, 135 dismissed (expired papers
left out: unread is not unwanted). Each paper was scored using only decisions made before it;
the first 60 decisions only seed the history, leaving 167 scored.

| Tier | Papers | He kept |
|---|---|---|
| Top pick (3 points or more) | 44 | 64% |
| Middle | 49 | 37% |
| Low (under 0.5 points) | 74 | 12% |
| All 167 | | 33% |

The top tier holds 51% of everything he kept. On their own: likeness to past decisions sorts
best, then Haiku's verdict, the source and the topic, each about equally.

Caveats to carry into the build:

- The source and topic rules and the two cut-offs were chosen after looking at all 227
  decisions, so expect new papers to sort somewhat worse than this table.
- 102 of the 135 dismissals came in one 12-minute sitting, most likely through "Dismiss
  everything shown" after he had kept what he wanted. They are counted as real dismissals
  (he had the list in front of him), but they are weaker evidence than a single dismissal.

## Approaches

1. **Points from a few readable rules, one of them learned** (picked). Three fixed rules plus
   "like what you've kept". Explains itself, needs no training step, and tested as well as
   anything else tried.
2. A fitted model (logistic regression on the same signals plus wording). Rejected: on 227
   decisions it sorted no better (the wording signal added nothing), and it cannot say why
   in a line.
3. Ask Haiku to score each paper against a written description of his taste. Rejected for
   now: a model call per paper, and Haiku's existing verdict was the weakest of the useful
   signals. Worth another look if the rules plateau.
4. Simply show fewer papers a night. Rejected: it cuts the pile without choosing better; the
   run's fit score was the weakest signal of all for what he keeps.

## Design

### The score

A new module, `src/research_library/discovery/taste.py`, pure functions, no I/O.
`interest(cand, decided, follow)` returns `{"points": float, "tier": str, "reasons": [str]}`.
`decided` is the list of past kept and dismissed candidates (each with its stored `vector`
and its status). Points are the sum of four rules:

| Rule | Points |
|---|---|
| **Like what you've kept.** Take the 10 decided papers most similar to this one (cosine on the stored vectors). `share` is the similarity-weighted share of those that were kept; `base` is the share of all decided papers that were kept. Points are `8 × (share − base)`, limited to between −2 and +2. Zero when the paper has no vector, or until there are 20 decisions with at least 5 of each kind. | −2 to +2 |
| **Haiku's verdict.** `recommendation` is "keep". | +2 |
| | "skip": −1 |
| **Source.** A journal (venue is not arXiv, not SSRN, not blank). | +2 |
| | arXiv `q-fin.PM` or `cs.AI`: +1 |
| | arXiv `q-fin.MF`, `q-fin.ST`, `q-fin.CP`, `q-fin.PR`, any `math.*`, any `stat.*`: −2 |
| **Topic lean.** The paper's topic contains a phrase in `lean_up`. | +1 |
| | contains a phrase in `lean_down`: −1 |

Tiers: **top** at 3 points or more, **low** under 0.5, **middle** between.

`lean_up` and `lean_down` are new follow settings (in `store.DEFAULTS`, so `follow.json` can
override them), matched as case-insensitive phrases inside the topic name so that they
survive a rename that keeps the key words:

- `lean_up`: "Asset Allocation", "Private Equity", "Private Credit", "Pension", "Endowment"
- `lean_down`: "Generative", "Topological", "Crypto", "Reinforcement", "Portfolio Construction"

The multiplier (8), the neighbour count (10), the two cut-offs and the source lists are named
constants at the top of `taste.py`.

Reasons are short phrases, strongest first, at most three shown, for example
"like 7 of 10 similar papers you kept · JPM · Haiku: keep" or
"like papers you dismissed · arXiv maths section".

### Details settled after review (my calls)

- **What counts as decided:** a ledger entry with status kept or dismissed whose digest entry
  has a vector. Entries without a vector are left out everywhere, including `base` and the
  20-decision gate. A keep of a paper Zotero already held still counts as a keep: he pressed
  Keep. (The Evidence table was built exactly this way, from each digest's `candidates`.)
- **Only the paper being scored supplies a topic, a venue and a verdict.** Decided papers
  contribute their vector and their status, nothing else, so an old topic name on a decided
  paper does not matter.
- **A paper with no vector** is still tiered by the other three rules. The source rule reads
  `venue` only, whatever `source` says.
- **Bulk weight** applies the same way to `share` and to `base`: a bulk dismissal is half a
  dismissal in both.
- **Order within a tier:** points, highest first; then newest digest; then fit. The email's
  cap of 30 cuts this order.
- **Replay order for `research-admin taste`:** by the ledger entry's `date`, which for a
  decided paper is when it was decided. The first 60 decisions seed the history and are not
  scored, as in the Evidence table; with fewer than 80 decisions the command says there is
  too little history and prints the pending tier counts only.
- **Claude Desktop:** `get_new_papers` gains an optional `tier` argument ("top", "middle",
  "low" or "all"). With none given it shows top and middle in full and the low tier as
  counts, with a line saying `tier="low"` lists them.

### When it is computed

At view time, not at the nightly run, so a decision made at 9am changes what the page shows
at 9:05. `store.decided_candidates(root)` returns the kept and dismissed candidates by
joining the ledger to the digests. A paper sent in through "Consider a link" is included if
its digest entry has a vector. The app caches this by the ledger file's modification time;
the email and the Desktop tool just call it.

The nightly run adds one log line after selecting, for example "tiers: 4 top, 6 middle,
5 low", using the same function.

### Where it shows

**Inbox page.** A "Top picks" section first, across all topics, best first. Then the middle
tier grouped by topic as now. Then one closed expander, "34 less likely papers", holding the
low tier grouped by topic. Each card gains a small tier label and its reasons line. A new
"Tier" filter sits beside the existing two. "Dismiss everything shown" keeps working on
exactly what is shown; papers inside the closed expander count as shown, and the tick's
wording says how many of them are low tier.

```
41 pending · 6 expire at the next run
[Recommendation v] [Topic v] [Tier v]

Top picks (11)
  ★ Paper title                               Strategic Asset Allocation · 9 days left
    like 8 of 10 similar papers you kept · JPM · Haiku: keep
    [Keep] [Dismiss]
  ...
Factor Investing & Asset Pricing (4)
  ...
> 19 less likely papers
```

**Saturday email.** The "Recommended to keep" section (Haiku's verdict, 95 papers on
26 December) is replaced by "Top picks", listed in full with link, reasons and first
sentence of the summary, best first, capped at 30 with "and N more in the Inbox". The middle
tier keeps the one-line-per-paper treatment "New this week" has now. The low tier is a count
per topic only. Subject becomes "Research Library: 12 top picks, 199 waiting". This also
shrinks the email, which had grown to 257 KB.

**Claude Desktop** (`cards.format_inbox`, used by `get_new_papers`). Top picks first, each
card labelled with tier and reasons; low tier summarised as counts with a line saying how to
ask for them.

### Checking it keeps working

`research-admin taste` prints the Evidence table recomputed from the current ledger (each
decision scored only with earlier ones), plus how many pending papers sit in each tier. No
model calls, no writes.

### Bulk dismissals

`keep.dismiss_candidates` gains a `bulk` flag, set by "Dismiss everything shown" and by the
Desktop tool's dismiss-all, and stored on the ledger entry (`"bulk": true`). The score counts
bulk dismissals at half weight in the "like what you've kept" rule. Past entries carry no
flag and count in full.

## Testing

- `taste.py`: each rule on its own, the cold-start cases, the tier cut-offs, reasons order,
  topic phrases surviving a rename, a paper with no vector.
- `inbox_view`, `build_weekly`, `format_inbox`: top picks first, low tier folded and counted,
  nothing lost (every pending paper appears in exactly one place).
- `research-admin taste` on a small made-up ledger.
- The Inbox page seen in a browser, and the email read with `weekly --dry-run`.

## Left to the builder

- How the Streamlit cache is keyed and where the helper lives.
- Exact wording of reasons and labels, within the examples above.
- Whether `decided_candidates` reads every digest or only those the ledger points at.

## Later, not now

- Use the score in the nightly pick itself, once there are decisions on papers it would have
  chosen differently.
- Revisit the cut-offs and the source and topic lists after another 200 decisions, using
  `research-admin taste`.
