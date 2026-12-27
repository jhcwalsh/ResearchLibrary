"""The app's cached loaders must be keyed on what they are given."""
import ast
from pathlib import Path

APP = Path(__file__).parent.parent / "app.py"


def test_cached_loaders_have_no_underscore_arguments():
    # Streamlit leaves an argument whose name starts with "_" out of the cache key, so a loader
    # keyed on a file's age through such an argument would never read the file again.
    tree = ast.parse(APP.read_text(encoding="utf-8"))
    cached = [f for f in ast.walk(tree) if isinstance(f, ast.FunctionDef)
              and any("cache_data" in ast.unparse(d) or "cache_resource" in ast.unparse(d) for d in f.decorator_list)]
    assert {f.name for f in cached} >= {"load_decided", "cached_fulltext"}
    for f in cached:
        assert not [a.arg for a in f.args.args if a.arg.startswith("_")], f.name
