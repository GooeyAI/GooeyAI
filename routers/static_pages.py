import os.path

import requests
from fastapi import HTTPException
from starlette.requests import Request
from starlette.responses import (
    HTMLResponse,
    RedirectResponse,
    Response,
)
from starlette.status import HTTP_308_PERMANENT_REDIRECT

from app_users.models import AppUser
from daras_ai_v2 import settings
from daras_ai_v2.settings import templates
from routers.custom_api_router import CustomAPIRouter

app = CustomAPIRouter()


# Keep the existing marker for compatibility with deployed pages. Astro owns
# URL resolution. The proxy only inserts analytics here.
GTAG_PLACEHOLDER = "<!-- GOOEY-BASE-HREF -->"


def serve_static_file(request: Request) -> Response | None:
    """Proxy unmatched urls to the `gooey-static-pages` Cloudflare Pages site.

    Pages without a file extension (e.g. `/sovereign`) are fetched as html and
    returned inline so the gooey.ai url stays in the address bar. Anything with a
    file extension is redirected straight to the Cloudflare Pages cdn -- the proxied
    html already points its assets there, so this is only a
    fallback for stray asset requests and avoids proxying large files.
    The one exception is `pages-sitemap.xml`, proxied because crawlers only accept a
    sitemap served from the host whose urls it lists.
    """
    if not settings.CLOUDFLARE_PAGES_URL:
        raise HTTPException(status_code=404)

    relpath = request.url.path.strip("/") or "index"
    cdn_url = os.path.join(settings.CLOUDFLARE_PAGES_URL, relpath)

    if relpath == "pages-sitemap.xml":
        return proxy_sitemap(cdn_url)

    # assets are served straight from the cdn
    if os.path.splitext(relpath)[1]:
        return RedirectResponse(cdn_url, status_code=HTTP_308_PERMANENT_REDIRECT)

    # html pages are proxied so the gooey.ai url is preserved
    r = requests.get(cdn_url, headers={"Cache-Control": "no-cache"})
    if not r.ok:
        raise HTTPException(status_code=404)
    return HTMLResponse(
        inject_dynamic_html(request.user, r.text), status_code=r.status_code
    )


def proxy_sitemap(cdn_url: str) -> Response:
    # A 503 makes crawlers retry later; an error page would be read as the sitemap.
    try:
        r = requests.get(cdn_url, timeout=10)
        r.raise_for_status()
    except requests.RequestException:
        raise HTTPException(status_code=503)
    if not r.content or "xml" not in r.headers.get("content-type", ""):
        raise HTTPException(status_code=503)
    return Response(r.content, media_type="application/xml")


def inject_dynamic_html(user: AppUser | None, html: str) -> str:
    gtag = templates.get_template("gtag.html").render().strip()
    html = html.replace(GTAG_PLACEHOLDER, gtag, 1)

    # replace login button with user's name if logged in
    if user and not user.is_anonymous:
        html = html.replace(
            ">Login<",
            f">Hi, {user.first_name() or user.email or user.phone_number or 'Anon'}<",
            1,
        )

    return html
