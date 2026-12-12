import re
import unicodedata


def slugify(text: str, sep: str = "-") -> str:
    """Lowercase ASCII slug: 'Hello, World!' -> 'hello-world'."""
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    text = re.sub(r"[^a-zA-Z0-9]", sep, text.lower())
    return text.strip(sep)


def truncate(text: str, width: int, suffix: str = "...") -> str:
    """Shorten text to at most `width` characters, ending with `suffix` when cut."""
    if len(text) <= width:
        return text
    return text[:width] + suffix


def word_count(text: str) -> int:
    """Number of whitespace-separated words."""
    return len(text.split())
