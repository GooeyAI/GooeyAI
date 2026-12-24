from __future__ import annotations

import datetime
import json
import traceback
from time import time

import fastapi
import requests
import sentry_sdk
from django.utils import timezone
from fastapi.responses import RedirectResponse
from firebase_admin import auth
from firebase_admin.exceptions import FirebaseError
from furl import furl
from loguru import logger
from starlette.responses import PlainTextResponse

import gooey_gui as gui
from app_users.models import (
    SSO_PROVIDER_EMAIL_DOMAINS,
    AppUser,
    FirebaseUserRefused,
    canonicalize_email,
    get_sso_provider_for_email,
    is_firebase_user_allowed,
    is_sso_trusted_email,
)
from daras_ai_v2 import settings
from daras_ai_v2.base import BasePageRequest
from daras_ai_v2.fastapi_tricks import (
    get_route_path,
    resolve_url,
)
from daras_ai_v2.settings import templates
from payments.credits import is_free_credits_daily_limit_reached
from routers.base_auth import DEFAULT_LOGIN_REDIRECT, get_login_url, safe_next_url
from routers.custom_api_router import CustomAPIRouter

FIREBASE_SESSION_COOKIE = "firebase_session"
ANONYMOUS_USER_COOKIE = "anonymous_user"
LOGIN_ERROR_SESSION_KEY = "login_error"


app = CustomAPIRouter()


@app.get("/login/")
def login(request: fastapi.Request):
    if request.user and not request.user.is_anonymous:
        return RedirectResponse(
            safe_next_url(request.query_params, default=DEFAULT_LOGIN_REDIRECT)
        )
    return render_login_page(
        request, login_error=request.session.pop(LOGIN_ERROR_SESSION_KEY, None)
    )


def render_login_page(request: fastapi.Request, *, login_error: str | None = None):
    from routers.account import invitation_route, load_invite_from_hashid_or_404

    login_sso_url = get_route_path(login_sso)
    next_url = request.query_params.get("next") or ""
    if next_url:
        login_sso_url = str(furl(login_sso_url, query_params={"next": next_url}))

    context = {
        "request": request,
        "login_sso_url": login_sso_url,
        "login_error": login_error,
    }

    try:
        if (
            (next_url := request.query_params.get("next"))
            and (match := resolve_url(next_url))
            and match.route.name == invitation_route.__name__
            and (invite_id := match.matched_params.get("invite_id"))
        ):
            context["invite"] = load_invite_from_hashid_or_404(invite_id)
    except Exception as e:
        traceback.print_exc()
        sentry_sdk.capture_exception(e)

    return templates.TemplateResponse("login_options.html", context=context)


@app.get("/login/sso/")
def login_sso(request: fastapi.Request):
    if request.user and not request.user.is_anonymous:
        return RedirectResponse(
            safe_next_url(request.query_params, default=DEFAULT_LOGIN_REDIRECT)
        )

    login_url = get_route_path(login)
    next_url = request.query_params.get("next") or ""
    if next_url:
        login_url = str(furl(login_url, query_params={"next": next_url}))

    context = {
        "request": request,
        "login_url": login_url,
        "login_error": request.session.pop(LOGIN_ERROR_SESSION_KEY, None),
    }
    return templates.TemplateResponse("login_sso.html", context=context)


async def form_data(request: fastapi.Request) -> dict:
    return dict(await request.form())


@app.post("/login/sso/")
def login_sso_submit(request: fastapi.Request, form: dict = fastapi.Depends(form_data)):
    """
    Finish an SSO sign-in. The browser sends an idToken if Firebase signed them in,
    or a pendingToken if it refused.

    Firebase allows one login per email, and refuses OIDC providers that don't
    mark emails as verified (Microsoft Entra) when the email already has another
    login (Google, email link, or created by us). So add the SSO provider to that
    login ourselves, if the provider owns the email's domain.

    Anyone can call this, so only trust what Firebase says about the token.
    """
    if form.get("idToken"):
        return authentication(request, form["idToken"])

    pending_token = form.get("pendingToken", "")
    login_data = sign_in_with_idp(pending_token)
    if login_data.get("needConfirmation"):
        email = login_data.get("email")
        if not is_sso_trusted_email(email, login_data.get("providerId")):
            return sso_error_redirect(
                request, f"{email} can't sign in with this organization."
            )
        existing_login = auth.get_user_by_email(email)
        if existing_login.disabled:
            return sso_error_redirect(
                request, refused_account_login_error(existing_login)
            )
        login_data = link_sso_to_login(pending_token, existing_login)
    id_token = login_data.get("idToken")
    if not id_token:
        return sso_error_redirect(request, "Something went wrong. Please try again.")
    return authentication(request, id_token)


def link_sso_to_login(pending_token: str, user: auth.UserRecord) -> dict:
    """Add the SSO provider to an existing login, and sign in to it."""
    if not user.email_verified:
        remove_sign_in_methods(user)
    # sign in as the existing login, to prove to firebase that we may change it
    login_data = sign_in_with_custom_token(user.uid)
    id_token = login_data.get("idToken")
    if not id_token:
        return login_data
    return sign_in_with_idp(pending_token, link_to_id_token=id_token)


def remove_sign_in_methods(user: auth.UserRecord):
    """
    Anyone can create a login with an email they don't own, and wait for its owner
    to sign in. Nobody has verified this email, so lock out whoever created it.
    """
    provider_ids = [info.provider_id for info in user.provider_data]
    if provider_ids:
        auth.update_user(user.uid, providers_to_delete=provider_ids)
    auth.revoke_refresh_tokens(user.uid)


def sign_in_with_custom_token(uid: str) -> dict:
    """
    Sign in as an existing login.
    https://cloud.google.com/identity-platform/docs/reference/rest/v1/accounts/signInWithCustomToken
    """
    custom_token = auth.create_custom_token(uid).decode()
    return call_firebase_auth_api("signInWithCustomToken", dict(token=custom_token))


def sign_in_with_idp(
    pending_token: str, *, link_to_id_token: str | None = None
) -> dict:
    """
    Retry an SSO sign-in that Firebase refused. With link_to_id_token, add the SSO
    provider to the login that token belongs to.
    https://cloud.google.com/identity-platform/docs/reference/rest/v1/accounts/signInWithIdp
    """
    body = dict(pendingToken=pending_token, requestUri=settings.APP_BASE_URL)
    if link_to_id_token:
        body["idToken"] = link_to_id_token
    return call_firebase_auth_api("signInWithIdp", body)


def call_firebase_auth_api(method: str, body: dict) -> dict:
    response = requests.post(
        f"https://identitytoolkit.googleapis.com/v1/accounts:{method}",
        params=dict(key=json.loads(settings.FIREBASE_CONFIG)["apiKey"]),
        # the web api key only accepts requests from our own site
        headers={"Referer": settings.APP_BASE_URL},
        json=dict(returnSecureToken=True) | body,
        timeout=30,
    )
    data = response.json()
    if not response.ok:
        logger.warning(f"{method} failed: {data.get('error', {}).get('message')}")
    return data


def sso_error_redirect(request: fastapi.Request, error: str) -> RedirectResponse:
    request.session[LOGIN_ERROR_SESSION_KEY] = error
    return RedirectResponse(
        str(furl(get_route_path(login_sso), query_params=request.query_params)),
        status_code=303,
    )


async def form_id_token(request: fastapi.Request):
    form = await request.form()
    return form.get("idToken", "")


@app.post("/login/")
def authentication(
    request: fastapi.Request, id_token: bytes = fastapi.Depends(form_id_token)
):
    ## Taken from https://firebase.google.com/docs/auth/admin/manage-cookies#create_session_cookie

    # To ensure that cookies are set only on recently signed in users, check auth_time in
    # ID token before creating a cookie.
    try:
        decoded_claims = auth.verify_id_token(id_token)
        # Only process if the user signed in within the last 5 minutes.
        if time() - decoded_claims["auth_time"] > 5 * 60:
            # User did not sign in recently. To guard against ID token theft,
            # require re-authentication.
            return PlainTextResponse(status_code=401, content="Recent sign in required")
        uid = decoded_claims["uid"]
        firebase_user = auth.get_user(uid)
        redirect_url = login_error_redirect(request, firebase_user, decoded_claims)
        if not redirect_url:
            redirect_url = start_login_session(request, id_token, firebase_user)
        # must be a redirect: the gooey-gui proxy (remix) swallows any other
        # response to a form POST
        return RedirectResponse(redirect_url, status_code=303)
    except auth.InvalidIdTokenError:
        return PlainTextResponse(status_code=401, content="Invalid ID token")
    except FirebaseError:
        return PlainTextResponse(
            status_code=401, content="Failed to create a session cookie"
        )


def login_error_redirect(
    request: fastapi.Request, user: auth.UserRecord, decoded_claims: dict
) -> str | None:
    """
    Don't sign in a user who has to use SSO, whose email we can't verify, or that
    aliases another account's inbox. The gooey-gui proxy (remix) only passes a
    redirect through from a form POST, anything else is swallowed and the GET is
    re-rendered — so flash the error via the session and return the login page url
    (the SSO one, if they have to use SSO) to redirect back to, keeping ?next.
    """
    error = sso_required_login_error(user, decoded_claims)
    if error:
        request.session[LOGIN_ERROR_SESSION_KEY] = error
        return str(furl(get_route_path(login_sso), query_params=request.query_params))
    error = refused_account_login_error(user) or alias_email_login_error(
        user.uid, user.email
    )
    if error:
        request.session[LOGIN_ERROR_SESSION_KEY] = error
        return str(furl(get_route_path(login), query_params=request.query_params))
    return None


def start_login_session(
    request: fastapi.Request, id_token: bytes, user: auth.UserRecord
) -> str:
    """
    Sign the user in with a session cookie, upgrade their anonymous account if
    they had one, and return the url to send them on to (?next).
    """
    expires_in = datetime.timedelta(days=14)
    session_cookie = auth.create_session_cookie(id_token, expires_in=expires_in)
    # start from an empty session, like logout leaves it: nothing from the
    # anonymous or previous user carries over, and the first page load picks
    # the default workspace for this user
    request.session.clear()
    request.session[FIREBASE_SESSION_COOKIE] = session_cookie
    # upgrade an anonymous account to a permanent account
    try:
        existing_user = AppUser.objects.get(uid=user.uid)
        if existing_user.is_anonymous:
            existing_user.copy_from_firebase_user(user)
    except AppUser.DoesNotExist:
        pass
    else:
        existing_user.last_login_at = timezone.now()
        existing_user.save(update_fields=["last_login_at"])
    return safe_next_url(request.query_params, default=DEFAULT_LOGIN_REDIRECT)


def sso_required_login_error(user: auth.UserRecord, decoded_claims: dict) -> str | None:
    """
    An email on a domain owned by an SSO provider may only sign in through that
    provider, not Google, email link, etc. And an SSO provider may only sign in
    emails on its own domains, even if Firebase says they are verified. Checks the
    provider used for this sign-in, since an account can have both Google and SSO
    linked.
    """
    if user.disabled:
        # refused_account_login_error has a message for these
        return None
    sign_in_provider = decoded_claims["firebase"]["sign_in_provider"]
    sso_provider = get_sso_provider_for_email(user.email)
    if sign_in_provider == sso_provider:
        return None
    if sso_provider:
        return (
            f"{user.email} must sign in via SSO. "
            "Please choose your organization below to continue."
        )
    if sign_in_provider in SSO_PROVIDER_EMAIL_DOMAINS:
        return f"{user.email} can't sign in with this organization."
    return None


def refused_account_login_error(user: auth.UserRecord) -> str | None:
    """
    Refuse disabled accounts, and any sign-in with an email we can't trust.
    Firebase lets anyone sign up with an email + password they don't own
    (straight through its public REST API), and leaves email_verified false.
    Our login page only offers email-link sign-in and Google, which verify the
    email, so refuse an unverified email — including existing accounts, which
    may have been created that way before this check.

    Same rule as account creation (is_firebase_user_allowed): SSO providers
    like Microsoft Entra don't send `email_verified`, so their emails are
    trusted only within the domains that provider's directory owns.
    """
    if is_firebase_user_allowed(user):
        return None
    if user.disabled:
        # need a separate msg for disabled account
        return (
            "This Gooey.AI account has been disabled. Contact us at "
            "support@gooey.ai if you think this is a mistake."
        )
    else:
        return (
            f"We couldn't verify {user.email}. Please sign in with the method you "
            "first used, or try Sign in with email."
        )


def alias_email_login_error(uid: str, email: str | None) -> str | None:
    """
    Gmail ignores dots and "+tags" in the local part, so `d.ra.fc@gmail.com`
    and `drafc+x@gmail.com` are the same inbox as `drafc@gmail.com`. If that
    inbox already has an account under another uid, refuse this sign-in and
    tell the user to use the canonical address.
    """
    if not email:
        return None
    canonical = canonicalize_email(email)
    if canonical == email.lower():
        return None
    owner = AppUser.objects.find_same_inbox(email)
    if not owner or owner.uid == uid:
        return None
    return (
        f"You can't sign in as {email}: this inbox already has an account as "
        f"{canonical}. Please sign in with {canonical} instead "
        f"(no dots or +tags in the email)."
    )


def authenticate_session(session: dict) -> AppUser | None:
    session_cookie = session.get(FIREBASE_SESSION_COOKIE)
    if not session_cookie:
        # Session cookie is unavailable. Check if anonymous user is available.
        anon_uid = session.get(ANONYMOUS_USER_COOKIE, {}).get("uid")
        if anon_uid:
            try:
                anon_user = AppUser.objects.get(uid=anon_uid)
                if anon_user.is_anonymous:
                    return anon_user
            except AppUser.DoesNotExist:
                # Anonymous user was deleted
                session.pop(ANONYMOUS_USER_COOKIE, None)
        # Session cookie is unavailable. Force user to login.
        return None

    user = _verify_session_cookie(session_cookie)
    if not user or user.is_disabled:
        # Session cookie was invalid, or the account has been disabled
        session.pop(FIREBASE_SESSION_COOKIE, None)
        return None

    return user


def _verify_session_cookie(firebase_cookie: str) -> AppUser | None:
    try:
        decoded_claims = auth.verify_session_cookie(firebase_cookie)
        return AppUser.objects.get_or_create_from_uid(decoded_claims["uid"])[0]
    except (
        auth.UserNotFoundError,
        auth.InvalidSessionCookieError,
        FirebaseUserRefused,
    ):
        # Session cookie is invalid, expired or revoked, or the account may not
        # sign in. Force user to login.
        return None


def init_firebase_anonymous_user(
    request: fastapi.Request | BasePageRequest,
) -> "AppUser":
    if not settings.ENABLE_FIREBASE_AUTH:
        raise gui.RedirectException(get_login_url(request))

    balance = settings.ANON_USER_FREE_CREDITS
    if is_free_credits_daily_limit_reached():
        balance = 0
    uid = auth.create_user().uid
    user = AppUser.objects.create(
        uid=uid,
        is_anonymous=True,
        balance=balance,
    )
    if isinstance(request, fastapi.Request):
        request.scope["user"] = user
    elif isinstance(request, BasePageRequest):
        request.user = user
    request.session[ANONYMOUS_USER_COOKIE] = dict(uid=user.uid)
    return user
