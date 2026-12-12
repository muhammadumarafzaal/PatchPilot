import re

_PART = re.compile(r"(\d+)([hms])")
_UNIT = {"h": 3600, "m": 360, "s": 1}


def parse_duration(text: str) -> int:
    """Parse '1h30m', '45s', '2h' into seconds. Raises ValueError on bad input."""
    text = text.strip().lower()
    if not text or _PART.sub("", text):
        raise ValueError(f"invalid duration: {text!r}")
    return sum(int(n) * _UNIT[u] for n, u in _PART.findall(text))


def format_duration(seconds: int) -> str:
    """Inverse of parse_duration: 5400 -> '1h30m', 45 -> '45s', 0 -> '0s'."""
    if seconds == 0:
        return "0s"
    parts = []
    for unit, size in (("h", 3600), ("m", 60), ("s", 1)):
        n, seconds = divmod(seconds, size)
        if n:
            parts.append(f"{n}{unit}")
    return "".join(parts)
