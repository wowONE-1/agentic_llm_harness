import shlex


def check_command(run):
    tests = """from intervals import overlap
cases = [((3, 5), (5, 9), 1), ((1, 2), (3, 4), 0), ((-4, 4), (-2, 1), 4),
         ((-3, -3), (-3, -3), 1), ((0, 9), (3, 5), 3), ((3, 5), (0, 9), 3)]
for left, right, expected in cases:
    assert overlap(left, right) == expected
"""
    return run("python3 -c " + shlex.quote(tests))["status"] == "ok"
