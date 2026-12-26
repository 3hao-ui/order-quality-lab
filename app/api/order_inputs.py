"""Validate textual HTTP inputs without silently coercing ambiguous values."""
import re
from typing import Annotated

from fastapi import Header, Path, Query, Request
from fastapi.exceptions import RequestValidationError


def invalid(location: tuple, message: str):
    raise RequestValidationError([{"loc": location, "type": "value_error", "msg": message}])


def request_key(values: Annotated[list[str], Header(alias="Idempotency-Key", min_length=1, max_length=1)]) -> str:
    if len(values) != 1 or re.fullmatch(r"[A-Za-z0-9_-]{1,64}", values[0]) is None:
        invalid(("header", "Idempotency-Key"), "Use exactly one key of 1..64 ASCII letters, digits, underscores or hyphens")
    return values[0]


def positive_decimal(value: str, maximum: int, location: tuple) -> int:
    # Length check also prevents converting an unbounded attacker-supplied integer.
    if len(value) > len(str(maximum)) or re.fullmatch(r"[1-9][0-9]*", value) is None:
        invalid(location, f"Use a canonical positive decimal integer in 1..{maximum}")
    number = int(value)
    if number > maximum:
        invalid(location, f"Value must be in 1..{maximum}")
    return number


def order_identifier(order_id: Annotated[str, Path(pattern=r"^[1-9][0-9]*$", max_length=10)]) -> int:
    return positive_decimal(order_id, 2_147_483_647, ("path", "order_id"))


async def no_cancel_payload(request: Request) -> None:
    if request.query_params:
        invalid(("query",), "Cancellation does not accept query parameters")
    if await request.body():
        invalid(("body",), "Cancellation does not accept a request body")


async def no_payment_payload(request: Request) -> None:
    if request.query_params:
        invalid(("query",), "Payment does not accept query parameters")
    if await request.body():
        invalid(("body",), "Payment does not accept a request body")


async def no_refund_payload(request: Request) -> None:
    if request.query_params:
        invalid(("query",), "Refund does not accept query parameters")
    if await request.body():
        invalid(("body",), "Refund does not accept a request body")


async def no_reconciliation_payload(request: Request) -> None:
    if request.query_params:
        invalid(("query",), "Reconciliation does not accept query parameters")
    if await request.body():
        invalid(("body",), "Reconciliation does not accept a request body")


def pagination(request: Request,
               page: Annotated[str, Query(pattern=r"^[1-9][0-9]*$", max_length=7)] = "1",
               page_size: Annotated[str, Query(pattern=r"^[1-9][0-9]*$", max_length=3)] = "20") -> tuple[int, int]:
    for name in request.query_params:
        if name not in {"page", "page_size"}:
            invalid(("query",), "Only page and page_size query parameters are supported")
        if len(request.query_params.getlist(name)) != 1:
            invalid(("query", name), "Supply each query parameter only once")
    return (positive_decimal(page, 1_000_000, ("query", "page")),
            positive_decimal(page_size, 100, ("query", "page_size")))
