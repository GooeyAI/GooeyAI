"""
One-off, for staging: turn the websites made with the earlier artefacts models (the
`files_artifact` table, which only staging has) into Website published runs.

Each artefact becomes a published website with its live page as version 1 (older versions
aren't carried over), keeping its creator, title and sharing. Publishing copies its live
folder into the version's frozen folder; the original folder stays in the workspace files.
Running it again skips websites already moved.

    ./manage.py runscript migrate_staging_artifacts
"""

from django.db import connection

from app_users.models import AppUser
from bots.models import PublishedRun, SavedRun
from bots.models.workflow import Workflow
from daras_ai_v2 import gcs_v2
from daras_ai_v2.crypto import get_random_doc_id
from recipes.Website import WebsitePage
from workspaces.models import Workspace


def run():
    if "files_artifact" not in connection.introspection.table_names():
        print("No files_artifact table here: nothing to migrate.")
        return
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT workspace_id, folder, created_by_id, workspace_access, public_access "
            "FROM files_artifact WHERE live_version_id IS NOT NULL ORDER BY id"
        )
        rows = cursor.fetchall()
    for workspace_id, folder, created_by_id, workspace_access, public_access in rows:
        migrate_artifact(
            workspace=Workspace.objects.get(id=workspace_id),
            folder=folder,
            creator=AppUser.objects.filter(id=created_by_id).first(),
            workspace_access=workspace_access,
            public_access=public_access,
        )


def migrate_artifact(
    *,
    workspace: Workspace,
    folder: str,
    creator: AppUser | None,
    workspace_access: int,
    public_access: int,
):
    title = folder.replace("-", " ").replace("_", " ").strip().capitalize() or folder
    if PublishedRun.objects.filter(
        workflow=Workflow.WEBSITE, workspace=workspace, title=title
    ).exists():
        print(f"skip {workspace.id}/{folder}: already moved")
        return
    sr = SavedRun.objects.create(
        workflow=Workflow.WEBSITE,
        run_id=get_random_doc_id(),
        uid=creator.uid if creator else "",
        workspace=workspace,
        state=dict(site_dir=gcs_v2.workspace_files_prefix(workspace.id) + f"{folder}/"),
    )
    pr = WebsitePage.create_published_run(
        published_run_id=get_random_doc_id(),
        saved_run=sr,
        user=creator,
        workspace=workspace,
        title=title,
        notes="",
        public_access=public_access,
    )
    pr.versions.update(workspace_access=workspace_access)
    pr.workspace_access = workspace_access
    pr.save(update_fields=["workspace_access"])
    print(f"moved {workspace.id}/{folder} -> {pr.get_app_url()}")
