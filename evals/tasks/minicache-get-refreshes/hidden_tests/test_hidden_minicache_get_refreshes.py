from minicache import LRUCache


def test_get_refreshes_recency():
    c = LRUCache(3)
    for k in "abc":
        c.put(k, k)
    c.get("a")
    c.put("d", "d")
    c.put("e", "e")
    assert "a" in c
    assert "b" not in c
