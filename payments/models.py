from __future__ import annotations

import time
import typing

import stripe
from django.db import models
from django.utils import timezone
from loguru import logger

from app_users.models import PaymentProvider
from daras_ai_v2 import paypal, settings
from daras_ai_v2.fastapi_tricks import get_app_route_url
from workspaces.models import Workspace, WorkspaceMembership
from .plans import PricingPlan, stripe_get_addon_product


class PaymentMethodSummary(typing.NamedTuple):
    payment_method_type: str | None = None
    card_brand: str | None = None
    card_last4: str | None = None
    billing_email: str | None = None


class SubscriptionManager(models.Manager):
    def get_queryset(self):
        return super().get_queryset().prefetch_related("seats")

    def get_by_paypal_subscription_id(self, subscription_id: str) -> Subscription:
        return super().get(
            payment_provider=PaymentProvider.PAYPAL, external_id=subscription_id
        )

    def get_by_stripe_subscription_id(self, subscription_id: str) -> Subscription:
        return super().get(
            payment_provider=PaymentProvider.STRIPE, external_id=subscription_id
        )


class Subscription(models.Model):
    plan = models.IntegerField(choices=PricingPlan.db_choices())

    amount = models.IntegerField(
        help_text=(
            """
            For non-Team plans, this is the number of credits added for each cycle in
            this subscription.<br/>
            For Team plan, this is the number of seats bought in this subscription.<br>
            """
        ),
        default=0,
    )
    charged_amount = models.PositiveIntegerField(
        help_text="The charged dollar amount in the currency's smallest unit.<br>"
        "E.g. for 10 USD, this would be of 1000 (that is, 1000 cents).<br>"
        "<a href='https://stripe.com/docs/currencies'>Learn More</a>",
        default=0,
    )

    payment_provider = models.IntegerField(
        choices=PaymentProvider.choices, blank=True, null=True, default=None
    )
    external_id = models.CharField(
        max_length=255,
        help_text="Subscription ID from the payment provider",
        null=True,
        blank=True,
    )
    auto_recharge_enabled = models.BooleanField(default=False)
    auto_recharge_topup_amount = models.IntegerField(
        default=settings.ADDON_AMOUNT_CHOICES[0]
    )
    auto_recharge_balance_threshold = models.IntegerField(
        null=True, blank=True
    )  # dynamic default (see: full_clean)
    monthly_spending_budget = models.IntegerField(
        null=True,
        blank=True,
        help_text="In USD, pause auto-recharge just before the spending exceeds this amount in a calendar month",
        # dynamic default (see: full_clean)
    )
    monthly_spending_notification_threshold = models.IntegerField(
        null=True,
        blank=True,
        help_text="In USD, send an email when spending crosses this threshold in a calendar month",
        # dynamic default (see: full_clean)
    )

    monthly_spending_notification_sent_at = models.DateTimeField(null=True, blank=True)
    monthly_budget_email_sent_at = models.DateTimeField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = SubscriptionManager()

    class Meta:
        unique_together = ["payment_provider", "external_id"]
        indexes = [
            models.Index(fields=["plan"]),
        ]

    def __str__(self):
        ret = f"{self.get_plan_display()} | {self.get_payment_provider_display()}"
        if self.has_workspace:
            ret = f"{ret} | {self.workspace}"
        if self.auto_recharge_enabled:
            ret = f"Auto | {ret}"
        return ret

    def full_clean(self, *args, **kwargs):
        plan = PricingPlan.from_sub(self)

        if plan == PricingPlan.TEAM and self.auto_recharge_enabled:
            # disable auto-recharge on TEAM plan
            self.auto_recharge_enabled = False

        if self.auto_recharge_enabled:
            amount = self.amount or plan.credits
            charged_amount = self.charged_amount or (plan.monthly_charge * 100)
            self.ensure_default_auto_recharge_params(
                amount=amount, charged_amount=charged_amount
            )

        return super().full_clean(*args, **kwargs)

    def is_paid(self) -> bool:
        return PricingPlan.from_sub(self) > PricingPlan.STARTER

    @property
    def has_user(self) -> bool:
        try:
            self.user
        except Subscription.user.RelatedObjectDoesNotExist:
            return False
        else:
            return True

    @property
    def has_workspace(self) -> bool:
        try:
            self.workspace
        except Workspace.DoesNotExist:
            return False
        else:
            return True

    def ensure_default_auto_recharge_params(self, *, amount: int, charged_amount: int):
        if amount <= 0 or charged_amount <= 0:
            return

        if not self.auto_recharge_balance_threshold:
            # 25% of the credits
            self.auto_recharge_balance_threshold = nearest_choice(
                settings.AUTO_RECHARGE_BALANCE_THRESHOLD_CHOICES, 0.25 * amount
            )

        if not self.monthly_spending_budget:
            # 3x the charged amount
            self.monthly_spending_budget = 3 * charged_amount / 100  # in dollars

        if not self.monthly_spending_notification_threshold:
            # 80% of the monthly budget
            self.monthly_spending_notification_threshold = int(
                0.8 * self.monthly_spending_budget
            )

    # seats

    def billed_seats(self):
        return self.seats.filter(seat_type__is_public=True)

    def get_seat_type(self) -> SeatType | None:
        plan = PricingPlan.from_sub(self)
        if plan == PricingPlan.TEAM:
            seat = (
                self.billed_seats()
                .select_related("seat_type")
                .order_by("seat_type__monthly_charge", "id")
                .first()
            )
            return seat and seat.seat_type or None
        elif plan == PricingPlan.PRO:
            return (
                SeatType.objects.filter(
                    plan=plan.db_value, monthly_charge=self.charged_amount // 100
                )
                .order_by("-is_public")
                .first()
            )
        else:
            return None

    # stripe & paypal operations

    def cancel(self, immediately: bool = True) -> None:
        from daras_ai_v2.billing import clear_pending_stripe_subscription_changes
        from payments.webhooks import set_workspace_subscription

        if not (self.payment_provider and self.is_paid()):
            return

        match self.payment_provider:
            case PaymentProvider.STRIPE if immediately:
                try:
                    stripe.Subscription.cancel(self.external_id)
                except stripe.error.InvalidRequestError as e:
                    if e.code == "resource_missing":
                        # already cancelled
                        set_workspace_subscription(
                            provider=PaymentProvider.STRIPE,
                            plan=PricingPlan.STARTER,
                            workspace=self.workspace,
                            external_id=None,
                            cancel_old=False,
                        )
                    else:
                        raise
            case PaymentProvider.STRIPE if not immediately:
                clear_pending_stripe_subscription_changes(
                    stripe.Subscription.retrieve(self.external_id)
                )
                stripe.Subscription.modify(self.external_id, cancel_at_period_end=True)
            case PaymentProvider.PAYPAL:
                paypal.Subscription.retrieve(self.external_id).cancel()
            case _:
                raise NotImplementedError(
                    f"Can't cancel subscription for {self.payment_provider}"
                )

    def get_next_invoice_timestamp(self) -> float | None:
        if self.payment_provider == PaymentProvider.STRIPE:
            subscription = stripe.Subscription.retrieve(self.external_id)
            period_end = subscription.current_period_end
            if not period_end:
                return None
            return period_end
        elif self.payment_provider == PaymentProvider.PAYPAL:
            subscription = paypal.Subscription.retrieve(self.external_id)
            if (
                not subscription.billing_info
                or not subscription.billing_info.next_billing_time
            ):
                return None
            return subscription.billing_info.next_billing_time.timestamp()
        else:
            raise ValueError("Invalid Payment Provider")

    def get_payment_method_summary(self) -> PaymentMethodSummary | None:
        if not self.payment_provider or not self.external_id:
            return

        match self.payment_provider:
            case PaymentProvider.PAYPAL:
                subscription = paypal.Subscription.retrieve(self.external_id)
                subscriber = subscription.subscriber
                if not subscriber:
                    return None
                source = subscriber.payment_source or {}
                return PaymentMethodSummary(
                    payment_method_type=source and "card",
                    card_brand=source.get("card", {}).get("brand"),
                    card_last4=source.get("card", {}).get("last_digits"),
                    billing_email=subscriber.email_address,
                )
            case PaymentProvider.STRIPE:
                pm = self.stripe_get_default_payment_method()
                if not pm:
                    # clear the payment provider if the default payment method is missing
                    if self.payment_provider and not self.is_paid():
                        self.payment_provider = None
                        self.save(update_fields=["payment_provider"])
                    return None
                return PaymentMethodSummary(
                    payment_method_type=pm.type,
                    card_brand=(
                        (pm.type == "card" and pm.card and pm.card.brand) or pm.type
                    ),
                    card_last4=(pm.type == "card" and pm.card and pm.card.last4) or "",
                    billing_email=(pm.billing_details and pm.billing_details.email),
                )

    def stripe_get_default_payment_method(self) -> stripe.PaymentMethod | None:
        if self.payment_provider != PaymentProvider.STRIPE:
            return None

        if self.external_id:
            subscription = stripe.Subscription.retrieve(
                self.external_id, expand=["default_payment_method"]
            )
            if subscription.default_payment_method:
                return subscription.default_payment_method

        customer_id = self.stripe_get_customer_id()
        customer = stripe.Customer.retrieve(
            customer_id, expand=["invoice_settings.default_payment_method"]
        )
        if (
            customer.invoice_settings
            and customer.invoice_settings.default_payment_method
        ):
            return customer.invoice_settings.default_payment_method

        return None

    def stripe_get_or_create_auto_invoice(
        self,
        amount_in_dollars: int,
        metadata_key: str,
    ) -> stripe.Invoice:
        """
        Fetches the relevant invoice, or creates one if it doesn't exist.

        This is the fallback order:
        - Fetch an open invoice that has `metadata_key` set, voiding any that can no longer be paid
        - Fetch a `metadata_key` invoice that was recently paid
        - Create an invoice with amount=`amount_in_dollars` and `metadata_key` set to true
        """
        customer_id = self.stripe_get_customer_id()
        invoices = stripe.Invoice.list(
            customer=customer_id,
            collection_method="charge_automatically",
            expand=["data.payment_intent"],
        )
        invoices = [
            inv
            for inv in invoices.data
            if inv.metadata and metadata_key in inv.metadata
        ]

        for inv in invoices:
            if inv.status != "open":
                continue
            # stripe keeps an invoice open after its payment intent is canceled, but
            # rejects every attempt to pay it, so reusing it would fail forever
            if inv.payment_intent and inv.payment_intent.status == "canceled":
                logger.info(f"Voiding {inv.id}: its payment intent was canceled")
                inv.void_invoice()
                continue
            return inv

        for inv in invoices:
            if (
                inv.status == "paid"
                and abs(time.time() - inv.created)
                < settings.AUTO_RECHARGE_COOLDOWN_SECONDS
            ):
                return inv

        return self.stripe_create_auto_invoice(
            amount_in_dollars=amount_in_dollars, metadata_key=metadata_key
        )

    def stripe_create_auto_invoice(self, *, amount_in_dollars: int, metadata_key: str):
        customer_id = self.stripe_get_customer_id()
        invoice = stripe.Invoice.create(
            customer=customer_id,
            collection_method="charge_automatically",
            metadata={metadata_key: True},
            auto_advance=False,
            pending_invoice_items_behavior="exclude",
        )
        stripe.InvoiceItem.create(
            customer=customer_id,
            invoice=invoice,
            price_data={
                "currency": "usd",
                "product": stripe_get_addon_product().id,
                "unit_amount_decimal": (
                    settings.ADDON_CREDITS_PER_DOLLAR / 100
                ),  # in cents
            },
            quantity=amount_in_dollars * settings.ADDON_CREDITS_PER_DOLLAR,
            currency="usd",
            metadata={metadata_key: True},
        )
        invoice.finalize_invoice(auto_advance=True)
        return invoice

    def stripe_get_customer_id(self) -> str:
        if self.payment_provider == PaymentProvider.STRIPE and self.external_id:
            subscription = stripe.Subscription.retrieve(self.external_id)
            return subscription.customer
        else:
            return self.workspace.get_or_create_stripe_customer().id

    def stripe_attempt_addon_purchase(self, amount_in_dollars: int) -> bool:
        from payments.webhooks import StripeWebhookHandler

        invoice = self.stripe_create_auto_invoice(
            amount_in_dollars=amount_in_dollars,
            metadata_key="addon",
        )
        if invoice.status != "open":
            return False
        pm = self.stripe_get_default_payment_method()
        if not pm:
            return False
        try:
            invoice = invoice.pay(payment_method=pm)
        except stripe.CardError as e:
            logger.warning(f"Card error while purchasing addon {e=}")
            return False
        if not invoice.paid:
            return False
        StripeWebhookHandler.handle_invoice_paid(self.workspace, invoice)
        return True

    def get_external_management_url(self) -> str:
        """
        Get URL to Stripe/PayPal for user to manage the subscription.
        """
        from routers.account import account_route

        match self.payment_provider:
            case PaymentProvider.PAYPAL:
                return str(
                    settings.PAYPAL_WEB_BASE_URL
                    / "myaccount"
                    / "autopay"
                    / "connect"
                    / self.external_id
                )
            case PaymentProvider.STRIPE:
                portal = stripe.billing_portal.Session.create(
                    customer=self.stripe_get_customer_id(),
                    return_url=get_app_route_url(account_route),
                )
                return portal.url
            case _:
                raise NotImplementedError(
                    f"Can't get management URL for subscription with provider {self.payment_provider}"
                )

    # monthly notifications and budget checks

    def has_sent_monthly_spending_notification_this_month(self) -> bool:
        return self.monthly_spending_notification_sent_at and (
            self.monthly_spending_notification_sent_at.strftime("%B %Y")
            == timezone.now().strftime("%B %Y")
        )

    def has_sent_monthly_budget_email_this_month(self) -> bool:
        return self.monthly_budget_email_sent_at and (
            self.monthly_budget_email_sent_at.strftime("%B %Y")
            == timezone.now().strftime("%B %Y")
        )

    def should_send_monthly_spending_notification(self) -> bool:
        assert self.has_workspace

        return bool(
            self.monthly_spending_notification_threshold
            and not self.has_sent_monthly_spending_notification_this_month()
            and self.workspace.get_dollars_spent_this_month()
            >= self.monthly_spending_notification_threshold
        )


class SeatTypeManager(models.Manager):
    def get_or_create_gooey_admin_seat_type(self) -> tuple["SeatType", bool]:
        from payments.models import SeatType

        return SeatType.objects.get_or_create(
            name="Gooey Admin",
            key=f"2026/{PricingPlan.TEAM.key}/gooey-admin",
            defaults=dict(
                monthly_charge=0,
                monthly_credit_limit=2_500,
                is_public=False,
                plan=PricingPlan.TEAM.db_value,
            ),
        )


class SeatType(models.Model):
    name = models.CharField(max_length=100)
    monthly_charge = models.PositiveIntegerField(default=0)
    monthly_credit_limit = models.PositiveIntegerField(default=0)

    key = models.CharField(
        max_length=100,
        unique=True,
        help_text="""
            A unique identifier for this seat type. Should not be changed once set.

            This is not displayed anywhere but used in the backend to calculate
            and store billing with third-party APIs e.g. Stripe.
            Recommended to use versioned strings (e.g. "2026/learner").
        """,
        editable=False,
    )

    is_public = models.BooleanField(
        default=False,
        help_text="""
            Whether this seat type is available for purchase by any workspace.
            If True, this seat type will be shown in the billing page.
        """,
    )
    plan = models.IntegerField(
        choices=PricingPlan.db_choices(),
        help_text="""
            The pricing plan this seat type is associated with.
            The seat type will only be available for selection under this plan.
        """,
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = SeatTypeManager()

    def __str__(self):
        from payments.credits import format_credits_as_dollars

        return f"{self.name} | {format_credits_as_dollars(self.monthly_credit_limit)} usage for ${self.monthly_charge:,}/month (Plan: {self.get_plan_display()})"


class SubscriptionSeat(models.Model):
    subscription = models.ForeignKey(
        Subscription, related_name="seats", on_delete=models.CASCADE
    )
    seat_type = models.ForeignKey(
        SeatType, related_name="seats", on_delete=models.PROTECT
    )

    assigned_to = models.OneToOneField(
        WorkspaceMembership,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="seat",
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["subscription", "assigned_to"],
                name="unique_subscription_seat_assignment",
            )
        ]

    def __str__(self):
        if self.assigned_to:
            return (
                f"{self.seat_type.name} (Assigned: {self.assigned_to.user.full_name()})"
            )
        else:
            return f"{self.seat_type.name}"


def nearest_choice(choices: list[int], value: float) -> int:
    # nearest choice that is less than or equal to the value (or the minimum choice if value is the least)
    return min(
        filter(lambda x: x <= value, choices),
        key=lambda x: abs(x - value),
        default=min(choices),
    )
