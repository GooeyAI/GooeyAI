"""
An artifact's files.

Each artifact has a Modal Volume of its own. A Bash or Python run mounts only the ones it
asks for, each at its `Artifact.sandbox_path`, and only if they're in
the run's workspace and the person running it may view them. Not one volume with a folder
per artifact: Modal doesn't mount a volume twice in a sandbox, even different `sub_path`s of
it, so a run couldn't have two of them without having them all.

Links to download them come from Modal's API, without a sandbox. files/artifact_links.py is
how browsers load them.
"""

from __future__ import annotations

import typing
from functools import lru_cache

from daras_ai_v2 import settings
from daras_ai_v2.exceptions import UserError

if typing.TYPE_CHECKING:
    import modal

    from app_users.models import AppUser
    from files.models import Artifact
    from workspaces.models import Workspace


def get_sandbox_volumes(
    artifact_ids: list[str], user: AppUser | None, workspace: Workspace
) -> dict[str, modal.Volume]:
    """
    What a sandbox run by `user` in `workspace` mounts for these artifacts: read-only for
    the ones they may only view. Fails if there's any they may not, or from elsewhere: the
    run, with what it prints, is the workspace's to see.
    """
    from files.artifact_links import can_open

    volumes = {}
    for artifact_id in artifact_ids:
        artifact = workspace.artifacts.filter(artifact_id=artifact_id).first()
        if not (artifact and can_open(artifact, user)):
            # the same error either way, so as not to tell which ids exist
            raise UserError(
                f"Artifact `{artifact_id}` not found in this workspace, "
                "or you don't have access to it."
            )
        volume = get_volume(artifact_id)
        if not artifact.can_edit(user):
            volume = volume.with_mount_options(read_only=True)
        volumes[artifact.sandbox_path] = volume
    return volumes


def get_download_urls(artifact: Artifact, path: str) -> list[str] | None:
    """
    Short-lived links to download the file straight from Modal's storage, one per 8 MiB of
    it, in order; none for an empty file. None when there's no such file.
    """
    from modal.exception import InvalidError, NotFoundError

    # `..` can't climb out: the volume only has this artifact's files
    if ".git" in path.split("/"):
        return None
    try:
        return get_volume_file_urls()(get_volume_id(artifact.artifact_id), path)
    except (NotFoundError, InvalidError):
        # InvalidError: it's a folder
        return None


@lru_cache(maxsize=1)
def get_volume_file_urls() -> typing.Callable[[str, str], list[str]]:
    """Modal's SDK only gives a file's contents, not the links it downloads them from, so
    this makes the same request it does. It isn't a documented API: check it still works
    when upgrading modal."""
    from modal._utils.async_utils import synchronizer
    from modal.client import _Client
    from modal_proto import api_pb2

    async def volume_file_urls(volume_id: str, path: str) -> list[str]:
        client = await _Client.from_env()
        response = await client.stub.VolumeGetFile2(
            api_pb2.VolumeGetFile2Request(volume_id=volume_id, path=path)
        )
        return list(response.get_urls)

    return synchronizer.create_blocking(volume_file_urls)


@lru_cache(maxsize=1024)
def get_volume_id(artifact_id: str) -> str:
    """Modal's own id for the volume, which its API takes. It never changes."""
    volume = get_volume(artifact_id)
    volume.hydrate()
    return volume.object_id


def get_volume(artifact_id: str) -> modal.Volume:
    import modal

    return modal.Volume.from_name(
        f"{settings.MODAL_ARTIFACTS_VOLUME_PREFIX}-{artifact_id}",
        create_if_missing=True,
        version=2,
    )
