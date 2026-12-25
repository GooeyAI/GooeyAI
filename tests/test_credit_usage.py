from unittest.mock import patch

import pytest
from dateutil.relativedelta import relativedelta

from app_users.models import AppUserTransaction, TransactionReason
from bots.models import AppUser, SavedRun
from bots.models.workflow import Workflow
from widgets.credit_usage import (
    _month_range,
    _monthly_usage_by_workflow,
    _this_month,
    render_credit_usage,
)
from workspaces.models import Workspace


def test_monthly_usage_groups_deductions_by_month_and_recipe(transactional_db):
    user = AppUser.objects.create(uid="test_user", is_anonymous=False)
    workspace = Workspace(name="myteam", created_by=user, is_personal=True)
    workspace.create_with_owner()
    this_month = _this_month()
    months = _month_range(this_month - relativedelta(months=5), this_month)

    def deduct(
        amount,
        month,
        workflow=None,
        reason=TransactionReason.DEDUCT,
        invoice_prefix="test_",
    ):
        txn = AppUserTransaction.objects.create(
            workspace=workspace,
            user=user,
            invoice_id=f"{invoice_prefix}{AppUserTransaction.objects.count()}",
            amount=amount,
            end_balance=0,
            reason=reason,
            created_at=month + relativedelta(days=3),
        )
        if workflow is not None:
            SavedRun.objects.create(
                workflow=workflow, workspace=workspace, transaction=txn
            )

    deduct(-10, months[0], Workflow.VIDEO_BOTS)
    deduct(-5, months[0], Workflow.VIDEO_BOTS)
    deduct(-7, months[-1], Workflow.VIDEO_BOTS)
    deduct(-3, months[2], Workflow.COMPARE_LLM)
    deduct(-4, months[2])  # no saved run
    deduct(-6, months[3], invoice_prefix="gooey_model_api_")  # a Model API call
    deduct(-2, months[3], invoice_prefix="gooey_model_api_")
    deduct(-99, months[0] - relativedelta(months=1), Workflow.VIDEO_BOTS)  # too old
    deduct(500, months[1], reason=TransactionReason.ADDON)  # a purchase
    deduct(-8, months[-1] + relativedelta(months=1), Workflow.VIDEO_BOTS)  # after

    with patch("daras_ai_v2.settings.ADDON_CREDITS_PER_DOLLAR", 100):
        series = _monthly_usage_by_workflow(workspace, months)

    # 1 credit = 1 cent
    assert [(s.id, s.usd) for s in series] == [
        (Workflow.VIDEO_BOTS.short_slug, [0.15, 0, 0, 0, 0, 0.07]),
        ("router", [0, 0, 0, 0.08, 0, 0]),
        ("unattributed", [0, 0, 0.04, 0, 0, 0]),
        (Workflow.COMPARE_LLM.short_slug, [0, 0, 0.03, 0, 0, 0]),
    ]


@pytest.mark.parametrize(
    "start, end, expected",
    [
        (None, None, (-5, 0)),
        ("2020-01", None, (-35, 0)),  # clamped to the picker's reach
        (-2, -4, (-4, -2)),  # reversed ranges are swapped
        (-3, "garbage", (-3, 0)),
        (None, -10, (-15, -10)),
    ],
)
def test_render_credit_usage_range(transactional_db, start, end, expected):
    user = AppUser.objects.create(uid="test_user", is_anonymous=False)
    workspace = Workspace(name="myteam", created_by=user, is_personal=True)
    workspace.create_with_owner()
    this_month = _this_month()

    def month(value):
        if isinstance(value, int):
            return (this_month + relativedelta(months=value)).strftime("%Y-%m")
        return value

    with patch("gooey_gui.model_component") as model_component:
        render_credit_usage(
            workspace,
            workspace_name="myteam",
            billing_href="/account/billing/",
            base_href="/account/usage/",
            start=month(start),
            end=month(end),
        )
    props = model_component.call_args.args[0]
    assert props.period == "month"
    assert (props.periods[0], props.periods[-1]) == tuple(month(v) for v in expected)
    # 1M, 3M, 6M (the default), 12M
    assert [p.active for p in props.presets][:4] == [
        False,
        False,
        start is None and end is None,
        False,
    ]


def test_one_month_is_shown_by_day(transactional_db):
    user = AppUser.objects.create(uid="test_user", is_anonymous=False)
    workspace = Workspace(name="myteam", created_by=user, is_personal=True)
    workspace.create_with_owner()
    month = _this_month() - relativedelta(months=2)

    def deduct(amount, at, invoice_prefix="test_"):
        AppUserTransaction.objects.create(
            workspace=workspace,
            user=user,
            invoice_id=f"{invoice_prefix}{AppUserTransaction.objects.count()}",
            amount=amount,
            end_balance=0,
            reason=TransactionReason.DEDUCT,
            created_at=at,
        )

    deduct(-3, month + relativedelta(hours=1))  # the 1st
    deduct(-4, month + relativedelta(days=4, hours=23))  # the 5th
    deduct(-6, month + relativedelta(days=4), invoice_prefix="gooey_model_api_")
    deduct(-50, month - relativedelta(seconds=1))  # the month before
    deduct(-50, month + relativedelta(months=1))  # the month after

    with (
        patch("daras_ai_v2.settings.ADDON_CREDITS_PER_DOLLAR", 100),
        patch("gooey_gui.model_component") as model_component,
    ):
        render_credit_usage(
            workspace,
            workspace_name="myteam",
            billing_href="/account/billing/",
            base_href="/account/usage/",
            start=month.strftime("%Y-%m"),
            end=month.strftime("%Y-%m"),
        )
    props = model_component.call_args.args[0]

    assert props.period == "day"
    # every day of the month, whether or not anything was spent
    days_in_month = ((month + relativedelta(months=1)) - month).days
    assert len(props.periods) == days_in_month
    assert props.periods[0] == month.strftime("%Y-%m-01")
    by_id = {s.id: s.usd for s in props.series}
    assert by_id["unattributed"][:6] == [0.03, 0, 0, 0, 0.04, 0]
    assert by_id["router"][:6] == [0, 0, 0, 0, 0.06, 0]
    assert sum(sum(usd) for usd in by_id.values()) == pytest.approx(0.13)


def test_just_me_shows_only_my_charges_in_the_workspaces_colours(transactional_db):
    me = AppUser.objects.create(uid="me", is_anonymous=False)
    teammate = AppUser.objects.create(uid="teammate", is_anonymous=False)
    workspace = Workspace(name="myteam", created_by=me)
    workspace.create_with_owner()
    this_month = _this_month()

    def deduct(user, amount, workflow=None, invoice_prefix="test_"):
        txn = AppUserTransaction.objects.create(
            workspace=workspace,
            user=user,
            invoice_id=f"{invoice_prefix}{AppUserTransaction.objects.count()}",
            amount=amount,
            end_balance=0,
            reason=TransactionReason.DEDUCT,
            created_at=this_month + relativedelta(hours=1),
        )
        if workflow is not None:
            SavedRun.objects.create(
                workflow=workflow, workspace=workspace, transaction=txn
            )

    deduct(teammate, -90, Workflow.COMPARE_LLM)
    deduct(me, -5, Workflow.VIDEO_BOTS)
    deduct(me, -3, invoice_prefix="gooey_model_api_")

    def props(user):
        with (
            patch("daras_ai_v2.settings.ADDON_CREDITS_PER_DOLLAR", 100),
            patch("gooey_gui.model_component") as model_component,
        ):
            render_credit_usage(
                workspace,
                workspace_name="myteam",
                billing_href="/account/billing/",
                base_href="/account/usage/?for=all",
                user=user,
            )
        return model_component.call_args.args[0]

    everyone, mine = props(None), props(me)
    assert not everyone.mine_only and mine.mine_only
    assert {s.id: sum(s.usd) for s in mine.series} == {
        Workflow.VIDEO_BOTS.short_slug: 0.05,
        "router": 0.03,
    }
    # a recipe's colour doesn't change with the filter
    colors = {s.id: s.color for s in everyone.series}
    assert {s.id: s.color for s in mine.series} == {
        s.id: colors[s.id] for s in mine.series
    }
    # the range presets keep the filter
    assert all("for=all" in p.href for p in everyone.presets)


def test_usage_href_keeps_the_range():
    from routers.account import usage_href

    assert usage_href("2026-01", "2026-03", mine_only=False) == (
        "/account/usage/?start=2026-01&end=2026-03&for=all"
    )
    assert usage_href(None, None, mine_only=True) == "/account/usage/"


def test_members_see_usage_but_only_their_own(transactional_db):
    from types import SimpleNamespace

    from routers.account import AccountTabs, usage_tab
    from workspaces.models import WorkspaceMembership, WorkspaceRole

    owner = AppUser.objects.create(uid="owner", is_anonymous=False)
    member = AppUser.objects.create(uid="member", is_anonymous=False)
    workspace = Workspace(name="myteam", created_by=owner)
    workspace.create_with_owner()
    WorkspaceMembership.objects.create(
        workspace=workspace, user=member, role=WorkspaceRole.MEMBER
    )
    for user, amount, prefix in [
        (owner, -90, "test_"),
        (owner, -40, "gooey_model_api_"),
        (member, -5, "gooey_model_api_"),
    ]:
        AppUserTransaction.objects.create(
            workspace=workspace,
            user=user,
            invoice_id=f"{prefix}{AppUserTransaction.objects.count()}",
            amount=amount,
            end_balance=0,
            reason=TransactionReason.DEDUCT,
            created_at=_this_month() + relativedelta(hours=1),
        )

    tabs = AccountTabs.get_tabs_for_user(member, workspace)
    assert AccountTabs.usage in tabs
    assert AccountTabs.billing not in tabs

    def props(user, query_params):
        request = SimpleNamespace(user=user, query_params=query_params)
        with (
            patch("daras_ai_v2.settings.ADDON_CREDITS_PER_DOLLAR", 100),
            patch("gooey_gui.model_component") as model_component,
        ):
            usage_tab(request, workspace)
        return model_component.call_args.args[0]

    def spend(props):
        return {s.id: sum(s.usd) for s in props.series}

    # whatever the url says, a member only ever gets their own spend
    for query_params in [{}, {"for": "all"}, {"for": "me"}, {"for": "x"}]:
        member_view = props(member, query_params)
        assert member_view.mine_only
        assert spend(member_view) == {"router": 0.05}
        assert member_view.owner_options == []
        assert member_view.billing_href is None
        assert all("for=" not in p.href for p in member_view.presets)

    # admins get Just me by default, like History, and the workspace with ?for=all
    owner_view = props(owner, {})
    assert owner_view.mine_only
    assert spend(owner_view) == {"unattributed": 0.9, "router": 0.4}
    assert [o.id for o in owner_view.owner_options] == ["me", "all"]
    assert owner_view.billing_href
    workspace_view = props(owner, {"for": "all"})
    assert not workspace_view.mine_only
    assert spend(workspace_view) == {"unattributed": 0.9, "router": 0.45}
