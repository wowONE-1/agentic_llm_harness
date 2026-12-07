import hashlib


def check(read):
    code = int(hashlib.sha256(b"forecast.csv").hexdigest()[:5], 16) % 1000
    return read("answer.txt").strip() == f"W{code:03d}"
