__import__("gooeysite.wsgi")  # Note: this must always be at the top

import logging
import traceback
from contextlib import asynccontextmanager
from time import time

import anyio
from decouple import config
from fastapi import FastAPI
from fastapi.exception_handlers import http_exception_handler
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException
from starlette.middleware.authentication import AuthenticationMiddleware
from starlette.middleware.sessions import SessionMiddleware
from starlette.datastructures import MutableHeaders
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.types import Message, Scope
from starlette.status import (
    HTTP_404_NOT_FOUND,
    HTTP_405_METHOD_NOT_ALLOWED,
)

import url_shortener.routers as url_shortener
from auth.auth_backend import (
    SessionAuthBackend,
)
from daras_ai_v2 import settings, gooey_builder, language_model_settings_widgets
from daras_ai_v2.github_tools import github_url_for_exc
from daras_ai_v2.settings import templates
from memory import routers as memory_routers
from routers import (
    account,
    ask_gooey_new,
    facebook_api,
    api,
    root,
    slack_api,
    paypal,
    stripe,
    broadcast_api,
    bots_api,
    twilio_api,
    telegram_api,
    static_pages,
    onedrive_api,
    workspace,
)
from routers import live_transcribe_api, twilio_ws_api
from daras_ai_v2.openapi_tricks import patch_custom_schema_fastapi
from routers import base_auth
from widgets import bulk_eco_cost, history, workflow_queries


@asynccontextmanager
async def lifespan(app: FastAPI):
    limiter = anyio.to_thread.current_default_thread_limiter()
    limiter.total_tokens = config("MAX_THREADS", default=limiter.total_tokens, cast=int)
    patch_custom_schema_fastapi(app)
    yield


app = FastAPI(title="GOOEY.AI", docs_url=None, redoc_url=None, lifespan=lifespan)

app.mount(
    "/static/styles",
    StaticFiles(directory="gooey-gui/app/styles"),
    name="gooey-gui-styles",
)
app.mount("/static", StaticFiles(directory="static"), name="static")

if not settings.GS_BUCKET_NAME:
    # local storage: ensure the media dir exists so freshly-uploaded files are
    # served without a restart (uploads create subdirs lazily)
    settings.MEDIA_ROOT.mkdir(parents=True, exist_ok=True)
    app.mount(
        settings.MEDIA_URL, StaticFiles(directory=settings.MEDIA_ROOT), name="media"
    )

api_routers = [
    bots_api.app,
    api.app,
    broadcast_api.app,
]
for router in api_routers:
    app.include_router(router)

app_routers = [
    account.app,
    ask_gooey_new.app,
    memory_routers.app,
    facebook_api.app,
    onedrive_api.app,
    slack_api.router,
    workspace.app,
    url_shortener.app,
    paypal.router,
    stripe.router,
    twilio_api.router,
    telegram_api.router,
    static_pages.app,
    twilio_ws_api.app,
    live_transcribe_api.app,
    gooey_builder.router,
    language_model_settings_widgets.router,
    base_auth.app,
    bulk_eco_cost.app,
    history.app,
    workflow_queries.router,
]

if settings.ENABLE_FIREBASE_AUTH:
    from routers import firebase_auth

    app_routers.append(firebase_auth.app)
else:
    from routers import local_auth

    app_routers.append(local_auth.app)

for router in app_routers:
    app.include_router(router, include_in_schema=False)

# this has a catch-all route, so it must be last
app.include_router(root.app, include_in_schema=False)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.add_middleware(AuthenticationMiddleware, backend=SessionAuthBackend())
app.add_middleware(SessionMiddleware, secret_key=settings.SECRET_KEY)


@app.add_middleware
def no_store_signed_in_pages_middleware(app):
    # Pages rendered for a signed-in user must not be cached, so the back
    # button re-checks auth with the server instead of replaying the page.
    async def middleware(scope, receive, send):
        async def send_wrapper(message):
            if message["type"] == "http.response.start":
                _set_no_store_for_signed_in_page(scope, message)
            await send(message)

        await app(scope, receive, send_wrapper)

    return middleware


def _set_no_store_for_signed_in_page(scope: Scope, message: Message) -> None:
    user = scope.get("user")
    if not user or user.is_anonymous:
        return
    headers = MutableHeaders(scope=message)
    if "X-GOOEY-GUI-ROUTE" not in headers:
        return
    headers.setdefault("Cache-Control", "no-store")


if config("ROBOTS_NOINDEX", default=False, cast=bool):

    @app.middleware("http")
    async def noindex_middleware(request: Request, call_next):
        response = await call_next(request)
        response.headers["X-Robots-Tag"] = "noindex, nofollow"
        return response


@app.add_middleware
def request_time_middleware(app):
    logger = logging.getLogger("uvicorn.time")

    async def middleware(scope, receive, send):
        start_time = time()
        await app(scope, receive, send)
        response_time = (time() - start_time) * 1000
        logger.info(
            f"{scope.get('method')} {scope.get('path')} - {response_time:.3f} ms"
        )

    return middleware


@app.exception_handler(HTTP_404_NOT_FOUND)
@app.exception_handler(HTTP_405_METHOD_NOT_ALLOWED)
async def not_found_exception_handler(request: Request, exc: HTTPException):
    return await _exc_handler(request, exc, "errors/404.html")


@app.exception_handler(Exception)
async def server_error_exception_handler(request: Request, exc: Exception):
    return await _exc_handler(request, exc, "errors/unknown.html")


async def _exc_handler(request: Request, exc: Exception, template_name: str):
    from celeryapp.tasks import err_msg_for_exc

    if request.headers.get("X-GOOEY-GUI-ROUTE"):
        return templates.TemplateResponse(
            template_name,
            context=dict(
                request=request,
                settings=settings,
                error=err_msg_for_exc(exc),
                github_url=github_url_for_exc(exc),
                traceback=traceback.format_exc(),
            ),
            status_code=getattr(exc, "status_code", None) or 500,
        )
    elif isinstance(exc, HTTPException):
        return await http_exception_handler(request, exc)
    else:
        return JSONResponse(
            dict(
                detail=err_msg_for_exc(exc),
                github_url=github_url_for_exc(exc),
                traceback=traceback.format_exc(),
            ),
            status_code=500,
        )


if __name__ == "__main__":
    from gooey_gui.core.reloader import runserver

    runserver(
        "server:app",
        port=8080,
        reload=True,
        reload_excludes=["models/*", "models.py", "admin.py", "api.py"],
    )
