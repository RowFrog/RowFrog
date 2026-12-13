import dataclasses
import enum
from datetime import date, datetime, time, timedelta, timezone

import pytest
from fastapi.encoders import jsonable_encoder

from rowfrog.plain_json import plain


class Colour(enum.Enum):
    RED = "red"


class Level(enum.IntEnum):
    HIGH = 3


@dataclasses.dataclass
class Point:
    lat: float
    when: date


SAMPLES = [
    "text", 3, 2.5, True, None, float("nan"),
    {"a": (1, 2.5, None), "b": [Colour.RED, datetime(2026, 11, 29, 1, 2, tzinfo=timezone.utc), date(2026, 11, 29)]},
    {3: "number key", None: "null key", Colour.RED: "enum key"},
    {"t": time(5, 30), "d": timedelta(minutes=90), "s": {1}, "f": frozenset(), "i": Level.HIGH},
    [Point(47.9, date(2026, 12, 13))],
]


@pytest.mark.parametrize("x", SAMPLES)
def test_plain_is_what_jsonable_encoder_gave(x):
    got, want = plain(x), jsonable_encoder(x)
    assert repr(got) == repr(want)


def test_an_unknown_type_is_a_mistake_not_a_guess():
    with pytest.raises(TypeError, match="no plain JSON for object"):
        plain(object())
