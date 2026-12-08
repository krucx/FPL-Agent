"""Collect page timings without accepting URLs, identifiers or user content as labels."""

import os
from typing import Annotated, Literal

from fastapi import APIRouter, Response
from opentelemetry import metrics
from pydantic import BaseModel, ConfigDict, Field

performance_router = APIRouter()


class PageTiming(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    page: Literal[
        "workflow.data",
        "workflow.prior_retrospective",
        "workflow.strategy",
        "workflow.swipes",
        "workflow.plan",
        "workflow.approval",
        "workflow.apply",
        "workflow.retrospective",
        "history.runs",
        "history.plan",
        "history.retrospective",
        "settings.strategy",
        "settings.bets",
        "settings.formation",
        "settings.transfers",
        "settings.reminders",
        "settings.ai",
        "settings.appearance",
        "components",
        "not-found",
    ]
    navigation: Literal["first", "revisit"]
    duration_ms: Annotated[float, Field(ge=0, le=300_000)]


@performance_router.post("/telemetry/page-timing", status_code=204, include_in_schema=False)
def page_timing(timing: PageTiming) -> Response:
    if os.getenv("FPL_METRICS_ENABLED") != "1":
        return Response(status_code=204)
    histogram = metrics.get_meter("fpl_agent.frontend").create_histogram(
        "fpl_page_duration",
        unit="s",
        description="Time until the selected screen is rendered",
        explicit_bucket_boundaries_advisory=(
            0.01,
            0.025,
            0.05,
            0.075,
            0.1,
            0.2,
            0.5,
            0.75,
            1,
            2.5,
            5,
            10,
            30,
            60,
        ),
    )
    histogram.record(
        timing.duration_ms / 1000, {"page": timing.page, "navigation": timing.navigation}
    )
    return Response(status_code=204)
