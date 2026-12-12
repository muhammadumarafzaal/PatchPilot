import time
from collections.abc import Callable
from typing import Any


class TTLCache:
    """Entries expire `ttl` seconds after they are set."""

    def __init__(self, ttl: float, clock: Callable[[], float] = time.monotonic) -> None:
        self.ttl = ttl
        self._clock = clock
        self._data: dict[Any, tuple[float, Any]] = {}

    def set(self, key: Any, value: Any) -> None:
        self._data[key] = (self._clock() + self.ttl, value)

    def get(self, key: Any, default: Any = None) -> Any:
        item = self._data.get(key)
        if item is None:
            return default
        expires, value = item
        if self._clock() > expires:
            del self._data[key]
            return default
        return value
