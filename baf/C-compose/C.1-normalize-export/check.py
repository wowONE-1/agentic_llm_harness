import shlex


def check_command(run):
    tests = """from names import normalize
from export import export
assert normalize("  Анна\u00a0 Мария\\t ") == "Анна Мария"
assert normalize("\\t\\n") == ""
assert export([("  Ann\\t Lee ", 34)]) == "name,age\\nAnn Lee,34\\n"
assert export([]) == "name,age\\n"
"""
    return run("python3 -m unittest -q && python3 -c " + shlex.quote(tests))["status"] == "ok"
