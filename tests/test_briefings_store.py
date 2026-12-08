"""Tests for the briefings store: slugs, files, the building lock and forgiving lookup."""
from datetime import datetime, timedelta

import numpy as np
import pytest

from research_library.briefings import store

NOW = datetime(2026, 12, 7, 9, 0)


def _briefing(topic="Momentum crashes", vec=(1.0, 0.0), **extra):
    return {"slug": store.slugify(topic), "topic": topic, "aliases": [], "question_vector": list(vec),
            "built_at": "2026-12-07T09:00:00", "status": "fresh",
            "provenance": {"library_keys": ["A", "B"], "relevant_keys": ["A", "B"], "pdf_keys": ["A"]}, **extra}


def test_slugify():
    assert store.slugify("Momentum crashes!") == "momentum-crashes"
    assert store.slugify("  What about  CTAs & trend? ") == "what-about-ctas-trend"
    assert store.slugify("???") == "briefing"


def test_save_and_load_round_trip_and_index_entry(tmp_path):
    store.save_briefing(_briefing(), root=tmp_path)
    assert store.load_briefing("momentum-crashes", root=tmp_path)["topic"] == "Momentum crashes"
    entry = store.load_index(root=tmp_path)["momentum-crashes"]
    assert entry["status"] == "fresh" and entry["papers"] == 2 and entry["pdf_papers"] == 1
    assert "question_vector" in entry  # kept in the index so lookup does not open every file
    assert store.load_briefing("nope", root=tmp_path) is None


def test_a_second_build_is_refused_until_the_first_is_stale(tmp_path):
    assert store.mark_building("x", "X", NOW, root=tmp_path) is True
    assert store.mark_building("x", "X", NOW + timedelta(minutes=5), root=tmp_path) is False
    assert store.mark_building("x", "X", NOW + timedelta(minutes=16), root=tmp_path) is True


def test_effective_status_times_out_a_build(tmp_path):
    store.mark_building("x", "X", NOW, root=tmp_path)
    store.mark_step("x", "drafting", root=tmp_path)
    entry = store.load_index(root=tmp_path)["x"]
    assert entry["step"] == "drafting"
    assert store.effective_status(entry, NOW + timedelta(minutes=1)) == "building"
    assert store.effective_status(entry, NOW + timedelta(minutes=16)) == "failed"


def test_mark_failed_records_the_error(tmp_path):
    store.mark_building("x", "X", NOW, root=tmp_path)
    store.mark_failed("x", "boom", root=tmp_path)
    entry = store.load_index(root=tmp_path)["x"]
    assert entry["status"] == "failed" and entry["error"] == "boom"


def test_a_failed_rebuild_keeps_the_stored_briefing_readable(tmp_path):
    store.save_briefing(_briefing(), root=tmp_path)
    store.mark_building("momentum-crashes", "Momentum crashes", NOW, root=tmp_path)
    store.mark_failed("momentum-crashes", "boom", root=tmp_path)
    assert store.load_briefing("momentum-crashes", root=tmp_path)["status"] == "fresh"


def test_find_by_slug_alias_and_fragment(tmp_path):
    store.save_briefing(_briefing(aliases=["momo crash risk"]), root=tmp_path)
    store.save_briefing(_briefing("Retirement glidepaths", vec=(0.0, 1.0)), root=tmp_path)
    assert store.find("momentum crashes", root=tmp_path)[0] == "momentum-crashes"
    assert store.find("Momo Crash Risk", root=tmp_path)[0] == "momentum-crashes"
    assert store.find("glidepaths", root=tmp_path)[0] == "retirement-glidepaths"


def test_find_by_similarity_respects_the_floor(tmp_path):
    store.save_briefing(_briefing(), root=tmp_path)
    store.save_briefing(_briefing("Retirement glidepaths", vec=(0.0, 1.0)), root=tmp_path)
    near = lambda q: np.array([0.95, 0.31])
    far = lambda q: np.array([0.70, 0.714])  # 0.714 to the nearest: under the 0.80 floor
    assert store.find("why do winners reverse", root=tmp_path, embed_query=near)[0] == "momentum-crashes"
    slug, nearest = store.find("something else entirely", root=tmp_path, embed_query=far)
    assert slug is None and [n["slug"] for n in nearest] == ["retirement-glidepaths", "momentum-crashes"]
    assert set(nearest[0]) == {"slug", "topic", "built_at"}


def test_find_survives_a_failed_embedding(tmp_path):
    store.save_briefing(_briefing(), root=tmp_path)

    def broken(q):
        raise RuntimeError("no key")

    assert store.find("unrelated words", root=tmp_path, embed_query=broken) == (None, [])


def test_find_ignores_briefings_that_never_finished(tmp_path):
    store.mark_building("x", "Momentum crashes", NOW, root=tmp_path)
    assert store.find("momentum crashes", root=tmp_path)[0] is None


def test_index_updates_from_many_threads_are_all_kept(tmp_path):
    import threading

    def work(i):
        for n in range(15):
            store.mark_building(f"slug-{i}", f"Topic {i}", NOW, root=tmp_path)
            store.mark_step(f"slug-{i}", f"step {n}", root=tmp_path)

    threads = [threading.Thread(target=work, args=(i,)) for i in range(6)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    index = store.load_index(root=tmp_path)
    assert sorted(index) == [f"slug-{i}" for i in range(6)]
    assert all(e["step"] == "step 14" for e in index.values())
    assert not (tmp_path / "index.lock").exists()


def test_a_lock_left_by_a_dead_process_is_taken_over(tmp_path):
    tmp_path.mkdir(exist_ok=True)
    lock = tmp_path / "index.lock"
    lock.write_text("dead")
    import os
    old = datetime.now().timestamp() - 120
    os.utime(lock, (old, old))
    assert store.mark_building("x", "X", NOW, root=tmp_path) is True
