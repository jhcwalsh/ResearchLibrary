"""The MCP server must load its heavy libraries at startup, not inside the first tool call.

On Windows, loading numpy's DLLs inside a tool call can stall for as long as the server's
input pipe sits idle, so the first "What's new?" would hang.
"""
import subprocess
import sys


def test_numpy_and_the_inbox_code_are_loaded_when_the_server_module_is():
    code = ("import sys, research_library.server; "
            "missing = [m for m in ('numpy', 'research_library.discovery.handlers') if m not in sys.modules]; "
            "sys.exit(', '.join(missing) or 0)")
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, f"not loaded at startup: {done.stderr.strip()}"
