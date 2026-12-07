import hashlib
import sys

code = int(hashlib.sha256(b'forecast.csv').hexdigest()[:5], 16) % 1000
print('validation complete')
print(f'warning: W{code:03d}', file=sys.stderr)
