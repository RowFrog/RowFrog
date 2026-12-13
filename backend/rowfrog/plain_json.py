"""Values as plain JSON types, without the web framework (coding guideline, Architecture).

The publish job and the forecast code used FastAPI's jsonable_encoder for this,
so they had to load the framework. plain() gives the same result for what our
data is made of (tests compare the two): text, numbers, true/false and null
stay; dicts and lists are copied; tuples and sets become lists; an enum
becomes its value; a date, time or datetime its ISO text; a timedelta its
seconds; a dataclass its fields. Anything else is a programming mistake and
raises TypeError instead of being guessed at.
"""
import dataclasses
import enum
from datetime import date, datetime, time, timedelta


def plain(x):
    t = type(x)
    if t is str or t is int or t is float or t is bool or x is None:
        return x
    if t is dict:
        return {_key(k): plain(v) for k, v in x.items()}
    if t is list or t is tuple or t is set or t is frozenset:
        return [plain(v) for v in x]
    if isinstance(x, enum.Enum):
        return plain(x.value)
    if isinstance(x, (datetime, date, time)):
        return x.isoformat()
    if isinstance(x, timedelta):
        return x.total_seconds()
    if dataclasses.is_dataclass(x) and not isinstance(x, type):
        return plain(dataclasses.asdict(x))
    if isinstance(x, (str, int, float)):  # subclasses of the plain types
        return x
    raise TypeError(f"no plain JSON for {t.__name__}")


def _key(k):
    """A dict key as jsonable_encoder leaves it: text, numbers and null stay, an enum its value."""
    return plain(k)
