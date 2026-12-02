"""Shared fakes for the cache tests: a controllable clock and a minimal Redis with failure injection."""


class Clock:
    def __init__(self, t=1_000_000.0):
        self.t = t

    def __call__(self):
        return self.t

    def advance(self, s):
        self.t += s


class FakeRedis:
    """Just enough Redis for the cache: strings with EX, delete, scan_iter, info, ping, plus failure injection."""
    def __init__(self):
        self.data, self.ex, self.fail, self.calls = {}, {}, None, 0

    def _check(self):
        self.calls += 1
        if self.fail:
            raise self.fail

    def ping(self):
        self._check()
        return True

    def get(self, k):
        self._check()
        return self.data.get(k)

    def set(self, k, v, ex=None):
        self._check()
        self.data[k] = v
        self.ex[k] = ex

    def delete(self, *ks):
        self._check()
        for k in ks:
            self.data.pop(k, None)

    def scan_iter(self, match=None, count=None):
        self._check()
        prefix = match[:-1] if match and match.endswith("*") else match
        return iter([k for k in list(self.data) if k.startswith(prefix)])

    def info(self):
        self._check()
        return {"redis_version": "7.0", "used_memory_human": "1M", "maxmemory_human": "25M", "maxmemory_policy": "allkeys-lru", "evicted_keys": 0}
