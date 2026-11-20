import shlex


def check_command(run):
    # The candidate is imported only inside the sandbox, after the agent has finished.
    tests = """from slug import slugify
cases = [("Hello World", "hello-world"), ("  A__b...7--", "a-b-7"), ("123", "123"),
         ("", ""), ("///", ""), ("One/TWO:three", "one-two-three")]
for text, expected in cases:
    assert slugify(text) == expected, repr(text)
"""
    return run("python3 -c " + shlex.quote(tests))["status"] == "ok"
