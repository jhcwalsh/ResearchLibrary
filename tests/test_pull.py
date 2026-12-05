"""Tests for `research-admin pull`: copying the Mini's library files to this machine."""
import json
import logging

from research_library import cli, pull

SOURCE = "me@mini.local:apps/papers/cache"


def _fake_scp(remote_files, calls=None):
    """An scp stand-in: 'copies' the named remote files, fails (exit 1) for any other."""
    def run(cmd, **kw):
        if calls is not None:
            calls.append(cmd)
        src, dest = cmd[-2], cmd[-1]
        name = src.rsplit("/", 1)[-1]
        if name not in remote_files:
            return type("R", (), {"returncode": 1, "stderr": "No such file"})()
        with open(dest, "w", encoding="utf-8") as f:
            f.write(remote_files[name])
        return type("R", (), {"returncode": 0, "stderr": ""})()
    return run


GOOD = {"library_index.json": json.dumps({"categories": {"T": {"papers": []}}}), "embeddings.npz": "vectors",
        "pdf_keys.json": "[]"}


def test_pull_copies_each_file_from_the_source_and_replaces_the_local_one(tmp_path):
    (tmp_path / "library_index.json").write_text("old")
    calls = []
    out = pull.pull_cache(SOURCE, dest=tmp_path, run=_fake_scp(GOOD, calls))
    assert out["copied"] == ["library_index.json", "embeddings.npz", "pdf_keys.json"]
    assert "topic_summaries.json" in out["missing"]
    assert json.loads((tmp_path / "library_index.json").read_text())["categories"] == {"T": {"papers": []}}
    assert calls[0][0] == "scp" and calls[0][-2] == SOURCE + "/library_index.json"
    assert not list(tmp_path.glob("*.pull")), "no half-copied files are left behind"


def test_nothing_is_replaced_when_the_index_or_embeddings_cannot_be_copied(tmp_path):
    (tmp_path / "library_index.json").write_text("old")
    (tmp_path / "pdf_keys.json").write_text("old")
    out = pull.pull_cache(SOURCE, dest=tmp_path, run=_fake_scp({"library_index.json": GOOD["library_index.json"],
                                                                "pdf_keys.json": "[]"}))
    assert out["copied"] == [] and "embeddings.npz" in out["error"]
    assert (tmp_path / "library_index.json").read_text() == "old" and (tmp_path / "pdf_keys.json").read_text() == "old"


def test_a_garbled_index_is_not_put_in_place(tmp_path):
    (tmp_path / "library_index.json").write_text("old")
    out = pull.pull_cache(SOURCE, dest=tmp_path, run=_fake_scp({**GOOD, "library_index.json": "<html>login</html>"}))
    assert out["copied"] == [] and "library_index.json" in out["error"]
    assert (tmp_path / "library_index.json").read_text() == "old"


def test_the_command_needs_a_source_and_reports_what_it_copied(monkeypatch, caplog):
    log = logging.getLogger("t")
    args = cli.build_parser().parse_args(["pull"])
    monkeypatch.delenv("PULL_FROM", raising=False)
    assert args.func(args, log) == 1

    monkeypatch.setenv("PULL_FROM", SOURCE)
    seen = {}
    monkeypatch.setattr(pull, "pull_cache", lambda source: seen.update(source=source) or
                        {"copied": ["library_index.json"], "missing": [], "error": None, "papers": 3})
    assert args.func(args, log) == 0 and seen["source"] == SOURCE
    monkeypatch.setattr(pull, "pull_cache", lambda source: {"copied": [], "missing": [], "error": "boom", "papers": None})
    assert args.func(args, log) == 1
