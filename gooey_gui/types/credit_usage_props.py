from __future__ import annotations

import typing

import pydantic

from gooey_gui.types.history_page_props import SurfaceTabData


class CreditUsageSeries(pydantic.BaseModel):
    id: str
    title: str
    # spend in USD (credits / ADDON_CREDITS_PER_DOLLAR), one entry per period,
    # aligned with `periods`
    usd: list[float]
    color: str | None = None  # the series' colour in the chart; None is "Other"


class CreditUsageRangeOption(pydantic.BaseModel):
    title: str
    href: str
    active: bool = False


class CreditUsagePageProps(pydantic.BaseModel):
    _component: str = "CreditUsagePage"

    title: str = "Usage"
    workspace_name: str
    # only the viewer's own spend, rather than the whole workspace's
    mine_only: bool = False
    # the "Just me | <workspace>" toggle, for those who can see both
    owner_options: list[SurfaceTabData] = []
    # a one-month range is shown by day, longer ones by month
    period: typing.Literal["month", "day"] = "month"
    periods: list[str]  # "YYYY-MM" or "YYYY-MM-DD", oldest first, in UTC
    series: list[CreditUsageSeries] = []  # sorted by total spend, descending
    billing_href: str | None = None  # None for those who can't open Billing
    current_month: str  # "YYYY-MM"
    today: str  # "YYYY-MM-DD", in UTC
    month_options: list[str] = []  # months the custom range can pick, oldest first
    range_href: str  # the page's own url, for the custom range's query params
    presets: list[CreditUsageRangeOption] = []
    chart: dict[str, typing.Any] | None = None  # plotly figure json, bars only
