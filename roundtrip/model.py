from dataclasses import dataclass
from enum import StrEnum


class Assessment(StrEnum):
    EXPECTED = "expected"
    UNEXPECTED = "unexpected"
    UNCERTAIN = "uncertain"


@dataclass(frozen=True)
class Difference:
    feature: str
    location: str
    before: object
    after: object
    assessment: Assessment
