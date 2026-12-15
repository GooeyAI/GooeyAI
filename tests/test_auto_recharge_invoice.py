import time
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from payments.models import Subscription


@pytest.fixture
def get_invoice():
    """Run the invoice lookup against a fake list of the customer's Stripe invoices."""
    sub = Subscription()
    with (
        patch.object(Subscription, "stripe_get_customer_id", return_value="cus_test"),
        patch.object(
            Subscription, "stripe_create_auto_invoice", return_value="new invoice"
        ) as create,
        patch("payments.models.stripe.Invoice.list") as list_invoices,
    ):

        def run(*invoices):
            list_invoices.return_value = SimpleNamespace(data=list(invoices))
            result = sub.stripe_get_or_create_auto_invoice(
                amount_in_dollars=10, metadata_key="auto_recharge"
            )
            # without this, payment_intent is an ID with no status to check
            assert list_invoices.call_args.kwargs["expand"] == ["data.payment_intent"]
            return result

        run.create = create
        yield run


def test_canceled_payment_intent_is_voided_and_replaced(get_invoice):
    dead = make_invoice(pi_status="canceled")

    assert get_invoice(dead) == "new invoice"
    dead.void_invoice.assert_called_once_with()
    get_invoice.create.assert_called_once_with(
        amount_in_dollars=10, metadata_key="auto_recharge"
    )


@pytest.mark.parametrize("pi_status", ["requires_payment_method", "requires_action"])
def test_payable_open_invoice_is_reused(get_invoice, pi_status):
    invoice = make_invoice(pi_status=pi_status)

    assert get_invoice(invoice) is invoice
    invoice.void_invoice.assert_not_called()
    get_invoice.create.assert_not_called()


def test_open_invoice_without_payment_intent_is_reused(get_invoice):
    invoice = make_invoice(pi_status=None)

    assert get_invoice(invoice) is invoice
    invoice.void_invoice.assert_not_called()


def test_payable_invoice_is_found_behind_a_dead_one(get_invoice):
    dead = make_invoice(pi_status="canceled")
    payable = make_invoice(pi_status="requires_payment_method")

    assert get_invoice(dead, payable) is payable
    dead.void_invoice.assert_called_once_with()
    get_invoice.create.assert_not_called()


def test_cooldown_still_applies_after_voiding(get_invoice):
    dead = make_invoice(pi_status="canceled")
    paid = make_invoice(status="paid", pi_status="succeeded")

    assert get_invoice(dead, paid) is paid
    get_invoice.create.assert_not_called()


def test_other_invoices_are_never_voided(get_invoice):
    other = make_invoice(pi_status="canceled", metadata={})

    assert get_invoice(other) == "new invoice"
    other.void_invoice.assert_not_called()


def make_invoice(*, pi_status, status="open", metadata=None):
    return MagicMock(
        id="in_test",
        status=status,
        created=time.time(),
        metadata={"auto_recharge": "True"} if metadata is None else metadata,
        payment_intent=pi_status and SimpleNamespace(status=pi_status),
    )
