"""
Where a website's files live, and the two moments they move.

A website run's state holds `site_dir`, the bucket folder its files are in:

- `.sites/<website>/work/` in the website's workspace files: the working copy, shared by
  everyone who can edit it and by every run made since the last publish.
- `.sites/new/<run>/`: the working copy of a website not saved yet, or of someone who
  can't edit the website, copied from its published version.
- `site-versions/<website>/<key>/` beside the workspace files, outside the folder the
  function sandbox mounts: a published version's frozen copy, which only publishing writes.

A run made for an Ask Gooey message (`SavedRun.clone`) gets the right working copy, and
publishing a version (`PublishedRun.add_version`) freezes one. A folder is only used
through `get_site_dir`, since a run's state is its author's to set.
"""

from __future__ import annotations

import html
import re
import typing
from datetime import timedelta
from urllib.parse import quote

from django.template.defaultfilters import filesizeformat
from google.cloud import storage

from bots.models import PublishedRun, SavedRun
from daras_ai_v2 import gcs_v2
from daras_ai_v2.crypto import get_random_doc_id
from gooey_gui.types.website_props import WebsiteFile, WebsitePageProps

SITES_DIR = ".sites"
VERSIONS_DIR = "site-versions"
INDEX_FILE = "index.html"
# HTML up to this size is embedded in the page (srcdoc), so it never expires
MAX_INLINE_HTML_BYTES = 1_000_000
MAX_SHOWN_FILE_BYTES = 200_000
TEXT_FILE_EXTENSIONS = {"html", "htm", "css", "js", "json", "txt", "md", "svg", "csv"}
# scripts, forms and popups run; the page gets an opaque origin, so it can't reach Gooey
FRAME_SANDBOX = "allow-scripts allow-forms allow-popups allow-popups-to-escape-sandbox"
FRAME_ALLOW = (
    "camera *; microphone *; display-capture *; fullscreen *; "
    "clipboard-write *; geolocation *; autoplay *"
)


# Esc in the frame, for the Gooey page around it; not when the page used Esc itself
ESCAPE_RELAY_SCRIPT = (
    "<script>addEventListener('keydown',function(e){"
    "if(e.key==='Escape'&&!e.defaultPrevented)parent.postMessage('gooey-website:escape','*')"
    "})</script>"
)


def prepare_website_clone(run: SavedRun, *, source: SavedRun) -> None:
    """Point a run made from `source` at the working copy its author may edit."""
    pr = run.parent_published_run()
    source_dir = get_site_dir(source, pr)
    if pr and not pr.is_root() and can_edit_website(run, pr):
        site_dir = get_work_dir(pr)
        sync_work_dir(pr, source_dir)
    else:
        site_dir = get_draft_dir(run, source_dir)
    run.state = run.state | dict(site_dir=site_dir)


def freeze_website_version(pr: PublishedRun, saved_run: SavedRun) -> None:
    """
    Before a version is added: copy the run's working files into a frozen folder for it,
    so later edits to the working copy can't change a published version. Publishing an
    older version again makes it the working copy.
    """
    site_dir = get_site_dir(saved_run, pr)
    if not site_dir:
        return
    if is_frozen_dir(site_dir):
        # the same version again (e.g. only its sharing changed) leaves the working copy
        if saved_run.id != pr.saved_run_id:
            copy_dir(site_dir, get_work_dir(pr))
        return
    frozen = get_version_dir(pr, get_random_doc_id())
    copy_dir(site_dir, frozen)
    saved_run.state = saved_run.state | dict(site_dir=frozen)
    saved_run.save(update_fields=["state", "updated_at"])


def get_website_page_props(site_dir: str, *, title: str) -> WebsitePageProps:
    """What the page shows for a run: its index.html in a frame, and its files."""
    srcdoc, src = read_site_html(site_dir)
    return WebsitePageProps(
        title=title,
        srcdoc=srcdoc,
        src=src,
        sandbox=FRAME_SANDBOX,
        allow=FRAME_ALLOW,
        files=list_site_files(site_dir),
        empty_message="This website has no index.html yet. Ask Gooey to make one.",
    )


def read_site_html(site_dir: str) -> tuple[str | None, str | None]:
    """
    (srcdoc, src) for the folder's index.html: the page embedded, up to
    MAX_INLINE_HTML_BYTES, and a signed link to it. The frame shows srcdoc when there is
    one; the link opens the page in its own tab, at a real origin that isn't Gooey's,
    where it can use the camera and microphone (a sandboxed frame's opaque origin can't).
    Both None when there's no index.html.
    """
    if not site_dir:
        return None, None
    blob = _bucket().get_blob(site_dir + INDEX_FILE)
    if not blob:
        return None, None
    # files the sandbox writes through its bucket mount have no content type
    src = get_signed_url(blob, content_type="text/html")
    if (blob.size or 0) > MAX_INLINE_HTML_BYTES:
        return None, src
    return get_embeddable_html(blob.download_as_text()), src


def get_embeddable_html(html: str) -> str:
    """
    Adds `<base href="about:srcdoc">` so `#...` links and `history.replaceState` work in the
    frame; without it they resolve against the Gooey address and throw. Relative links to
    other files don't load. A page's own `<base>` is kept.

    Also adds a script passing Esc up to the Gooey page: key presses inside the frame never
    reach it, and Esc is how full screen exits.
    """
    head = ESCAPE_RELAY_SCRIPT
    if not re.search(r"<base\b", html, re.IGNORECASE):
        head = '<base href="about:srcdoc">' + head
    # after <head>, or after the doctype so the page stays out of quirks mode
    match = re.search(r"<head\b[^>]*>", html, re.IGNORECASE) or re.match(
        r"\s*<!doctype[^>]*>", html, re.IGNORECASE
    )
    if not match:
        return head + html
    return html[: match.end()] + head + html[match.end() :]


def list_site_files(site_dir: str) -> list[WebsiteFile]:
    files = []
    for blob in sorted(list_dir_files(site_dir), key=lambda b: b.name):
        path = blob.name.removeprefix(site_dir)
        ext = path.rsplit(".", 1)[-1].lower() if "." in path else ""
        content = None
        if ext in TEXT_FILE_EXTENSIONS and (blob.size or 0) <= MAX_SHOWN_FILE_BYTES:
            content = blob.download_as_text()
        files.append(
            WebsiteFile(
                path=path,
                size_label=filesizeformat(blob.size or 0),
                type_label=ext.upper() or "File",
                content=content,
                download_url=get_signed_url(blob, download_name=path.split("/")[-1]),
            )
        )
    return files


def get_signed_url(
    blob: storage.Blob,
    *,
    download_name: str | None = None,
    content_type: str | None = None,
) -> str:
    kwargs = {}
    if download_name:
        kwargs["response_disposition"] = (
            f"attachment; filename*=UTF-8''{quote(download_name)}"
        )
    if content_type:
        kwargs["response_type"] = content_type
    return blob.generate_signed_url(
        version="v4", expiration=timedelta(minutes=60), **kwargs
    )


def read_site_text(site_dir: str, path: str) -> str:
    blob = _bucket().get_blob(site_dir + path)
    return blob.download_as_text() if blob else ""


def get_site_title(site_dir: str) -> str:
    """The page's <title>, to name a new website after."""
    if not site_dir:
        return ""
    match = re.search(
        r"<title[^>]*>(.*?)</title>",
        read_site_text(site_dir, INDEX_FILE),
        re.IGNORECASE | re.DOTALL,
    )
    return " ".join(html.unescape(match.group(1)).split()) if match else ""


def can_edit_website(run: SavedRun, pr: PublishedRun) -> bool:
    """Whether the run's author edits the shared working copy: editors working in the
    website's own workspace, where its working copy lives and its runs are billed."""
    from app_users.models import AppUser
    from bots.models import WorkflowAccessLevel

    user = AppUser.objects.filter(uid=run.uid).first()
    return bool(
        user
        and run.workspace_id == pr.workspace_id
        and WorkflowAccessLevel.can_user_edit_published_run(
            workspace=pr.workspace, user=user, pr=pr
        )
    )


def sync_work_dir(pr: PublishedRun, source_dir: str) -> None:
    """
    Start the working copy from the run on screen when that run shows a published
    version and the working copy holds nothing unpublished; otherwise keep it as it is.
    """
    work_dir = get_work_dir(pr)
    if source_dir == work_dir or not source_dir:
        return
    if not dir_exists(work_dir):
        copy_dir(source_dir, work_dir)
        return
    if not is_frozen_dir(source_dir):
        return
    published_files = get_dir_fingerprint(get_published_dir(pr))
    work_files = get_dir_fingerprint(work_dir)
    if work_files == published_files and work_files != get_dir_fingerprint(source_dir):
        copy_dir(source_dir, work_dir)


def get_draft_dir(run: SavedRun, source_dir: str) -> str:
    """A website not saved yet keeps one working copy along its chain of runs."""
    draft_prefix = gcs_v2.workspace_files_prefix(run.workspace_id) + f"{SITES_DIR}/new/"
    if source_dir.startswith(draft_prefix):
        return source_dir
    site_dir = draft_prefix + f"{run.run_id}/"
    if source_dir:
        copy_dir(source_dir, site_dir)
    return site_dir


def get_work_dir(pr: PublishedRun) -> str:
    return (
        gcs_v2.workspace_files_prefix(pr.workspace_id)
        + f"{SITES_DIR}/{pr.published_run_id}/work/"
    )


def get_version_dir(pr: PublishedRun, key: str) -> str:
    return f"workspaces/{pr.workspace_id}/{VERSIONS_DIR}/{pr.published_run_id}/{key}/"


def get_published_dir(pr: PublishedRun) -> str:
    return get_site_dir(pr.saved_run, pr) if pr.saved_run else ""


def get_site_dir(run: SavedRun, pr: PublishedRun | None) -> str:
    """
    The run's folder, if it's one the run may use: a website folder in the run's own
    workspace, or a published version of `pr`. Anything else reads as no folder: a run's
    state is its author's to set (through the API, say), and the folder decides which
    files the page shows and copies with Gooey's own access to the bucket.
    """
    site_dir = run.state.get("site_dir") or ""
    if ".." in site_dir.split("/"):
        return ""
    allowed = [
        gcs_v2.workspace_files_prefix(run.workspace_id) + f"{SITES_DIR}/",
        f"workspaces/{run.workspace_id}/{VERSIONS_DIR}/",
    ]
    if pr and pr.published_run_id:
        allowed.append(
            f"workspaces/{pr.workspace_id}/{VERSIONS_DIR}/{pr.published_run_id}/"
        )
    return site_dir if site_dir.startswith(tuple(allowed)) else ""


def is_frozen_dir(site_dir: str) -> bool:
    return f"/{VERSIONS_DIR}/" in site_dir


def get_sandbox_path(site_dir: str, workspace_id: int) -> str | None:
    """`site_dir` as the function sandbox sees it, relative to its working directory, or
    None for a folder outside it (a frozen version, or another workspace's files)."""
    prefix = gcs_v2.workspace_files_prefix(workspace_id)
    if not site_dir.startswith(prefix):
        return None
    return site_dir.removeprefix(prefix)


def dir_exists(directory: str) -> bool:
    # any() stops at the first real file; asking the bucket for only one entry could get
    # a folder placeholder, which list_dir_files skips, and call a full folder empty
    return any(list_dir_files(directory))


def get_dir_fingerprint(directory: str) -> set[tuple[str, str, int]]:
    """
    Each file's name, CRC32C and size. Not MD5: files the function sandbox writes through
    its bucket mount are uploaded in parts, and GCS stores no MD5 for those.
    """
    return {
        (blob.name.removeprefix(directory), blob.crc32c, blob.size)
        for blob in list_dir_files(directory)
    }


def copy_dir(source: str, destination: str) -> None:
    """Replace `destination` with a copy of `source`; both are bucket folders."""
    delete_dir(destination)
    if not source:
        return
    bucket = _bucket()
    try:
        for blob in list_dir_files(source):
            bucket.copy_blob(blob, bucket, destination + blob.name.removeprefix(source))
    except Exception:
        # half a copy would pass for a folder already started, or for unpublished edits
        delete_dir(destination)
        raise


def delete_dir(directory: str) -> None:
    if not directory:
        return
    for blob in _bucket().list_blobs(prefix=directory):
        blob.delete()


def list_dir_files(directory: str) -> typing.Iterator[storage.Blob]:
    # an empty prefix would list the whole bucket: a website not edited yet has no folder
    if not directory:
        return
    # skips the zero-byte "folder/" placeholders the sandbox's bucket mount creates
    for blob in _bucket().list_blobs(prefix=directory):
        if not blob.name.endswith("/"):
            yield blob


def _bucket() -> storage.Bucket:
    from firebase_admin import storage

    return storage.bucket(gcs_v2.GCS_BUCKET_NAME)
