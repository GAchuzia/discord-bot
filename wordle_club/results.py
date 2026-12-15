import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

TORONTO = ZoneInfo("America/Toronto")
WORDLE_EPOCH = date(2021, 6, 19)
MENTION = re.compile(r"<@!?(\d+)>")
SCORE_LINE = re.compile(r"^\s*(?:👑\s*)?([1-6X])/6(?:\*)?\s*:\s*(.+?)\s*$", re.I)
SHARE = re.compile(r"\bWordle\s+([\d,]+)\s+([1-6X])/6(\*)?\b", re.I)
RECAP = re.compile(r"here are yesterday['’]s results", re.I)


@dataclass(frozen=True)
class Result:
    user_id: int
    guesses: int | None


@dataclass(frozen=True)
class Submission:
    day: date
    results: tuple[Result, ...]
    recap: bool
    observed_at: datetime | None


class InvalidResult(ValueError):
    pass


def parse_message(
    text: str, created_at: datetime, author_id: int, *, from_app: bool
) -> Submission | None:
    """Read IDs from Discord's raw mentions, never from ambiguous display names."""
    if created_at.tzinfo is None:
        raise ValueError("Message timestamps must include a timezone")
    if from_app and RECAP.search(text):
        results: dict[int, Result] = {}
        for line in text.splitlines():
            match = SCORE_LINE.match(line)
            if not match:
                if re.search(r"[\dX]/\d\s*:", line, re.I):
                    raise InvalidResult("Unsupported score row in recap")
                continue
            ids = MENTION.findall(match[2])
            remainder = MENTION.sub("", match[2]).strip(" ,&\t")
            if not ids or remainder:
                raise InvalidResult("Recap scores need Discord user mentions, not plain names")
            guesses = None if match[1].upper() == "X" else int(match[1])
            for raw_id in ids:
                user_id = int(raw_id)
                if user_id in results:
                    raise InvalidResult("A player appears more than once in this recap")
                results[user_id] = Result(user_id, guesses)
        if not results:
            raise InvalidResult("Recap has no readable score rows")
        day = created_at.astimezone(TORONTO).date() - timedelta(days=1)
        return Submission(day, tuple(results.values()), True, None)

    share = SHARE.search(text)
    if not share:
        return None
    try:
        puzzle = int(share[1].replace(",", ""))
        day = WORDLE_EPOCH + timedelta(days=puzzle)
    except (ValueError, OverflowError) as error:
        raise InvalidResult("Unsupported puzzle number") from error
    if from_app:
        ids = set(MENTION.findall(text))
        if len(ids) != 1:
            raise InvalidResult("An individual app result needs exactly one player mention")
        user_id = int(ids.pop())
    else:
        user_id = author_id
    guesses = None if share[2].upper() == "X" else int(share[2])
    local_day = created_at.astimezone(TORONTO).date()
    if day > local_day:
        raise InvalidResult("Puzzle is in the future for the Toronto group")
    # A same-day post proves only that a solve was shared by this time, not when it happened.
    observed = created_at if day == local_day else None
    return Submission(day, (Result(user_id, guesses),), False, observed)
