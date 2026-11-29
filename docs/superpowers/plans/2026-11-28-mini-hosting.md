# Research Library on the Mini Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Serve the Streamlit app from the Mac Mini at `papers.lazyeconomist.com`, with the daily run, the inbox and the Saturday email living there, and retire the PC's copy of the inbox.

**Architecture:** One container (`papers`, port 8512, loopback) runs the app with `.cache` bind-mounted from the host. LaunchAgents on the Mini run `research-admin` inside the container for the nightly work and alert by ntfy. The app verifies the Cloudflare Access token itself. A PC-side setting turns the PC's inbox into a pointer to the Mini.

**Tech Stack:** Python 3.12, Streamlit >= 1.37, PyJWT[crypto], Docker (OrbStack), launchd, bash, pytest.

**Spec:** `docs/superpowers/specs/2026-11-28-mini-hosting-design.md`. Hosting rules: `C:\Users\james\PycharmProjects\MacMiniHosting\mac-mini-hosting-runbook2.md`.

## Global Constraints

- Tasks 1 to 6 are code and files in this repo only. **Nothing is pushed, deployed, or run on the Mini, and no Windows task is changed, until James says deploy.** Task 7 is the gated cutover.
- No `.env` is read, printed or written by the builder. James creates the Mini's `.env` himself.
- The package must be installed **editable** in the image (`pip install -e`). `analysis.CACHE_PATH` is `Path(__file__).parent.parent.parent / ".cache"`; a normal install would put the cache in `site-packages/../..` while `app.py` (which imports `src.research_library`) uses `/app/.cache`, and the app and the nightly job would silently use different caches.
- Container: service and container name `papers`; `127.0.0.1:8512:8512`; `restart: unless-stopped`; `env_file: .env`; `TZ=America/Los_Angeles`; bind mount `./cache:/app/.cache`.
- Access check verifies against team domain `lazyeconomist` (`https://lazyeconomist.cloudflareaccess.com/cdn-cgi/access/certs`); the old `white-heart-9f2e` name 404s.
- `AUTH_MODE` unset or `off` leaves the PC's behaviour exactly as it is today.
- Scripts on the Mini use absolute `/usr/local/bin/docker` and `/usr/bin/curl` (launchd does not source `.zprofile`), overridable by `DOCKER` and `CURL` for tests.
- Tests run offline: `.venv\Scripts\python.exe -m pytest -q`. 228 pass before this plan; none may be skipped or deleted to get green.
- No model calls are added except one Haiku call per "consider this link" click.
- Every commit includes `SESSION_NOTES.md` (a hook enforces it).

## Review Focus

- **Cloudflare's certificate endpoint is unreachable or returns junk:** the app must refuse with the plain "not signed in" page, never a traceback and never let the request through. (Test in Task 2.)
- **First boot with an empty cache** (before the one-off copy): Inbox and Archive must show their "nothing yet" lines, not crash. (Test in Task 5.)
- **A digest whose papers have no ledger entry** (a dry run, or a hand-edited file): Archive shows them as "unknown", no KeyError. (Test in Task 5.)
- **`INBOX_MOVED_URL` set on the Mini by mistake:** the nightly job must exit non-zero so ntfy fires, not quietly do nothing. (Test in Task 3.)
- **A Keep click while the 05:30 job is writing the ledger:** both sides load, change and save `seen.json`, so one write can be lost. No test pins this; the reviewer should check that every writer re-reads the ledger immediately before saving and say whether a lock is warranted.

---

### Task 1: A keep does not trigger a rebuild, and one `nightly` command

**Files:**
- Modify: `src/research_library/discovery/keep.py` (`append_to_index`, `_fold_into_index`, the call in `keep_candidates`)
- Modify: `src/research_library/cli.py`
- Test: `tests/test_discovery_keep.py` (add), `tests/test_cli_nightly.py` (create)

**Interfaces:**
- Produces:
  - `append_to_index(paper: dict, topic: str, index_path: Path | None = None, new_in_zotero: bool = True) -> str`. When it returns `"updated"` and `new_in_zotero` is true and the index has a `total_fetched`, that count goes up by one. `keep_candidates` passes `new_in_zotero=(status == "kept")`.
  - `cli._refresh(args, log) -> tuple[int, bool]` (exit code, rebuilt). `cmd_refresh` becomes a wrapper returning the code.
  - `cli.cmd_nightly(args, log) -> int` and the `nightly [--dry-run]` subcommand: `_refresh`; if rebuilt, `cmd_embed(force=True)` then `cmd_contents(force=False)`; then `cmd_discover`. With `--dry-run`: refresh runs with `check=True`, discover with `dry_run=True`. A step that fails (non-zero or an exception, logged in one line) does not stop the later steps; the command returns 1 if any step failed, else 0.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_discovery_keep.py (add)
def test_keep_of_a_new_item_bumps_total_fetched_so_refresh_sees_no_change(tmp_path):
    idx = tmp_path / "library_index.json"
    idx.write_text(json.dumps({"total_fetched": 10, "unique_papers": 9,
                               "categories": {"Risk": {"papers": []}}}), encoding="utf-8")
    paper = {"key": "K1", "title": "T", "authors": [], "year": "2026"}
    assert keep.append_to_index(paper, "Risk", idx) == "updated"
    assert json.loads(idx.read_text(encoding="utf-8"))["total_fetched"] == 11
    assert keep.append_to_index({**paper, "key": "K2"}, "Risk", idx, new_in_zotero=False) == "updated"
    assert json.loads(idx.read_text(encoding="utf-8"))["total_fetched"] == 11
    assert keep.append_to_index(paper, "Risk", idx) == "exists"
    assert json.loads(idx.read_text(encoding="utf-8"))["total_fetched"] == 11
```

```python
# tests/test_cli_nightly.py
import logging
from research_library import cli

def _run(monkeypatch, refresh=(0, False), embed=0, contents=0, discover=0, argv=("nightly",)):
    calls = []
    monkeypatch.delenv("INBOX_MOVED_URL", raising=False)
    monkeypatch.setattr(cli, "_refresh", lambda a, log: (calls.append(("refresh", a.check)), refresh)[1])
    monkeypatch.setattr(cli, "cmd_embed", lambda a, log: (calls.append(("embed", a.force)), embed)[1])
    monkeypatch.setattr(cli, "cmd_contents", lambda a, log: (calls.append(("contents", a.force)), contents)[1])
    monkeypatch.setattr(cli, "cmd_discover", lambda a, log: (calls.append(("discover", a.dry_run)), discover)[1])
    args = cli.build_parser().parse_args(list(argv))
    return args.func(args, logging.getLogger("t")), calls

def test_unchanged_library_goes_straight_to_discover(monkeypatch):
    assert _run(monkeypatch) == (0, [("refresh", False), ("discover", False)])

def test_rebuilt_library_is_embedded_and_summarised_before_discover(monkeypatch):
    code, calls = _run(monkeypatch, refresh=(0, True))
    assert code == 0 and calls == [("refresh", False), ("embed", True), ("contents", False), ("discover", False)]

def test_a_failed_refresh_still_runs_discover_and_reports_failure(monkeypatch):
    code, calls = _run(monkeypatch, refresh=(1, False))
    assert code == 1 and calls[-1] == ("discover", False)

def test_dry_run_only_checks_and_writes_nothing(monkeypatch):
    assert _run(monkeypatch, argv=("nightly", "--dry-run")) == (0, [("refresh", True), ("discover", True)])

def test_a_step_that_raises_is_a_failure_not_a_traceback(monkeypatch):
    monkeypatch.delenv("INBOX_MOVED_URL", raising=False)
    monkeypatch.setattr(cli, "_refresh", lambda a, log: (0, False))
    monkeypatch.setattr(cli, "cmd_discover", lambda a, log: (_ for _ in ()).throw(RuntimeError("boom")))
    args = cli.build_parser().parse_args(["nightly"])
    assert args.func(args, logging.getLogger("t")) == 1
```

- [ ] **Step 2: Run to verify they fail.** `.venv\Scripts\python.exe -m pytest tests/test_discovery_keep.py tests/test_cli_nightly.py -q`. Expected: the new keep test fails on `total_fetched == 11`; the nightly tests fail on the unknown `nightly` subcommand.
- [ ] **Step 3: Implement** the three interfaces. Add `nightly` to the module docstring list.
- [ ] **Step 4: Run the whole suite.** Expected: 234 passed.
- [ ] **Step 5: Commit.**

### Task 2: The app checks the Cloudflare Access token

**Files:**
- Create: `src/research_library/access.py`
- Modify: `app.py` (immediately after `st.set_page_config`), `pyproject.toml`, `.env.example`
- Test: `tests/test_access.py`

**Interfaces:**
- Produces:
  - `pyproject.toml` extra `app = ["streamlit>=1.37", "pyjwt[crypto]>=2.8"]`. Install it into the PC venv with `.venv\Scripts\python.exe -m pip install -e ".[app,pdf,dev]"`.
  - `access.decode_cloudflare(token: str, aud: str, team: str, key_for=None) -> dict`: verifies an RS256 token with audience `aud` and issuer `https://{team}.cloudflareaccess.com`; `key_for(token)` returns the public key and defaults to a `jwt.PyJWKClient` on `https://{team}.cloudflareaccess.com/cdn-cgi/access/certs`, one client cached per team. Raises on any failure.
  - `access.access_problem(headers, env, decode=decode_cloudflare) -> str | None`: `None` means let the request through. `AUTH_MODE` unset, empty or `off` → `None`. `cloudflare` → a message when `CF_ACCESS_AUD` is empty, when the `Cf-Access-Jwt-Assertion` header (looked up case-insensitively) is missing, or when `decode` raises anything at all. Any other `AUTH_MODE` value → a message (fail closed). Team comes from `CF_ACCESS_TEAM_DOMAIN`, default `lazyeconomist`.
  - `app.py`: `problem = access_problem(st.context.headers, os.environ)`; if set, `st.error(problem)` and `st.stop()` before anything else renders.
  - `.env.example`: `AUTH_MODE`, `CF_ACCESS_AUD`, `CF_ACCESS_TEAM_DOMAIN`, each with a one-line comment; `AUTH_MODE` shown as `off`.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_access.py
import time
import jwt, pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from research_library import access

KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
ISS = "https://lazyeconomist.cloudflareaccess.com"

def _token(aud="AUD1", iss=ISS, exp_in=300, key=KEY):
    return jwt.encode({"aud": [aud], "iss": iss, "exp": int(time.time()) + exp_in, "email": "x@example.org"},
                      key, algorithm="RS256")

def _decode(token, aud="AUD1"):
    return access.decode_cloudflare(token, aud, "lazyeconomist", key_for=lambda t: KEY.public_key())

def test_a_good_token_is_accepted():
    assert _decode(_token())["email"] == "x@example.org"

@pytest.mark.parametrize("token", [
    _token(aud="OTHER-APP"), _token(iss="https://evil.cloudflareaccess.com"), _token(exp_in=-60),
    _token(key=rsa.generate_private_key(public_exponent=65537, key_size=2048)), "not-a-token"])
def test_a_bad_token_is_refused(token):
    with pytest.raises(Exception):
        _decode(token)

def test_an_unsigned_token_is_refused():
    with pytest.raises(Exception):
        _decode(jwt.encode({"aud": ["AUD1"], "iss": ISS, "exp": int(time.time()) + 300}, None, algorithm="none"))

OK = lambda token, aud, team: {"email": "x@example.org"}
ENV = {"AUTH_MODE": "cloudflare", "CF_ACCESS_AUD": "AUD1"}

def test_off_or_unset_lets_everything_through():
    assert access.access_problem({}, {}) is None
    assert access.access_problem({}, {"AUTH_MODE": "off"}) is None

def test_cloudflare_mode_needs_a_verified_token():
    assert access.access_problem({"cf-access-jwt-assertion": "t"}, ENV, decode=OK) is None
    assert access.access_problem({"Cf-Access-Jwt-Assertion": "t"}, ENV, decode=OK) is None
    assert access.access_problem({}, ENV, decode=OK)
    assert access.access_problem({"Cf-Access-Jwt-Assertion": "t"}, {"AUTH_MODE": "cloudflare"}, decode=OK)

def test_fails_closed_when_verification_blows_up_or_the_mode_is_misspelt():
    def unreachable(token, aud, team):
        raise OSError("certs endpoint unreachable")
    assert access.access_problem({"Cf-Access-Jwt-Assertion": "t"}, ENV, decode=unreachable)
    assert access.access_problem({"Cf-Access-Jwt-Assertion": "t"}, {**ENV, "AUTH_MODE": "cloudfare"}, decode=OK)

def test_decode_is_told_the_audience_and_team():
    seen = []
    access.access_problem({"Cf-Access-Jwt-Assertion": "tok"}, {**ENV, "CF_ACCESS_TEAM_DOMAIN": "other"},
                          decode=lambda *a: seen.append(a) or {})
    assert seen == [("tok", "AUD1", "other")]
```

- [ ] **Step 2: Install the extra, run to verify they fail** on `cannot import name 'access'`.
- [ ] **Step 3: Implement.** In `decode_cloudflare` pass `algorithms=["RS256"]`, `audience=aud`, `issuer=...` and `options={"require": ["exp", "aud", "iss"]}` to `jwt.decode`.
- [ ] **Step 4: Run the whole suite.** Expected: 245 passed (11 new; the parametrised test counts 5).
- [ ] **Step 5: See it in the browser on the PC.** With `AUTH_MODE` unset the app loads as before. Start a second copy with `AUTH_MODE=cloudflare` and `CF_ACCESS_AUD=x` set in that process's environment only, on port 8599: it must show only the refusal. Stop the second copy.
- [ ] **Step 6: Commit.**

### Task 3: The PC's inbox points at the Mini

**Files:**
- Modify: `src/research_library/discovery/store.py`, `src/research_library/discovery/handlers.py`, `src/research_library/cli.py`, `app.py` (Inbox branch), `.env.example`
- Test: `tests/test_inbox_moved.py`

**Interfaces:**
- Produces:
  - `store.moved_message(env=None) -> str | None`: `"The inbox now lives on the Mini: <url>"` when `INBOX_MOVED_URL` is set and not blank in `env` (default `os.environ`), else `None`.
  - `handlers.handle`: for any of the six `TOOL_NAMES`, returns the moved message and calls nothing else when it is set.
  - `cli`: `cmd_discover`, `cmd_weekly` and `cmd_nightly` log the message as an error and return 1 when it is set, before doing anything.
  - `app.py`: Inbox mode (and Archive in Task 5) shows the message with `st.info` and renders nothing else of the page.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_inbox_moved.py
import logging
import pytest
from research_library import cli
from research_library.discovery import handlers, store

URL = "https://papers.lazyeconomist.com"

def test_no_message_unless_the_setting_is_filled_in():
    assert store.moved_message({}) is None and store.moved_message({"INBOX_MOVED_URL": "  "}) is None
    assert store.moved_message({"INBOX_MOVED_URL": URL}) == f"The inbox now lives on the Mini: {URL}"

@pytest.mark.parametrize("tool", sorted(handlers.TOOL_NAMES))
def test_every_inbox_tool_points_at_the_mini_and_does_nothing(monkeypatch, tool):
    monkeypatch.setenv("INBOX_MOVED_URL", URL)
    for name in ("keep_candidates", "dismiss_candidates", "consider_reference"):
        monkeypatch.setattr(f"research_library.discovery.keep.{name}",
                            lambda *a, **k: pytest.fail(f"{name} must not be called"))
    monkeypatch.setattr("research_library.discovery.store.save_follow",
                        lambda *a, **k: pytest.fail("follow settings must not be written"))
    assert handlers.handle(tool, {"ids": ["x"], "all": True, "reference": "10.1/x", "follow": ["A"]}) == \
        f"The inbox now lives on the Mini: {URL}"

@pytest.mark.parametrize("argv", [["discover"], ["weekly"], ["nightly"]])
def test_admin_commands_refuse_loudly(monkeypatch, argv):
    monkeypatch.setenv("INBOX_MOVED_URL", URL)
    monkeypatch.setattr("research_library.discovery.run.discover", lambda **k: pytest.fail("must not run"))
    monkeypatch.setattr("research_library.discovery.weekly.send_weekly", lambda **k: pytest.fail("must not send"))
    monkeypatch.setattr(cli, "_refresh", lambda a, log: pytest.fail("must not refresh"))
    args = cli.build_parser().parse_args(argv)
    assert args.func(args, logging.getLogger("t")) == 1
```

- [ ] **Step 2: Run to verify they fail** (`moved_message` missing).
- [ ] **Step 3: Implement.** Existing tests that call these commands must clear `INBOX_MOVED_URL` if they could inherit it; `tests/conftest.py` gets an autouse fixture that deletes it from the environment (create the file if there is none).
- [ ] **Step 4: Run the whole suite.** Expected: 255 passed.
- [ ] **Step 5: Commit.**

### Task 4: "Consider a link" on the Inbox page, and the email links to the public address

**Files:**
- Modify: `src/research_library/discovery/inbox.py`, `src/research_library/discovery/weekly.py`, `app.py` (top of the Inbox branch), `.env.example`
- Test: `tests/test_discovery_inbox.py`, `tests/test_discovery_weekly.py` (add)

**Interfaces:**
- Produces:
  - `inbox.consider(reference: str, consider_reference=None) -> tuple[str, str]` (level, text). Blank reference → `("error", "Paste a DOI, arXiv or SSRN link first.")`. Calls `keep.consider_reference(reference)` (imported inside the function, injectable for tests). Owned → `("info", "Already in the library: <title> (Zotero <key>)")`, the bracket only when there is a key. Otherwise → `("success", "Added to today's inbox: <title>")`. `LookupError` → `("error", str(exc))`. Any other exception → `("error", "Could not look that reference up: <Type>: <message>")`. Titles go through `clean_title`.
  - `app.py`: above the filters, a `st.form("consider", clear_on_submit=True)` with a text input "Consider a link" and a submit button; on submit, a spinner, `inbox.consider(...)`, the result stored in `st.session_state["inbox_messages"]`, `st.rerun()`. The form shows even when nothing is pending.
  - `weekly.build_weekly(cands, ledger, today, app_url: str | None = None)`: with `app_url` the text footer is `"To keep or dismiss, open the Inbox: <app_url>"` and the HTML footer links "Inbox" to it; without it both are as today. `send_weekly` passes `(env.get("PUBLIC_URL") or "").strip() or None`.
  - `.env.example`: `PUBLIC_URL`, commented.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_discovery_inbox.py (add)
def test_consider_reports_each_outcome_in_one_line():
    def boom(ref): raise RuntimeError("timeout")
    def unknown(ref): raise LookupError("Nothing found for that reference.")
    assert inbox.consider("  ")[0] == "error"
    assert inbox.consider("10.1/x", lambda r: {"id": "a", "title": "New &amp; Good"}) == \
        ("success", "Added to today's inbox: New & Good")
    assert inbox.consider("10.1/x", lambda r: {"owned": True, "title": "Old", "zotero_key": "ZK"}) == \
        ("info", "Already in the library: Old (Zotero ZK)")
    assert inbox.consider("10.1/x", lambda r: {"owned": True, "title": "Old"}) == ("info", "Already in the library: Old")
    assert inbox.consider("10.1/x", unknown) == ("error", "Nothing found for that reference.")
    assert inbox.consider("10.1/x", boom) == ("error", "Could not look that reference up: RuntimeError: timeout")
```

```python
# tests/test_discovery_weekly.py (add)
def test_public_address_replaces_the_localhost_footer(tmp_path):
    mail = weekly.build_weekly([_c("k", "2026-11-27")], {}, TODAY, app_url="https://papers.example.org")
    assert "open the Inbox: https://papers.example.org" in mail["text"] and "localhost" not in mail["text"]
    assert '<a href="https://papers.example.org">Inbox</a>' in mail["html"] and "localhost" not in mail["html"]
    _seed(tmp_path, [_c("k", "2026-11-27")])
    out = weekly.send_weekly(today=TODAY, env={"PUBLIC_URL": " https://papers.example.org "}, root=tmp_path, dry_run=True)
    assert "https://papers.example.org" in out["text"]
```

- [ ] **Step 2: Run to verify they fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the whole suite.** Expected: 257 passed.
- [ ] **Step 5: See the form on the Inbox page in Chrome.** Do not submit a link: it calls a model and writes to the live inbox.
- [ ] **Step 6: Commit.**

### Task 5: Archive page

**Files:**
- Modify: `src/research_library/discovery/inbox.py`, `app.py` (sidebar radio, `render_inbox_card`, new `elif mode == "Archive":` after Inbox)
- Test: `tests/test_discovery_inbox.py` (add)

**Interfaces:**
- Produces:
  - `inbox.first_nonempty(dates: list[str], load_digest) -> str | None`: the first date in `dates` whose digest has anything in `candidates` or `sent`; if none has, `dates[0]`; `None` for an empty list.
  - `inbox.archive_view(digest: dict, ledger: dict, today: date) -> dict` returning `{"date", "stats", "cards"}`. Cards are the digest's `candidates` then `sent`, one per id (the later copy wins), each with `digest` set to the digest's date, `days_left`, `status` (the ledger entry's status, or `"unknown"` when the id is not in the ledger), `decided_on` (first 10 characters of the ledger entry's `date`, or `""`) and `zotero_key` (or `None`). A paper whose ledger entry names a *different* digest date keeps the ledger's status. Ordered by topic name, then fit descending. `stats` is the digest's `stats` or `{}`.
  - `render_inbox_card(cand, papers_by_key, status: str = "pending")`: buttons only when `status == "pending"`; otherwise a caption: "Kept 25 Nov · Zotero KEY", "Dismissed 25 Nov", "Expired 25 Nov", or "Not in the inbox record" for unknown. Button keys gain a prefix argument so Inbox and Archive cannot collide.
  - Sidebar: "Archive" directly after "Inbox". The page: moved message if set (Task 3); "No digests yet." when there are none; a `st.selectbox` of dates defaulting to `first_nonempty`; a caption from stats ("arXiv 6 · SSRN 66 · OpenAlex 1 fetched · 70 new · 4 shown"; whatever keys are present); then cards grouped by topic; "Nothing cleared the bar that day." when a digest has no cards.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_discovery_inbox.py (add)
def test_archive_marks_each_paper_with_what_happened_to_it():
    digest = {"date": "2026-11-25", "stats": {"new": 3},
              "candidates": [_c("a", "x", topic="Risk", fit=0.5), _c("b", "x", topic="PE", fit=0.9),
                             _c("c", "x", topic="Risk", fit=0.8)],
              "sent": [_c("d", "x", topic="PE", fit=0.1), _c("a", "x", topic="Risk", fit=0.5, title="sent again")]}
    ledger = {"a": {"status": "pending", "date": "2026-11-25T13:30:00+00:00", "digest": "2026-11-25"},
              "b": {"status": "kept", "date": "2026-11-26T18:00:00+00:00", "digest": "2026-11-25", "zotero_key": "ZK"},
              "c": {"status": "expired", "date": "2026-12-10T13:30:00+00:00", "digest": "2026-11-25"}}
    v = inbox.archive_view(digest, ledger, TODAY)
    assert v["date"] == "2026-11-25" and v["stats"] == {"new": 3}
    assert [c["id"] for c in v["cards"]] == ["b", "d", "c", "a"]
    by = {c["id"]: c for c in v["cards"]}
    assert (by["b"]["status"], by["b"]["decided_on"], by["b"]["zotero_key"]) == ("kept", "2026-11-26", "ZK")
    assert by["a"]["status"] == "pending" and by["a"]["title"] == "sent again" and by["a"]["days_left"] == 11
    assert by["c"]["status"] == "expired"
    assert (by["d"]["status"], by["d"]["decided_on"], by["d"]["zotero_key"]) == ("unknown", "", None)
    assert all(c["digest"] == "2026-11-25" for c in v["cards"])

def test_archive_copes_with_an_empty_day_and_an_empty_cache():
    assert inbox.archive_view({"date": "2026-11-28"}, {}, TODAY) == {"date": "2026-11-28", "stats": {}, "cards": []}
    days = {"2026-11-28": {"candidates": [], "sent": []}, "2026-11-27": {"candidates": []},
            "2026-11-26": {"candidates": [{"id": "x"}]}}
    assert inbox.first_nonempty(list(days), days.get) == "2026-11-26"
    assert inbox.first_nonempty(["2026-11-28", "2026-11-27"], days.get) == "2026-11-28"
    assert inbox.first_nonempty([], days.get) is None
    assert inbox.first_nonempty(["2026-11-20"], days.get) == "2026-11-20"   # the file is missing: load gives None
```

- [ ] **Step 2: Run to verify they fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the whole suite.** Expected: 259 passed.
- [ ] **Step 5: See it in Chrome** on the PC: Archive defaults to 26 Nov (the latest day with papers), shows the paper kept on 28 Nov with its Zotero key and no buttons, and 28 Nov shows "Nothing cleared the bar that day."
- [ ] **Step 6: Commit.**

### Task 6: Container and Mini job files

**Files:**
- Create: `Dockerfile`, `docker-compose.yml`, `.dockerignore`, `deploy/job.sh`, `deploy/backup.sh`, `deploy/com.lazyeconomist.papers.daily.plist`, `deploy/com.lazyeconomist.papers.weekly.plist`, `deploy/com.lazyeconomist.papers.backup.plist`, `deploy/README.md`
- Modify: `.gitignore` (add `cache/`, `logs/`, `.jobs.env`), `.gitattributes` (create if missing: `*.sh text eol=lf`, `*.plist text eol=lf`, `Dockerfile text eol=lf`), `README.md` (a short "On the Mini" section pointing at `deploy/README.md`)
- Test: `tests/test_deploy_job_script.py`

**Interfaces:**
- Produces:

```dockerfile
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-cache-dir -e ".[app,pdf]"
COPY app.py ./
CMD ["streamlit", "run", "app.py", "--server.port=8512", "--server.address=0.0.0.0", "--server.headless=true"]
```

```yaml
services:
  papers:
    build: .
    container_name: papers
    restart: unless-stopped
    env_file: .env
    environment:
      TZ: America/Los_Angeles
    ports:
      - "127.0.0.1:8512:8512"     # the tunnel route points at localhost:8512
    volumes:
      - ./cache:/app/.cache
```

  - `.dockerignore`: `.venv`, `__pycache__`, `.git`, `.env`, `.cache`, `cache`, `logs`, `tests`, `docs`, `.superpowers`.
  - `deploy/job.sh <task> <research-admin arguments...>`: `APP_DIR` default `$HOME/apps/papers`; log `$APP_DIR/logs/<task>.log`; a lock directory `$APP_DIR/logs/<task>.lock` made with `mkdir` and removed on exit, and if it already exists the script logs "already running" and exits 0 without running anything; runs `"$DOCKER" exec papers research-admin "$@"` with output appended to the log; on a non-zero exit, posts to `https://ntfy.sh/<NTFY_TOPIC>` (topic read from `$APP_DIR/.jobs.env`) with title `papers <task> failed`, the last 20 log lines as the body, and exits with the same code; with no topic it logs that no push was sent. `DOCKER` and `CURL` default to `/usr/local/bin/docker` and `/usr/bin/curl`.
  - `deploy/backup.sh`: `rsync -a --delete "$APP_DIR/cache/" "$HOME/Dropbox/backups/papers/current/"`, same log, lock and ntfy behaviour under the task name `backup`.
  - Plists (user LaunchAgents, `StartCalendarInterval`): daily 05:30 → `job.sh daily nightly`; Saturday (Weekday 6) 07:00 → `job.sh weekly weekly`; daily 04:30 → `backup.sh`. Each has `StandardOutPath`/`StandardErrorPath` under `~/apps/papers/logs/` written as absolute `/Users/jameswalsh/...` paths.
  - `deploy/README.md`: first deploy, the Mini `.env` template (key names only, with where each value comes from), the Cloudflare tunnel route and Access application steps with the menu names from the runbook (including "create the policy from inside the application flow" and where the AUD tag is), the one-off cache copy, installing the three LaunchAgents, the checks in Task 7, and rollback.

- [ ] **Step 1: Write the failing test** `tests/test_deploy_job_script.py`: skipped when `bash` is not on PATH. It builds a temp `APP_DIR` with stub `docker` and `curl` scripts that record their arguments to files and exit with a code read from an env var, then runs `bash deploy/job.sh daily nightly --dry-run` and asserts:
  - stub docker exits 0 → script exits 0; docker was called with `exec papers research-admin nightly --dry-run`; curl was not called; `logs/daily.log` exists; `logs/daily.lock` is gone.
  - stub docker exits 3, `.jobs.env` holds `NTFY_TOPIC=abc` → script exits 3; curl's recorded arguments contain `ntfy.sh/abc` and `papers daily failed`.
  - stub docker exits 3, no `.jobs.env` → script exits 3; curl not called; the log says no push was sent.
  - `logs/daily.lock` already exists → script exits 0; docker not called.
- [ ] **Step 2: Run to verify it fails** (no `deploy/job.sh`).
- [ ] **Step 3: Write the files above.**
- [ ] **Step 4: Check them.** `bash -n deploy/job.sh deploy/backup.sh`; `python -c "import plistlib,glob; [plistlib.load(open(f,'rb')) for f in glob.glob('deploy/*.plist')]"`; `git ls-files --eol deploy Dockerfile` shows `i/lf` for every script and plist. Whole suite: expected 263 passed (4 new), or 259 with 4 skipped if bash is missing, in which case say so.
- [ ] **Step 5: Commit.** The image itself is first built on the Mini in Task 7; say plainly that it has not been built.

### Task 7: Cutover (only when James says deploy)

Not code. Each step names who does it. Stop at the first step that does not check out.

- [ ] **7.1 (builder)** Push `master`. Re-check the port on the Mini with the runbook's `lsof` loop; if 8512 is taken, stop and ask.
- [ ] **7.2 (builder)** On the Mini: `git clone` into `~/apps/papers`, `mkdir -p cache logs`.
- [ ] **7.3 (James)** Create `~/apps/papers/.env` from the template in `deploy/README.md`, with `AUTH_MODE=cloudflare` and `PUBLIC_URL=https://papers.lazyeconomist.com`; leave `CF_ACCESS_AUD` until 7.5. Create `~/apps/papers/.jobs.env` with the ntfy topic.
- [ ] **7.4 (builder)** `docker compose up -d --build`. Check: `curl -sI http://localhost:8512/_stcore/health` answers 200; `docker exec papers python -c "from research_library.analysis import CACHE_PATH; print(CACHE_PATH)"` prints `/app/.cache/library_index.json`; `docker exec papers date` shows Pacific time.
- [ ] **7.5 (James, dashboard)** Tunnel route `papers` → `localhost:8512` (HTTP); Access application `papers` with his email Allow policy; copy the AUD tag into `.env`; builder restarts the container.
- [ ] **7.6 (builder)** From outside Access (a plain `curl https://papers.lazyeconomist.com`): a redirect to the Cloudflare login, never the app.
- [ ] **7.7 (builder, after that morning's PC run)** Disable the Windows tasks "ResearchLibrary Discover" and "ResearchLibrary Weekly"; copy the PC's `.cache` to the Mini as `~/apps/papers/cache` with the container stopped, exactly as `deploy/README.md` step 5 says (it changed after review; `AUTH_MODE` also now comes from `docker-compose.yml`, not `.env`, and `cache/` is not created by hand in 7.2); James adds `INBOX_MOVED_URL=https://papers.lazyeconomist.com` to the PC's `.env`.
- [ ] **7.8 (builder)** On the Mini: `docker exec papers research-admin refresh --check`, then `docker exec papers research-admin discover --dry-run`, then `docker exec papers research-admin weekly --dry-run`. Then copy the three plists to `~/Library/LaunchAgents` and `launchctl bootstrap` them; `launchctl kickstart` the backup job and check `~/Dropbox/backups/papers/current/`.
- [ ] **7.9 (James, on the phone)** Sign in; Inbox shows the same pending count the PC had; dismiss one; keep one and see it arrive in desktop Zotero; Archive shows both with their new status.
- [ ] **7.10 (builder)** On the PC, confirm Claude Desktop's "What's new?" and the local Inbox page both say the inbox moved. Add port 8512 and the three jobs to the runbook tables. Session notes, including what a nightly run costs on a day the library changed, checked against current pricing.
- [ ] **Rollback:** remove `INBOX_MOVED_URL` on the PC, re-enable the two Windows tasks, copy `~/apps/papers/cache/discovery/` back over the PC's `.cache/discovery/`.
