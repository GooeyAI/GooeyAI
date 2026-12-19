from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
import stripe

from app_users.models import PaymentProvider
from daras_ai_v2 import settings
from payments import auto_recharge
from payments.auto_recharge import (
    AutoRechargeCooldownException,
    PaymentFailedException,
    _auto_recharge_workspace,
)


@pytest.fixture
def redis():
    fake = FakeRedis()
    with patch.object(auto_recharge, "get_redis_cache", return_value=fake):
        yield fake


def test_declined_card_is_not_retried(redis):
    workspace, invoice = make_workspace(pay_error=card_declined())

    with pytest.raises(PaymentFailedException):
        _auto_recharge_workspace(workspace)
    for _ in range(20):
        with pytest.raises(AutoRechargeCooldownException):
            _auto_recharge_workspace(workspace)

    assert invoice.pay.call_count == 1
    # a paused workspace must not void or create invoices either
    get_invoice = workspace.subscription.stripe_get_or_create_auto_invoice
    assert get_invoice.call_count == 1
    assert redis.ttls == [settings.AUTO_RECHARGE_DECLINED_COOLDOWN_SECONDS]


def test_new_card_is_tried_immediately(redis):
    workspace, invoice = make_workspace(pay_error=card_declined())
    with pytest.raises(PaymentFailedException):
        _auto_recharge_workspace(workspace)

    workspace.subscription.stripe_get_default_payment_method.return_value = (
        SimpleNamespace(id="pm_new")
    )
    with pytest.raises(PaymentFailedException):
        _auto_recharge_workspace(workspace)

    assert invoice.pay.call_count == 2


def test_same_card_is_retried_after_cooldown(redis):
    workspace, invoice = make_workspace(pay_error=card_declined())
    with pytest.raises(PaymentFailedException):
        _auto_recharge_workspace(workspace)

    redis.data.clear()  # expired
    with pytest.raises(PaymentFailedException):
        _auto_recharge_workspace(workspace)

    assert invoice.pay.call_count == 2


def test_decline_does_not_pause_other_workspaces(redis):
    declined, _ = make_workspace(workspace_id=1, pay_error=card_declined())
    other, other_invoice = make_workspace(workspace_id=2, pay_error=card_declined())

    for workspace in (declined, other):
        with pytest.raises(PaymentFailedException):
            _auto_recharge_workspace(workspace)

    assert other_invoice.pay.call_count == 1


def test_other_errors_do_not_pause(redis):
    workspace, invoice = make_workspace(
        pay_error=stripe.APIConnectionError("network down")
    )

    for _ in range(2):
        with pytest.raises(PaymentFailedException):
            _auto_recharge_workspace(workspace)

    assert invoice.pay.call_count == 2


def test_successful_payment_adds_credits(redis):
    workspace, invoice = make_workspace()

    with patch(
        "payments.webhooks.StripeWebhookHandler.handle_invoice_paid"
    ) as handle_paid:
        _auto_recharge_workspace(workspace)

    handle_paid.assert_called_once_with(workspace, invoice.pay.return_value)
    assert not redis.data


def make_workspace(*, workspace_id=1, pay_error=None):
    invoice = MagicMock(status="open")
    invoice.pay.side_effect = pay_error
    workspace = MagicMock(id=workspace_id)
    workspace.get_dollars_spent_this_month.return_value = 0
    sub = workspace.subscription
    sub.payment_provider = PaymentProvider.STRIPE
    sub.auto_recharge_topup_amount = 10
    sub.monthly_spending_budget = 100
    sub.stripe_get_or_create_auto_invoice.return_value = invoice
    sub.stripe_get_default_payment_method.return_value = SimpleNamespace(id="pm_old")
    return workspace, invoice


def card_declined():
    return stripe.CardError("Your card was declined.", param=None, code="card_declined")


class FakeRedis:
    def __init__(self):
        self.data = {}
        self.ttls = []

    def get(self, key):
        return self.data.get(key)

    def set(self, key, value, ex):
        self.data[key] = value.encode()
        self.ttls.append(ex)
