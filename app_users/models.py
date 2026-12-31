import hashlib
import typing
import uuid
from functools import cached_property

from daras_ai_v2 import safe_requests
from django.contrib.auth import hashers
from django.db import IntegrityError, models, transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.crypto import salted_hmac
from firebase_admin import auth
from furl import furl
from phonenumber_field.modelfields import PhoneNumberField

from bots.custom_fields import CustomURLField, StrippedTextField
from daras_ai.image_input import guess_ext_from_response, upload_file_from_bytes
from daras_ai_v2 import settings
from handles.models import Handle
from payments.plans import PricingPlan

if typing.TYPE_CHECKING:
    from phonenumber_field.phonenumber import PhoneNumber

    from workspaces.models import Workspace


class AppUserQuerySet(models.QuerySet):
    def get_or_create_from_uid(
        self, uid: str, defaults=None, **kwargs
    ) -> tuple["AppUser", bool]:
        kwargs.setdefault("uid", uid)
        # The get() needs to be targeted at the write database in order
        # to avoid potential transaction consistency problems.
        self._for_write = True
        try:
            return super().get(**kwargs), False
        except self.model.DoesNotExist:
            try:
                if settings.ENABLE_FIREBASE_AUTH:
                    firebase_user = auth.get_user(uid)
                    # refuse before matching by email
                    raise_if_firebase_user_refused(firebase_user)
                    # gmail dot/alias variants are the same inbox → same user
                    existing = self.find_same_inbox(firebase_user.email)
                    if existing:
                        return existing, False
                    user = self.model(**kwargs)
                    user.copy_from_firebase_user(firebase_user)
                else:
                    user = self.model(is_anonymous=False, balance=0, **kwargs)
                    user.save()
                return user, True
            except IntegrityError:
                try:
                    return self.get(**kwargs), False
                except self.model.DoesNotExist:
                    pass
                raise

    def get_or_create_from_email(
        self, email: str, defaults=None, **kwargs
    ) -> tuple["AppUser", bool]:
        kwargs.setdefault("email", email)
        # The get() needs to be targeted at the write database in order
        # to avoid potential transaction consistency problems.
        self._for_write = True
        try:
            return super().get(**kwargs), False
        except self.model.DoesNotExist:
            try:
                if settings.ENABLE_FIREBASE_AUTH:
                    user = self.model(**kwargs)
                    user.copy_from_firebase_user(
                        get_or_create_firebase_user_by_email(email)[0]
                    )
                else:
                    user = self.model(
                        uid=str(uuid.uuid4()), is_anonymous=False, balance=0, **kwargs
                    )
                    user.save()
                return user, True
            except IntegrityError:
                try:
                    return self.get(**kwargs), False
                except self.model.DoesNotExist:
                    pass
                raise

    def find_same_inbox(self, email: str | None) -> typing.Optional["AppUser"]:
        """
        Return the existing user that owns this email's inbox, if any.

        Gmail ignores dots in the local part, ignores anything after "+", and
        treats googlemail.com as an alias of gmail.com — so all those variants
        are the same inbox, and we treat them as the same user. New users are
        stored with the canonical spelling, so an exact match on either the
        address as entered or its canonical form is enough (and uses the
        unique index on email).
        """
        if not email:
            return None
        canonical = canonicalize_email(email)
        # no ORDER BY: both predicates hit the unique index on email and there
        # are at most two matches, so just take whichever the db returns
        users = list(self.filter(Q(email=email) | Q(email=canonical))[:2])
        if users:
            return users[0]
        else:
            return None


def get_or_create_firebase_user_by_email(
    email: str,
) -> tuple[auth.UserRecord, bool]:
    try:
        return auth.get_user_by_email(email), False
    except auth.UserNotFoundError:
        try:
            return auth.create_user(email=email), True
        except auth.EmailAlreadyExistsError:
            try:
                return auth.get_user_by_email(email), False
            except auth.UserNotFoundError:
                pass
            raise


class FirebaseUserRefused(Exception):
    """The Firebase account is disabled or its email is unverified."""


class PaymentProvider(models.IntegerChoices):
    STRIPE = 1, "Stripe"
    PAYPAL = 2, "PayPal"


class AppUser(models.Model):
    uid = models.CharField(max_length=128, unique=True)

    password = models.CharField(max_length=255, blank=True, default="")

    display_name = models.TextField("name", blank=True)
    email = models.EmailField(null=True, blank=True, unique=True)
    phone_number = PhoneNumberField(null=True, blank=True)
    is_anonymous = models.BooleanField()
    is_disabled = models.BooleanField(default=False)
    photo_url = CustomURLField(default="", blank=True)

    balance = models.IntegerField(
        "bal", help_text="[Deprecated]", default=None, null=True, blank=True
    )
    stripe_customer_id = models.CharField(
        max_length=255, default="", blank=True, help_text="[Deprecated]"
    )
    is_paying = models.BooleanField("paid", default=False, help_text="[Deprecated]")
    low_balance_email_sent_at = models.DateTimeField(
        null=True, blank=True, help_text="[Deprecated]"
    )
    subscription = models.OneToOneField(
        "payments.Subscription",
        on_delete=models.SET_NULL,
        related_name="user",
        null=True,
        blank=True,
        help_text="[Deprecated]",
    )

    created_at = models.DateTimeField(
        "created", editable=False, blank=True, default=timezone.now
    )
    updated_at = models.DateTimeField(auto_now=True)
    upgraded_from_anonymous_at = models.DateTimeField(null=True, blank=True)
    last_login_at = models.DateTimeField(null=True, blank=True)

    disable_safety_checker = models.BooleanField(default=False)

    banner_url = CustomURLField(blank=True, default="")
    bio = StrippedTextField(blank=True, default="")
    company = models.CharField(max_length=255, blank=True, default="")
    github_username = models.CharField(max_length=255, blank=True, default="")
    website_url = CustomURLField(blank=True, default="")

    disable_rate_limits = models.BooleanField(default=False)

    objects = AppUserQuerySet.as_manager()

    def __str__(self):
        return f"{self.display_name} ({self.email or self.phone_number or self.uid})"

    ##
    # mirrors django.contrib.auth.models.AbstractBaseUser, used for local auth
    ##

    def get_username(self) -> str:
        return str(self)

    def set_password(self, raw_password: str):
        self.password = hashers.make_password(raw_password)

    def check_password(self, raw_password: str) -> bool:
        def setter(raw_password):
            # re-hash with the latest hashing params on successful login
            self.set_password(raw_password)
            self.save(update_fields=["password"])

        return hashers.check_password(raw_password, self.password, setter)

    def set_unusable_password(self):
        # set a value that will never be a valid hash
        self.password = hashers.make_password(None)

    def has_usable_password(self) -> bool:
        return bool(self.password and hashers.is_password_usable(self.password))

    def get_session_auth_hash(self) -> str:
        """HMAC of the password field, used to invalidate sessions on password change."""
        return salted_hmac(
            "app_users.models.AppUser.get_session_auth_hash",
            self.password,
            algorithm="sha256",
        ).hexdigest()

    def first_name_possesive(self, fallback: str = "My") -> str:
        first_name = self.first_name(fallback=fallback)
        if first_name == "My":
            return first_name
        elif first_name.endswith("s"):
            return first_name + "'"
        else:
            return first_name + "'s"

    def first_name(self, *, fallback: str = "Anon") -> str:
        return self.full_name(fallback=fallback).split(" ")[0]

    def full_name(
        self,
        *,
        current_user: typing.Optional["AppUser"] = None,
        fallback: str = "Anonymous",
    ) -> str:
        if self.display_name:
            name = self.display_name
        elif self.email:
            name = self.email.split("@")[0]
        elif self.phone_number:
            name = obscure_phone_number(self.phone_number)
        else:
            return fallback
        if current_user and self == current_user:
            name += " (You)"
        return name

    def copy_from_firebase_user(self, user: auth.UserRecord) -> "AppUser":
        from payments.credits import is_free_credits_daily_limit_reached

        raise_if_firebase_user_refused(user)

        # copy data from firebase user
        self.uid = user.uid
        self.is_disabled = user.disabled
        self.display_name = user.display_name or ""
        if user.email:
            self.email = canonicalize_email(str(user.email))
        if user.phone_number:
            self.phone_number = str(user.phone_number)
        self.created_at = timezone.datetime.fromtimestamp(
            user.user_metadata.creation_timestamp / 1000
        )

        # retrieve photo from firebase and upload to cloud storage
        if user.photo_url:
            response = safe_requests.get(user.photo_url)
            if response.ok:
                ext = guess_ext_from_response(response)
                self.photo_url = upload_file_from_bytes(
                    f"user_photo_{user.uid}{ext}", response.content
                )

        # firebase doesnt provide is_anonymous field, so we have to infer it
        is_anonymous_now = not (user.display_name or user.email or user.phone_number)
        if not is_anonymous_now:  # user is not anonymous, they might have upgraded
            if self.is_anonymous is None:
                # is_anonymous is not set, assume user upgraded at time of creation
                self.upgraded_from_anonymous_at = self.created_at
            elif self.is_anonymous:
                # user upgraded from anonymous to permanent, record this event
                self.upgraded_from_anonymous_at = timezone.now()
        self.is_anonymous = is_anonymous_now

        # get existing balance or set free credits
        if is_free_credits_daily_limit_reached():
            self.balance = 0
        elif self.is_anonymous:
            self.balance = settings.ANON_USER_FREE_CREDITS
        elif any(
            # phone numbers are cheap to buy in bulk, so they don't count as
            # verified and don't earn free signup credits
            provider.provider_id not in ("password", "phone")
            for provider in user.provider_data
        ) or (
            self.email
            and "+" not in self.email
            and self.email.split("@")[-1].lower() in settings.VERIFIED_EMAIL_DOMAINS
        ):
            self.balance = settings.VERIFIED_EMAIL_USER_FREE_CREDITS
        else:
            self.balance = 0

        self.save()
        workspace, _ = self.get_or_create_personal_workspace()

        if not self.is_anonymous:
            with transaction.atomic():
                if handle := Handle.create_default_for_workspace(workspace):
                    workspace.handle = handle
                    workspace.save()

        return self

    def get_or_create_personal_workspace(self) -> tuple["Workspace", bool]:
        from workspaces.models import Workspace

        return Workspace.objects.get_or_create_from_user(self)

    @cached_property
    def cached_workspaces(self) -> list["Workspace"]:
        from workspaces.models import Workspace

        return list(
            Workspace.objects.select_related("created_by")
            .filter(memberships__user=self, memberships__deleted__isnull=True)
            .order_by("-is_personal", "-created_at")
        ) or [self.get_or_create_personal_workspace()[0]]

    def get_handle(self) -> Handle | None:
        workspace, _ = self.get_or_create_personal_workspace()
        return workspace.handle

    def get_anonymous_token(self):
        return auth.create_custom_token(self.uid).decode()

    def get_photo(self) -> str:
        return self.photo_url or get_placeholder_profile_image(self.uid)

    def is_admin(self) -> bool:
        return bool(self.email and self.email in settings.ADMIN_EMAILS)


class TransactionReason(models.IntegerChoices):
    DEDUCT = 1, "Deduct"
    ADDON = 2, "Addon"

    SUBSCRIBE = 3, "Subscribe"
    SUBSCRIPTION_CREATE = 4, "Sub-Create"
    SUBSCRIPTION_CYCLE = 5, "Sub-Cycle"
    SUBSCRIPTION_UPDATE = 6, "Sub-Update"
    MEMBER_LIMIT_RESET = 8, "Sub-Limit-Reset"
    MEMBER_SEAT_CHANGE = 9, "Sub-Seat-Change"

    AUTO_RECHARGE = 7, "Auto-Recharge"


class AppUserTransaction(models.Model):
    workspace = models.ForeignKey(
        "workspaces.Workspace",
        on_delete=models.CASCADE,
        related_name="transactions",
    )
    user = models.ForeignKey(
        "AppUser",
        on_delete=models.CASCADE,
        related_name="transactions",
        null=True,
        default=None,
        blank=True,
        help_text="The user who initiated this transaction",
    )
    member = models.ForeignKey(
        "workspaces.WorkspaceMembership",
        on_delete=models.SET_NULL,
        related_name="transactions",
        null=True,
        default=None,
        blank=True,
        help_text="The workspace member whose balance was updated by this transaction.",
    )
    invoice_id = models.CharField(
        max_length=255,
        unique=True,
        help_text="The Payment Provider's Invoice ID for this transaction.<br>"
        "For Gooey, this will be of the form 'gooey_in_{uuid}'",
    )

    amount = models.IntegerField(
        help_text="The amount (Gooey credits) added/deducted in this transaction.<br>"
        "Positive for credits added, negative for credits deducted."
    )
    end_balance = models.IntegerField(
        help_text="The end balance (Gooey credits) of the user after this transaction"
    )

    payment_provider = models.IntegerField(
        choices=PaymentProvider.choices,
        null=True,
        blank=True,
        default=None,
        help_text="The payment provider used for this transaction.<br>"
        "If this is provided, the Charged Amount should also be provided.",
    )
    charged_amount = models.PositiveIntegerField(
        help_text="The charged dollar amount in the currency’s smallest unit.<br>"
        "E.g. for 10 USD, this would be of 1000 (that is, 1000 cents).<br>"
        "<a href='https://stripe.com/docs/currencies'>Learn More</a>",
        default=0,
    )

    reason = models.IntegerField(
        choices=TransactionReason.choices,
        help_text="The reason for this transaction.<br><br>"
        f"{TransactionReason.DEDUCT.label}: Credits deducted due to a run.<br>"
        f"{TransactionReason.ADDON.label}: User purchased an add-on.<br>"
        f"{TransactionReason.SUBSCRIBE.label}: Applies to subscriptions where no distinction was made between create, update and cycle.<br>"
        f"{TransactionReason.SUBSCRIPTION_CREATE.label}: A subscription was created.<br>"
        f"{TransactionReason.SUBSCRIPTION_CYCLE.label}: A subscription advanced into a new period.<br>"
        f"{TransactionReason.SUBSCRIPTION_UPDATE.label}: A subscription was updated.<br>"
        f"{TransactionReason.AUTO_RECHARGE.label}: Credits auto-recharged due to low balance.",
    )
    plan = models.IntegerField(
        choices=PricingPlan.db_choices(),
        help_text="User's plan at the time of this transaction.",
        null=True,
        blank=True,
        default=None,
    )

    created_at = models.DateTimeField(editable=False, blank=True, default=timezone.now)

    class Meta:
        verbose_name = "Transaction"
        constraints = [
            models.CheckConstraint(
                # either user or workspace must be present
                check=models.Q(user__isnull=False) | models.Q(workspace__isnull=False),
                name="user_or_workspace_present",
            )
        ]
        indexes = [
            models.Index(fields=["workspace", "amount", "-created_at"]),
            models.Index(fields=["-created_at"]),
        ]

    def __str__(self):
        return f"{self.invoice_id} ({self.amount})"

    def save(self, *args, **kwargs):
        if self.reason is None:
            if self.amount <= 0:
                self.reason = TransactionReason.DEDUCT
            else:
                self.reason = TransactionReason.ADDON
        super().save(*args, **kwargs)

    def reason_note(self) -> str:
        match self.reason:
            case (
                TransactionReason.SUBSCRIPTION_CREATE
                | TransactionReason.SUBSCRIPTION_CYCLE
                | TransactionReason.SUBSCRIPTION_UPDATE
                | TransactionReason.SUBSCRIBE
            ):
                ret = "Subscription payment"
                if self.plan:
                    ret += f": {PricingPlan.from_db_value(self.plan).title}"
                return ret
            case TransactionReason.MEMBER_LIMIT_RESET:
                ret = "Member Limit Reset"
                if self.member:
                    ret += f": {self.member.user.full_name()}"
                return ret
            case TransactionReason.MEMBER_SEAT_CHANGE:
                ret = "Member Seat Change"
                if self.member:
                    ret += f": {self.member.user.full_name()}"
                return ret
            case TransactionReason.AUTO_RECHARGE:
                return "Auto recharge"
            case TransactionReason.ADDON:
                return "Addon purchase"
            case TransactionReason.DEDUCT:
                return "Run deduction"

    def payment_provider_url(self) -> str | None:
        match self.payment_provider:
            case PaymentProvider.STRIPE:
                return str(
                    furl("https://dashboard.stripe.com/invoices/") / self.invoice_id
                )
            case PaymentProvider.PAYPAL:
                return str(
                    furl("https://www.paypal.com/unifiedtransactions/details/payment/")
                    / self.invoice_id
                )


def get_placeholder_profile_image(seed: str) -> str:
    hash = hashlib.md5(seed.encode()).hexdigest()
    return f"https://gravatar.com/avatar/{hash}?d=robohash&size=150"


def obscure_phone_number(phone_number: "PhoneNumber") -> str:
    """
    Obscure the phone number by replacing the middle digits with asterisks.
    """
    country_code = phone_number.country_code
    national_number = str(phone_number.national_number)

    return "".join(
        [
            (country_code and f"+{country_code}" or ""),
            national_number[:3],
            "*" * len(national_number[3:-3]),
            national_number[-3:],
        ]
    )


def raise_if_firebase_user_refused(user: auth.UserRecord):
    if not is_firebase_user_allowed(user):
        raise FirebaseUserRefused(user.uid)


def is_firebase_user_allowed(user: auth.UserRecord) -> bool:
    """
    The account isn't disabled, and either has no email (phone or anonymous
    sign-in, nothing to verify), has a verified email, or a linked SSO provider
    asserted that same email within a domain its directory owns
    (see is_sso_trusted_email).
    """
    if user.disabled:
        return False
    if not user.email or user.email_verified:
        return True
    email = user.email.lower()
    for info in user.provider_data:
        # the provider must have asserted the account's own email, not another one
        if (info.email or "").lower() != email:
            continue
        if is_sso_trusted_email(info.email, info.provider_id):
            return True
    return False


# email domains (and their subdomains) each SSO provider's directory owns
SSO_PROVIDER_EMAIL_DOMAINS = {
    "oidc.rca": ("rca.ac.uk",),
    "saml.remitly": ("remitly.com",),
}


def get_sso_provider_for_email(email: str | None) -> str | None:
    """The SSO provider whose directory owns this email's domain, if any."""
    for provider_id in SSO_PROVIDER_EMAIL_DOMAINS:
        if is_sso_trusted_email(email, provider_id):
            return provider_id
    return None


def is_sso_trusted_email(email: str | None, provider_id: str | None) -> bool:
    """
    SSO providers like Microsoft Entra don't send `email_verified`, so Firebase
    leaves their emails unverified. Trust such an email only for the domains
    that provider's directory owns, so the provider (its admins, or guests in
    its directory) can't be used to claim an address outside them.
    """
    if not email:
        return False
    domain = email.rpartition("@")[2].lower()
    for trusted in SSO_PROVIDER_EMAIL_DOMAINS.get(provider_id, ()):
        # the domain itself, or one of its subdomains (not a lookalike suffix)
        if domain == trusted or domain.endswith("." + trusted):
            return True
    return False


GMAIL_DOMAINS = {"gmail.com", "googlemail.com"}


def canonicalize_email(email: str | None) -> str | None:
    """Lower-case the address; for gmail, strip dots and "+tags" from the
    local part and fold googlemail.com into gmail.com."""
    if not email:
        return email
    email = email.strip().lower()
    local, sep, domain = email.rpartition("@")
    if not sep or domain not in GMAIL_DOMAINS:
        return email
    local = local.split("+")[0].replace(".", "")
    return f"{local}@gmail.com"
