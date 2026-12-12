from minicache import LRUCache


def test_capacity_respected():
    c = LRUCache(2)
    for k in "abc":
        c.put(k, k)
    assert len(c) == 2
    assert "a" not in c and "b" in c and "c" in c
