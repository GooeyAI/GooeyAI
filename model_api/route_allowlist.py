"""
Serve only the routes that clients use. LiteLLM has hundreds more, some of them
public, and adds new ones in most releases.
"""

from fastapi import FastAPI
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from model_api.gooey_auth import INFERENCE_ROUTES

ALLOWED_ROUTES = {*INFERENCE_ROUTES, "/health/liveliness", "/health/models"}


def close_other_routes(app: FastAPI):
    # app.add_middleware() refuses once the app has started, and the startup hooks run
    # after that. This also puts the check before all of LiteLLM's own middleware.
    app.middleware_stack = RouteAllowlist(app.middleware_stack)


class RouteAllowlist:
    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send):
        if scope["type"] == "websocket":
            # none of the allowed routes use websockets
            await send({"type": "websocket.close", "code": 1008})
        elif scope["type"] == "http" and scope["path"] not in ALLOWED_ROUTES:
            response = JSONResponse({"detail": "Not Found"}, status_code=404)
            await response(scope, receive, send)
        else:
            await self.app(scope, receive, send)
