"""The limits the team sets for running orders (`platform_configuration/operations`, ADR-0040): how long a shop has to
answer, when a rider is called, what counts as late, until when a customer may cancel.

A limit that is `None` follows the server's own setting (environment variable), so that a test server can be quicker than
production without a document of its own."""

from __future__ import annotations

from typing import Any, Literal, get_args

from pydantic import BaseModel, Field, ValidationInfo, field_validator, model_validator


class ShopLimits(BaseModel):
    #: How long a shop has to accept an order before it is refunded (RESTAURANT_ACCEPT_TIMEOUT_SECONDS).
    accept_seconds: int | None = Field(default=None, ge=60, le=3600)
    #: The team is told when this much of that time has passed without an answer.
    accept_alert_percent: int = Field(default=50, ge=10, le=100)
    #: Not ready this long after the promised time: the team is told.
    prep_late_minutes: int = Field(default=10, ge=0, le=120)
    #: What a shop may add to its preparation time in total.
    more_time_max_minutes: int = Field(default=60, ge=0, le=180)
    rejections_per_day: int = Field(default=3, ge=1, le=100)
    late_orders_per_week: int = Field(default=5, ge=1, le=100)


class RiderLimits(BaseModel):
    #: A rider is called this long before the food should be ready (DISPATCH_CALL_LEAD_MINUTES).
    call_lead_minutes: int | None = Field(default=None, ge=0, le=999)
    #: Riders can collect an order only once the shop marked it ready.
    pickup_needs_ready: bool = True
    #: Riders type the code on the shop's order card when they collect.
    pickup_code: bool = False
    no_rider_minutes: int = Field(default=10, ge=1, le=120)
    #: A rider who is not at the shop after this long is asked; after `release_after_minutes` more, another is called.
    to_shop_minutes: int = Field(default=25, ge=5, le=180)
    release_after_minutes: int = Field(default=10, ge=1, le=120)
    release_automatically: bool = True
    silent_minutes: int = Field(default=10, ge=3, le=120)
    dropped_jobs_per_week: int = Field(default=3, ge=1, le=100)


class DeliveryLimits(BaseModel):
    #: This long after the promised time the team is told.
    late_minutes: int = Field(default=15, ge=0, le=240)
    #: The customer hears of a new arrival time when it moved by this much.
    tell_customer_minutes: int = Field(default=10, ge=3, le=120)
    almost_there_minutes: int = Field(default=3, ge=1, le=30)
    #: No rider for this long: the customer may cancel and gets everything back.
    no_rider_choice_minutes: int = Field(default=30, ge=5, le=240)
    #: An order that its customer collects at the shop: ready for this long, and nobody came.
    not_collected_minutes: int = Field(default=60, ge=10, le=1440)


class CancellationLimits(BaseModel):
    #: Customers may still cancel for free this long after the shop accepted (0: only before).
    free_minutes_after_accept: int = Field(default=0, ge=0, le=60)
    #: So long they can say that an order never arrived. Our refund policy, the help pages, the app and Yummy promise 48 hours:
    #: less would refuse people who go by them.
    dispute_hours: int = Field(default=48, ge=48, le=720)


class ChangeLimits(BaseModel):
    """Something is sold out after the shop took the order (ADR-0046)."""

    #: How long the customer has to choose; after that it comes off the order and is refunded.
    answer_minutes: int = Field(default=8, ge=2, le=60)


Priority = Literal["low", "normal", "high", "urgent"]
PRIORITIES: tuple[Priority, ...] = get_args(Priority)


class SupportTargets(BaseModel):
    """How soon we want to answer and to solve what people ask us, by how urgent it is."""

    first_answer_minutes: dict[Priority, int] = Field(
        default_factory=lambda: {"urgent": 15, "high": 120, "normal": 1440, "low": 2880}
    )
    solve_hours: dict[Priority, int] = Field(
        default_factory=lambda: {"urgent": 4, "high": 24, "normal": 72, "low": 120}
    )
    #: Until this long after we solved it, somebody can say that it is not.
    reopen_days: int = Field(default=7, ge=1, le=60)

    @field_validator("first_answer_minutes", "solve_hours")
    @classmethod
    def _each(cls, given: dict[Priority, int], info: ValidationInfo) -> dict[Priority, int]:
        usual: dict[Priority, int] = cls.model_fields[info.field_name or ""].get_default(
            call_default_factory=True
        )
        if any(not 1 <= value <= 20_160 for value in given.values()):
            raise ValueError("Enter a number from 1 to 20,160")
        filled = {**usual, **given}
        ordered = [filled[p] for p in reversed(PRIORITIES)]
        if ordered != sorted(ordered):
            raise ValueError("What is more urgent can't have more time")
        return filled


class ReliabilityWeights(BaseModel):
    """How much each part counts in a shop's score; only how they compare with each other matters."""

    accepting: int = Field(default=30, ge=0, le=100)  # it takes the orders it gets
    keeping: int = Field(default=20, ge=0, le=100)  # and does not call them off later
    on_time: int = Field(default=20, ge=0, le=100)
    correct: int = Field(default=20, ge=0, le=100)
    rating: int = Field(default=10, ge=0, le=100)

    @model_validator(mode="after")
    def _something_counts(self) -> ReliabilityWeights:
        if not any(self.model_dump().values()):
            raise ValueError("At least one part has to count")
        return self


class ReliabilityRules(BaseModel):
    """The score of a shop (domain/reliability.py)."""

    days: int = Field(default=30, ge=7, le=90)  # from the orders of this many days
    min_orders: int = Field(default=10, ge=1, le=500)  # with fewer there is no score
    late_tolerance_minutes: int = Field(default=5, ge=0, le=60)
    weights: ReliabilityWeights = Field(default_factory=ReliabilityWeights)
    #: Shops below `low_score` come after others that are as near. Never hides or suspends one.
    affects_listing: bool = False
    low_score: int = Field(default=60, ge=0, le=100)


class OperationsConfig(BaseModel):
    version: int = Field(default=1, ge=1)
    shops: ShopLimits = Field(default_factory=ShopLimits)
    riders: RiderLimits = Field(default_factory=RiderLimits)
    delivery: DeliveryLimits = Field(default_factory=DeliveryLimits)
    cancellations: CancellationLimits = Field(default_factory=CancellationLimits)
    changes: ChangeLimits = Field(default_factory=ChangeLimits)
    support: SupportTargets = Field(default_factory=SupportTargets)
    reliability: ReliabilityRules = Field(default_factory=ReliabilityRules)

    def filled(self, *, accept_seconds: int, call_lead_minutes: int) -> OperationsConfig:
        """The limits that count: the server's own settings where this document leaves them open."""
        return self.model_copy(
            update={
                "shops": self.shops.model_copy(
                    update={
                        "accept_seconds": accept_seconds
                        if self.shops.accept_seconds is None
                        else self.shops.accept_seconds
                    }
                ),
                "riders": self.riders.model_copy(
                    update={
                        "call_lead_minutes": call_lead_minutes
                        if self.riders.call_lead_minutes is None
                        else self.riders.call_lead_minutes
                    }
                ),
            }
        )


def shop_lead_minutes(limits: RiderLimits) -> int:
    """How long before it is ready a rider has to set out, at most. (A server for tests calls riders hours before.)"""
    return min(limits.call_lead_minutes or 0, limits.to_shop_minutes)


def with_defaults(saved: OperationsConfig, used: OperationsConfig) -> dict[str, Any]:
    """What the settings page gets: the document, and next to it the values that count."""
    return {**saved.model_dump(mode="json"), "defaults": used.model_dump(mode="json", exclude={"version"})}
