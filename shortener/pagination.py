"""Validate decoded pagination query parameters before listing links."""

from typing import Protocol, Sequence, Tuple


class QueryParams(Protocol):
    def getlist(self, key: str) -> Sequence[str]:
        """Return all decoded occurrences, retaining empty values."""
        ...


class InvalidPagination(ValueError):
    """Validation error to map to the service's standard HTTP 400 response."""


def parse_pagination(query: QueryParams) -> Tuple[int, int]:
    """Return (limit, offset) from a duplicate-preserving query collection."""
    limit = _parse_value(query.getlist("limit"), default=20, minimum=1, maximum=100)
    offset = _parse_value(
        query.getlist("offset"), default=0, minimum=0, maximum=2147483647
    )
    return limit, offset


def _parse_value(
    values: Sequence[str], *, default: int, minimum: int, maximum: int
) -> int:
    if not values:
        return default
    if len(values) != 1 or not values[0]:
        raise InvalidPagination("Invalid pagination parameters.")

    value = 0
    for character in values[0]:
        if not "0" <= character <= "9":
            raise InvalidPagination("Invalid pagination parameters.")
        digit = ord(character) - ord("0")
        # Check the bound before multiplying, regardless of the input length.
        if value > (maximum - digit) // 10:
            raise InvalidPagination("Invalid pagination parameters.")
        value = value * 10 + digit

    if value < minimum:
        raise InvalidPagination("Invalid pagination parameters.")
    return value
