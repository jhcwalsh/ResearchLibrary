"""The Paper Map page's HTML. Behaviour is checked in a browser; these pin the wiring."""
from research_library.mapview import render_map_html

GRAPH = {"nodes": [{"key": "A", "title": "Alpha", "cite": "Doe 2020", "topic": "T", "degree": 1, "url": "https://example.org/a"},
                   {"key": "B", "title": "Beta", "cite": "Roe 2021", "topic": "T", "degree": 1, "url": "https://example.org/b"}],
         "edges": [{"source": "A", "target": "B", "weight": 0.8}], "stats": {}}


def test_a_click_holds_a_papers_links_and_no_longer_opens_it():
    html = render_map_html(GRAPH)
    click = html.split('.on("click", (ev, n) =>')[1].split("\n")[0]
    assert "pinned" in click and "window.open" not in click
    assert 'id="pin"' in html, "the held paper needs a bar with its link and a release button"


def test_hovering_while_a_paper_is_held_keeps_the_held_papers_links_lit():
    html = render_map_html(GRAPH)
    assert "applyVisibility(pinned || n)" in html and "applyVisibility(pinned)" in html
    assert 'on("dblclick"' in html, "double-click is how a paper is opened from the map"
