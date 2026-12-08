import uuid
from types import SimpleNamespace

import pytest

from bots.models import PublishedRun, SavedRun, Workflow
from daras_ai_v2 import website_files
from recipes.Website import get_unique_website_title


def test_a_website_without_a_folder_lists_no_files(monkeypatch):
    def fail():
        raise AssertionError("an empty folder must not list the bucket")

    monkeypatch.setattr(website_files, "_bucket", fail)

    assert list(website_files.list_dir_files("")) == []
    assert website_files.list_site_files("") == []
    assert website_files.get_dir_fingerprint("") == set()


def test_a_run_only_uses_its_own_folders_or_its_websites_versions():
    pr = SimpleNamespace(workspace_id=1, published_run_id="site1")

    def site_dir(path, workspace_id=2):
        run = SimpleNamespace(state=dict(site_dir=path), workspace_id=workspace_id)
        return website_files.get_site_dir(run, pr)

    own = "workspaces/2/functions/.sites/new/run1/"
    assert site_dir(own) == own
    assert site_dir("workspaces/2/site-versions/site9/v1/") != ""
    assert site_dir("workspaces/1/site-versions/site1/v1/") != ""
    # another workspace's files, another website's versions, or a way out of the folder
    assert site_dir("workspaces/3/functions/.sites/new/run1/") == ""
    assert site_dir("workspaces/1/site-versions/site9/v1/") == ""
    assert site_dir("workspaces/1/functions/.sites/site1/work/") == ""
    assert site_dir("workspaces/2/functions/") == ""
    assert site_dir("workspaces/2/functions/.sites/../../3/functions/") == ""


def test_a_folder_whose_first_entry_is_a_placeholder_still_has_files(monkeypatch):
    blobs = [SimpleNamespace(name="site/"), SimpleNamespace(name="site/index.html")]
    bucket = SimpleNamespace(list_blobs=lambda prefix: iter(blobs))
    monkeypatch.setattr(website_files, "_bucket", lambda: bucket)

    assert website_files.dir_exists("site/")


def test_a_failed_copy_leaves_no_half_folder(monkeypatch):
    blobs = {"src/index.html", "src/style.css"}
    copied = set()

    def copy_blob(blob, bucket, name):
        if name.endswith("style.css"):
            raise OSError("copy failed")
        copied.add(name)

    def list_blobs(prefix):
        names = (
            blobs if prefix == "src/" else {n for n in copied if n.startswith(prefix)}
        )
        return [
            SimpleNamespace(name=n, delete=lambda n=n: copied.discard(n))
            for n in sorted(names)
        ]

    bucket = SimpleNamespace(list_blobs=list_blobs, copy_blob=copy_blob)
    monkeypatch.setattr(website_files, "_bucket", lambda: bucket)

    with pytest.raises(OSError):
        website_files.copy_dir("src/", "dst/")
    assert not website_files.dir_exists("dst/")


def test_a_new_website_is_named_after_its_page_title(monkeypatch):
    pages = {
        "site/": "<html><head><TITLE>\n  New Year &amp; Countdown\n</TITLE></head></html>",
        "untitled/": "<html><body>hi</body></html>",
    }
    monkeypatch.setattr(
        website_files, "read_site_text", lambda site_dir, path: pages[site_dir]
    )

    assert website_files.get_site_title("site/") == "New Year & Countdown"
    assert website_files.get_site_title("untitled/") == ""
    assert website_files.get_site_title("") == ""


def test_the_framed_page_passes_esc_up_and_keeps_its_own_base():
    page = "<!doctype html><html><head><title>Hi</title></head></html>"
    framed = website_files.get_embeddable_html(page)
    assert framed.startswith(
        '<!doctype html><html><head><base href="about:srcdoc">'
        + website_files.ESCAPE_RELAY_SCRIPT
        + "<title>"
    )

    own_base = '<html><head><base href="https://example.com/"></head></html>'
    framed = website_files.get_embeddable_html(own_base)
    assert "about:srcdoc" not in framed
    assert website_files.ESCAPE_RELAY_SCRIPT in framed


def test_a_website_name_already_taken_gets_a_number(
    transactional_db, force_authentication
):
    workspace = force_authentication.get_or_create_personal_workspace()[0]
    for title in ["Clock", "Clock 2", "Clock tower"]:
        _make_website(force_authentication, workspace, title=title)

    assert get_unique_website_title("Clock", workspace) == "Clock 3"
    assert get_unique_website_title("Clock tower", workspace) == "Clock tower 2"
    assert get_unique_website_title("Countdown", workspace) == "Countdown"


def _make_website(user, workspace, *, title: str) -> PublishedRun:
    return PublishedRun.objects.create_with_version(
        workflow=Workflow.WEBSITE,
        published_run_id=uuid.uuid4().hex[:12],
        saved_run=SavedRun.objects.create(
            workflow=Workflow.WEBSITE,
            run_id=uuid.uuid4().hex,
            uid=user.uid,
            workspace=workspace,
        ),
        user=user,
        workspace=workspace,
        title=title,
    )
