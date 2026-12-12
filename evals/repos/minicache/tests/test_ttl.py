from minicache import TTLCache


def test_ttl_expiry():
    now = [0.0]
    c = TTLCache(10, clock=lambda: now[0])
    c.set("k", "v")
    now[0] = 5
    assert c.get("k") == "v"
    now[0] = 11
    assert c.get("k") is None
