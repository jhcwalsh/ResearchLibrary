"""Unified admin CLI for ResearchLibrary.

Subcommands:
    refresh   Rebuild the library index if Zotero paper count changed
    embed     Recompute Voyage embeddings from the cached index
    links     Regenerate paper_index.md
    contents  Write cited topic summaries for the app's Contents page
    discover  Find new arXiv and SSRN papers in followed topics and write the daily digest
    weekly    Email what is waiting in the discovery inbox (Saturday mornings)
    taste     Report how well the inbox's top, middle and low tiers have matched past decisions
    nightly   Refresh the library if Zotero changed, then run discover (the Mini's daily job)
    pdfs      Record which papers have a PDF in Zotero (for the app's "has a PDF" filter)
    fulltext  Read and embed the text of PDFs not yet in the full-text search store
    pull      Copy the Mini's library files (index, embeddings, PDF text) to this machine
    evalsearch  Score the search ranking on a saved set of questions (--make writes the set)
    download  Attempt to fetch PDFs for items missing attachments
    abstracts Fill in missing abstracts from the published record or the paper's own PDF (dry run by default)
    all       Run refresh, embed, links, contents in order

Run `research-admin <command> --help` for per-subcommand options.
"""
import argparse
import json
import logging
import sys
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(override=True)

from .analysis import CACHE_PATH as INDEX_CACHE_PATH


BASE_DIR = Path(__file__).parent.parent.parent
LOG_PATH = INDEX_CACHE_PATH.parent / "refresh_log.txt"


def _setup_logging() -> logging.Logger:
    INDEX_CACHE_PATH.parent.mkdir(exist_ok=True)
    # Paper titles carry Greek letters and the like; a cp1252 Windows console
    # can't encode them, so show a "?" there. The log file keeps them (UTF-8).
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s  %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        handlers=[
            logging.StreamHandler(sys.stdout),
            logging.FileHandler(LOG_PATH, encoding="utf-8"),
        ],
        force=True,
    )
    # The Anthropic SDK logs every request at INFO through httpx; that is noise here.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    return logging.getLogger("research-admin")


# ── Helpers ────────────────────────────────────────────────────────────────────

def _get_current_paper_count() -> int:
    """Fetch total non-attachment items from Zotero (no pagination)."""
    from .zotero_client import get_client
    zot = get_client()
    zot.items(limit=1, itemType="-attachment || note")
    return int(zot.request.headers.get("Total-Results", 0))


def _cached_total() -> int | None:
    if INDEX_CACHE_PATH.exists():
        return json.loads(INDEX_CACHE_PATH.read_text(encoding="utf-8")).get("total_fetched")
    return None


def _cached_generated_at() -> str | None:
    if INDEX_CACHE_PATH.exists():
        return json.loads(INDEX_CACHE_PATH.read_text(encoding="utf-8")).get("generated_at")
    return None


# ── Subcommands ───────────────────────────────────────────────────────────────

def cmd_refresh(args, log: logging.Logger) -> int:
    return _refresh(args, log)[0]


def _refresh(args, log: logging.Logger) -> tuple[int, bool]:
    """(exit code, whether the index was rebuilt)."""
    from .analysis import build_index

    try:
        current = _get_current_paper_count()
    except Exception as e:
        log.error(f"Could not reach Zotero API: {e}")
        return 1, False

    cached_count = _cached_total()
    cached_at = _cached_generated_at()

    if cached_count is None:
        log.info(f"No existing index. Current library: {current} items.")
    else:
        log.info(f"Cached index: {cached_count} items (built {cached_at[:19].replace('T', ' ')})")
        log.info(f"Current library: {current} items")

    if args.check:
        if cached_count is None:
            log.info("Status: no index exists — run `research-admin refresh` to build one.")
        elif current != cached_count:
            log.info(f"Status: {current - cached_count:+d} items since last build — rebuild recommended.")
        else:
            log.info("Status: index is up to date.")
        return 0, False

    retopic = getattr(args, "retopic", False)
    should_rebuild = args.force or retopic or cached_count is None or current != cached_count
    if not should_rebuild:
        log.info("Library unchanged — skipping rebuild.")
        return 0, False

    reason = ("new topic list" if retopic else "forced" if args.force
              else ("no cache" if cached_count is None else f"{cached_count} -> {current}"))
    log.info(f"Rebuilding index ({reason})...")
    index = build_index(progress_callback=log.info, retopic=retopic)
    log.info(
        f"Index rebuilt: {index['unique_papers']} unique papers, "
        f"{len(index['categories'])} categories, "
        f"{index['duplicates_removed']} duplicates removed."
    )
    return 0, True


def cmd_embed(args, log: logging.Logger) -> int:
    from .embeddings import build_embeddings, EMBEDDINGS_PATH

    if EMBEDDINGS_PATH.exists() and not args.force:
        log.info(f"Embeddings already exist at {EMBEDDINGS_PATH}. Use --force to rebuild.")
        return 0

    try:
        result = build_embeddings(progress=log.info)
    except FileNotFoundError as e:
        log.error(str(e))
        return 1
    log.info(
        f"Embeddings built: {result['paper_count']} papers, "
        f"{result['category_count']} categories → {result['path']}"
    )
    return 0


def cmd_links(args, log: logging.Logger) -> int:
    from .links import generate_links
    try:
        result = generate_links()
    except FileNotFoundError as e:
        log.error(str(e))
        return 1
    log.info(
        f"Wrote {result['written']}: {result['total_papers']} papers "
        f"({result['direct_links']} direct, {result['scholar_links']} Scholar)"
    )
    return 0


def cmd_contents(args, log: logging.Logger) -> int:
    from .contents import build_topic_summaries
    try:
        result = build_topic_summaries(force=args.force, progress=log.info)
    except FileNotFoundError as e:
        log.error(str(e))
        return 1
    log.info(f"Topic summaries: {result['written']} written, {result['skipped']} unchanged"
             + (f", failed: {', '.join(result['failed'])}" if result["failed"] else ""))
    return 1 if result["failed"] else 0


def cmd_pdfs(args, log: logging.Logger) -> int:
    from .pdfs import refresh_pdf_keys
    log.info(f"PDFs: {refresh_pdf_keys()} papers have a PDF in Zotero.")
    return 0


def cmd_fulltext(args, log: logging.Logger) -> int:
    """Bring the full-text store up to date: only papers it has not read cost anything."""
    from .analysis import load_cached_index
    from .fulltext import build_fulltext, pdf_attachments
    from .pdfs import _fetch_attachments
    index = load_cached_index()
    if not index:
        log.error("Full text: no library index. Run `research-admin refresh` first.")
        return 1
    keys = [p["key"] for c in index["categories"].values() for p in c["papers"]]
    out = build_fulltext(keys, pdf_attachments(_fetch_attachments()), limit=args.limit, progress=log.info)
    log.info(f"Full text: {out['added']} papers added, {out['no_text']} with no text in Zotero, "
             f"{out['failed']} failed, {out['removed']} removed; store holds {out['papers']} papers, "
             f"{out['chunks']} passages.")
    return 1 if out["failed"] else 0


def cmd_evalsearch(args, log: logging.Logger) -> int:
    """Where does the paper each question came from land, with and without the PDF text?"""
    from . import search_eval as se
    from .analysis import load_cached_index
    from .embeddings import load_embeddings
    from .fulltext import load_fulltext
    index, emb, store = load_cached_index(), load_embeddings(), load_fulltext()
    if not (index and emb and store):
        log.error("Search check: needs the index, the embeddings and the PDF text store.")
        return 1
    questions = se.load_questions()
    if args.make or questions is None:
        log.info(f"Search check: writing {args.make or 60} questions with Haiku...")
        questions = se.make_questions(index, store, se.ask_haiku, n=args.make or 60)
        se.save_questions(questions)
    rows = se.evaluate(questions, index, emb, store)
    for source in ("abstract", "pdf", None):
        part = [r for r in rows if source is None or r["source"] == source]
        label = {"abstract": "from abstracts", "pdf": "from PDF passages", None: "all"}[source]
        for mode in ("rank_abstract", "rank_pdf"):
            s = se.summarise([r[mode] for r in part])
            how = "abstracts only" if mode == "rank_abstract" else "with PDF text "
            log.info(f"Search check: questions {label:<18} searched {how}: top1 {s['top1']}/{s['questions']}, "
                     f"top5 {s['top5']}, top10 {s['top10']}, MRR {s['mrr']}")
    return 0


def cmd_pull(args, log: logging.Logger) -> int:
    import os
    from . import pull
    source = (os.environ.get("PULL_FROM") or "").strip()
    if not source:
        log.error("Pull: set PULL_FROM in .env to the Mini's cache folder, as user@host:folder (see .env.example).")
        return 1
    out = pull.pull_cache(source)
    if out["error"]:
        log.error(f"Pull: {out['error']}. Nothing was replaced.")
        return 1
    log.info(f"Pull: copied {', '.join(out['copied'])}; the library now has {out['papers']} papers."
             + (f" Not on the Mini: {', '.join(out['missing'])}." if out["missing"] else "")
             + (f" {out['briefings']} briefings copied." if out.get("briefings") is not None else "")
             + " Restart Claude Desktop to use it.")
    if out.get("briefings_error"):
        log.error(f"Pull: {out['briefings_error']}.")
        return 1
    return 0


def cmd_briefing(args, log: logging.Logger) -> int:
    import os
    from .briefings import build
    if (os.environ.get("PULL_FROM") or "").strip():
        log.error("Briefing: this machine holds a copy of the library (PULL_FROM is set), and the next pull would "
                  "remove a briefing built here. Build it on the Mini: the Briefings page of the web app, or "
                  "`docker exec papers research-admin briefing \"...\"` there.")
        return 1
    out = build.build_briefing(args.topic, refresh=args.refresh, progress=lambda msg: log.info(f"Briefing: {msg}"))
    status = out.get("status")
    if status == "exists":
        log.info("Briefing: already written; add --refresh to rebuild it.\n")
        out = out["briefing"]
    elif status == "busy":
        log.error("Briefing: a build of this topic is already running.")
        return 1
    elif status == "nothing":
        log.info(f"Briefing: the library has nothing close to this ({out['relevant']} papers bear on it). Nothing was built.")
        return 0
    elif status == "failed":
        log.error(f"Briefing: failed: {out['error']}")
        for r in out.get("removed") or []:
            log.error(f"  removed: {r['text']} ({r['reason']})")
        return 1
    print(build.quick_text(out))
    cost = (out.get("usage") or {}).get("cost_usd")
    if status == "fresh" and cost is not None:
        log.info(f"Briefing: cost ${cost:.2f}.")
    return 0


def cmd_briefings(args, log: logging.Logger) -> int:
    from datetime import datetime
    from .briefings import store
    index = store.load_index()
    if not index:
        log.info("Briefings: none yet.")
        return 0
    for slug, e in sorted(index.items(), key=lambda kv: kv[1].get("built_at") or "", reverse=True):
        state = store.effective_status(e, datetime.now())
        built = (e.get("built_at") or "never built")[:10]
        log.info(f"{e.get('topic', slug)}  [{slug}]  {built}, {e.get('papers', 0)} papers"
                 + ("" if state == "fresh" else f", last build {state}"))
    return 0


def _inbox_moved(log: logging.Logger) -> bool:
    """True, with one error line, on a machine whose inbox has moved to the Mini."""
    from .discovery import store
    moved = store.moved_message()
    if moved:
        log.error(f"{moved} (INBOX_MOVED_URL is set here, so this command does nothing on this machine.)")
    return bool(moved)


def cmd_discover(args, log: logging.Logger) -> int:
    from .discovery import run as discovery_run
    if _inbox_moved(log):
        return 1
    try:
        result = discovery_run.discover(days=args.days, force_queries=args.force_queries,
                                        dry_run=args.dry_run, progress=log.info)
    except FileNotFoundError as e:
        log.error(str(e))
        return 1
    fetched = ", ".join(f"{src} {n}" for src, n in result["fetched"].items())
    topics = ", ".join(f"{t} {n}" for t, n in result["by_topic"].items()) or "none"
    tail = "dry run, nothing written" if args.dry_run else f"{result['expired']} expired; digest {result['digest']}"
    log.info(f"Discovery: fetched {fetched}; {result['new']} new; {result['shown']} shown ({topics}); {tail}")
    return 0


def cmd_weekly(args, log: logging.Logger) -> int:
    from .discovery import weekly
    if _inbox_moved(log):
        return 1
    try:
        result = weekly.send_weekly(dry_run=args.dry_run, overview_writer=weekly.write_overview)
    except Exception as e:  # SMTP refusals and network errors: one line, not a traceback
        log.error(f"Weekly email failed: {type(e).__name__}: {e}")
        return 1
    status = result["status"]
    if status == "not_configured":
        log.error(f"Weekly email not sent: set {', '.join(result['missing'])} in .env (see .env.example).")
        return 1
    if status == "nothing_pending":
        log.info("Weekly email: nothing pending, so nothing sent.")
    elif status == "dry_run":
        log.info(f"Weekly email (dry run, not sent)\nSubject: {result['subject']}\n\n{result['text']}")
    else:
        log.info(f"Weekly email sent to {result['to']}: {result['subject']}")
    return 0


def cmd_taste(args, log: logging.Logger) -> int:
    """Read-only check on the inbox tiers: replay past decisions, then count what is pending now."""
    from .discovery import store, taste
    if _inbox_moved(log):
        return 1
    decided, follow = store.decided_candidates(), store.load_follow()
    result = taste.replay(decided, follow)
    if result is None:
        needs = taste.SEED_DECISIONS + taste.MIN_SCORED
        log.info(f"Too little history to check the tiers yet ({len(decided)} decisions; needs {needs}).")
    else:
        rows = [(t, result["tiers"][t]["papers"], result["tiers"][t]["kept"]) for t in taste.TIERS]
        rows.append(("all", result["scored"], result["kept"]))
        lines = [f"Tiers against past decisions: {result['scored']} decisions scored, each using only the ones before it"]
        for name, papers, kept in rows:
            share = f"{round(100 * kept / papers)}%" if papers else "-"
            lines.append(f"  {name:<8}{papers:>4} papers {kept:>4} kept {share:>5}")
        log.info("\n".join(lines))
    ranked = taste.rank(store.pending_candidates(), decided, follow)
    now = {t: sum(1 for c in ranked if c["interest"]["tier"] == t) for t in taste.TIERS}
    log.info(f"Pending now: {now['top']} top, {now['middle']} middle, {now['low']} low")
    return 0


def cmd_nightly(args, log: logging.Logger) -> int:
    """The Mini's daily job: refresh, embed and summarise only after a rebuild, note which papers
    have a PDF, read any new PDFs for full-text search, then discover.

    A failed step is logged and the later steps still run; the exit code says whether any failed.
    """
    if _inbox_moved(log):
        return 1
    dry = args.dry_run
    failed = []

    def step(name, fn):
        try:
            result = fn()
        except Exception as e:  # one line in the log, and the remaining steps still get their turn
            log.error(f"Nightly: {name} failed: {type(e).__name__}: {e}")
            failed.append(name)
            return None
        code = result[0] if isinstance(result, tuple) else result
        if code:
            failed.append(name)
        return result

    refreshed = step("refresh", lambda: _refresh(
        argparse.Namespace(force=False, check=dry, retopic=False), log))
    if refreshed and refreshed[0] == 0 and refreshed[1]:
        step("embed", lambda: cmd_embed(argparse.Namespace(force=True), log))
        step("contents", lambda: cmd_contents(argparse.Namespace(force=False), log))
    if not dry:
        step("pdfs", lambda: cmd_pdfs(argparse.Namespace(), log))
        step("fulltext", lambda: cmd_fulltext(argparse.Namespace(limit=None), log))
    step("discover", lambda: cmd_discover(
        argparse.Namespace(days=None, force_queries=False, dry_run=dry), log))

    if failed:
        log.error(f"Nightly: failed steps: {', '.join(failed)}")
        return 1
    log.info("Nightly: done.")
    return 0


def cmd_download(args, log: logging.Logger) -> int:
    from .downloads import download_missing
    try:
        result = download_missing(dry_run=not args.download, limit=args.limit, progress=log.info)
    except ImportError as e:
        log.error(str(e))
        return 1
    log.info(
        f"Done: {result['needed_pdf']} needed PDFs; "
        f"{result['attached']} attached, {result['failed']} failed "
        f"(dry_run={result['dry_run']})"
    )
    return 0


def cmd_abstracts(args, log: logging.Logger) -> int:
    """Plan the abstract backfill (the default, which writes nothing to Zotero) or apply the saved plan."""
    import os
    from . import abstracts

    def say(msg):
        log.info(f"Abstracts: {msg}")

    if args.apply:
        plan = abstracts.load_plan()
        if plan is None:
            log.error("Abstracts: no plan yet. Run `research-admin abstracts` first and read what it proposes.")
            return 1
        out = abstracts.apply_plan(plan, summaries=args.summaries, progress=say)
        say(f"wrote {out['abstracts']} abstracts and {out['dois']} DOIs to Zotero; {out['held']} summaries held back "
            f"(add --summaries to write them), {out['unchanged']} already filled, {out['failed']} failed.")
        if out["log"]:
            say(f"what was set is listed in {out['log']}.")
            say("search will not see the new abstracts until the index is rebuilt. Where the index is built (the Mini): "
                "`research-admin refresh --force`, then `research-admin embed --force`. Then `research-admin pull` on the PC.")
        return 1 if out["failed"] else 0

    from .zotero_client import get_all_papers
    client = None
    if not args.no_pdf:
        import anthropic
        client = anthropic.Anthropic()
    papers = get_all_papers()
    todo = abstracts.blank_abstracts(papers)
    if args.limit is not None:
        todo = todo[:args.limit]
    say(f"{len(todo)} papers to look up ({len(papers)} records in Zotero). Nothing will be written to Zotero.")
    plan = abstracts.build_plan(papers, abstracts.load_openings() if client else {}, client=client,
                                mailto=(os.environ.get("UNPAYWALL_EMAIL") or "").strip(), limit=args.limit, progress=say)
    path = abstracts.save_plan(plan)
    c = abstracts.plan_counts(plan)
    say(f"{c['published']} published abstracts found, {c['pdf-abstract']} copied from the paper's PDF, "
        f"{c['pdf-summary']} summaries written from the PDF, {c['skipped']} papers with nothing; {c['dois']} DOIs found.")
    for f in plan["flags"]:
        say(f"check {f['key']} ({f['title'][:60]}): {f['flag']}")
    if c["openalex_unanswered"]:
        say(f"OpenAlex did not answer for {c['openalex_unanswered']} papers, so some abstracts it holds were missed; "
            "running this again later picks them up.")
    say(f"plan saved to {path}. Read it, then `research-admin abstracts --apply` "
        "(add --summaries to write the summaries as well).")
    return 0


def cmd_all(args, log: logging.Logger) -> int:
    refresh_args = argparse.Namespace(force=args.force, check=False)
    rc = cmd_refresh(refresh_args, log)
    if rc:
        return rc
    rc = cmd_embed(argparse.Namespace(force=True), log)
    if rc:
        return rc
    rc = cmd_links(argparse.Namespace(), log)
    if rc:
        return rc
    return cmd_contents(argparse.Namespace(force=False), log)


# ── Entry point ───────────────────────────────────────────────────────────────

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="research-admin", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    p_refresh = sub.add_parser("refresh", help="Rebuild the index if paper count changed")
    group = p_refresh.add_mutually_exclusive_group()
    group.add_argument("--force", action="store_true", help="Rebuild unconditionally")
    group.add_argument("--check", action="store_true", help="Only report status")
    group.add_argument("--retopic", action="store_true",
                       help="Rebuild and work out the topic list from scratch (topics stay fixed otherwise)")
    p_refresh.set_defaults(func=cmd_refresh)

    p_embed = sub.add_parser("embed", help="Compute Voyage embeddings from the cached index")
    p_embed.add_argument("--force", action="store_true", help="Recompute even if cache exists")
    p_embed.set_defaults(func=cmd_embed)

    p_links = sub.add_parser("links", help="Regenerate paper_index.md")
    p_links.set_defaults(func=cmd_links)

    p_contents = sub.add_parser("contents", help="Write cited topic summaries for the Contents page")
    p_contents.add_argument("--force", action="store_true", help="Rewrite every topic, not just changed ones")
    p_contents.set_defaults(func=cmd_contents)

    p_discover = sub.add_parser("discover", help="Find new arXiv and SSRN papers in followed topics and write the daily digest")
    p_discover.add_argument("--days", type=int, default=None, help="Look back this many days instead of since the last run")
    p_discover.add_argument("--force-queries", action="store_true", help="Rewrite the per-topic search phrases")
    p_discover.add_argument("--dry-run", action="store_true", help="Fetch and score but write nothing and skip summaries")
    p_discover.set_defaults(func=cmd_discover)

    p_weekly = sub.add_parser("weekly", help="Email what is waiting in the discovery inbox")
    p_weekly.add_argument("--dry-run", action="store_true", help="Print the email and send nothing")
    p_weekly.set_defaults(func=cmd_weekly)

    p_taste = sub.add_parser("taste", help="Report how well the inbox tiers have matched past keep and dismiss decisions")
    p_taste.set_defaults(func=cmd_taste)

    p_pdfs = sub.add_parser("pdfs", help="Record which papers have a PDF in Zotero")
    p_pdfs.set_defaults(func=cmd_pdfs)

    p_fulltext = sub.add_parser("fulltext", help="Read and embed PDFs not yet in the full-text store")
    p_fulltext.add_argument("--limit", type=int, default=None, help="Read at most N papers this run")
    p_fulltext.set_defaults(func=cmd_fulltext)

    p_eval = sub.add_parser("evalsearch", help="Score the search ranking on a saved set of questions")
    p_eval.add_argument("--make", type=int, default=None, metavar="N",
                        help="Write a fresh set of N questions with Haiku first (default set: 60)")
    p_eval.set_defaults(func=cmd_evalsearch)

    p_pull = sub.add_parser("pull", help="Copy the Mini's library files to this machine")
    p_pull.set_defaults(func=cmd_pull)

    p_briefing = sub.add_parser("briefing", help="Build a checked briefing on a topic from the library (calls Claude)")
    p_briefing.add_argument("topic", help="The question or topic, in quotes")
    p_briefing.add_argument("--refresh", action="store_true", help="Rebuild a briefing that already exists")
    p_briefing.set_defaults(func=cmd_briefing)

    p_briefings = sub.add_parser("briefings", help="List the stored briefings")
    p_briefings.set_defaults(func=cmd_briefings)

    p_nightly = sub.add_parser("nightly", help="Refresh if Zotero changed, then discover (the Mini's daily job)")
    p_nightly.add_argument("--dry-run", action="store_true", help="Only check the library and dry-run discover")
    p_nightly.set_defaults(func=cmd_nightly)

    p_download = sub.add_parser("download", help="Try to fetch missing PDFs from Zotero items")
    p_download.add_argument("--download", action="store_true", help="Actually attach PDFs (default is dry-run)")
    p_download.add_argument("--limit", type=int, default=None, help="Max items to process")
    p_download.set_defaults(func=cmd_download)

    p_abstracts = sub.add_parser("abstracts", help="Fill in missing abstracts (dry run unless --apply)")
    p_abstracts.add_argument("--apply", action="store_true", help="Write the saved plan to Zotero")
    p_abstracts.add_argument("--summaries", action="store_true",
                             help="With --apply: also write the summaries made for papers that print no abstract")
    p_abstracts.add_argument("--limit", type=int, default=None, help="Max papers to look up")
    p_abstracts.add_argument("--no-pdf", action="store_true",
                             help="Published records only: do not read the PDFs (no Claude calls)")
    p_abstracts.set_defaults(func=cmd_abstracts)

    p_all = sub.add_parser("all", help="Run refresh, embed, links and contents in order")
    p_all.add_argument("--force", action="store_true", help="Force rebuild even if paper count unchanged")
    p_all.set_defaults(func=cmd_all)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    log = _setup_logging()
    return args.func(args, log)


if __name__ == "__main__":
    sys.exit(main())
