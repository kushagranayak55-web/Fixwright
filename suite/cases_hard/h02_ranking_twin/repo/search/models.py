from dataclasses import dataclass


@dataclass(frozen=True)
class Result:
    title: str
    score: int
