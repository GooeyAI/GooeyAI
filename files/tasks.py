import datetime

import gooey_gui as gui
from celery import shared_task
from django.utils import timezone
from firebase_admin import storage
from google.api_core import exceptions as gcs_exceptions
from loguru import logger

from bots.models import SavedRun, Workflow
from daras_ai_v2 import settings
from daras_ai_v2.preview_img import list_preview_object_names
from files.models import UploadedFile


@shared_task(
    autoretry_for=(Exception,),
    # about 3 hours in all. Jitter could use up the retries before an upload is given up on
    retry_backoff=60,
    retry_backoff_max=3600,
    retry_jitter=False,
    max_retries=8,
)
def purge_deleted_runs(run_ids: list[int]):
    """Remove what deleted runs left outside their rows. Safe to run again at any time."""
    runs = SavedRun.objects.filter(id__in=run_ids, is_deleted=True)
    error = None
    # Only what the runs made. Uploads can be in use elsewhere, e.g. each chat with a bot
    # links to the documents of the bot
    for uploaded_file in UploadedFile.objects.filter(
        saved_run__in=runs, is_user_uploaded=False
    ):
        try:
            delete_file(uploaded_file)
        except Exception as e:
            # still try the other files, then retry this one
            logger.warning(f"failed to delete file {uploaded_file.id}: {e!r}")
            error = e

    for sr in runs:
        # the last output stays in redis for good, so overwrite it and let it expire
        channel = Workflow(sr.workflow).page_cls.realtime_channel_name(
            sr.run_id, sr.uid
        )
        gui.realtime_push(channel, {}, ex=60)

    if error:
        raise error


def delete_file(uploaded_file: UploadedFile):
    if uploaded_file.bucket_name != settings.GCS_PUBLIC_BUCKET_NAME:
        logger.warning(f"skipping file {uploaded_file.id}: not in our bucket")
        return
    if (
        uploaded_file.is_uploading
        # the worker may have died halfway
        and uploaded_file.created_at > timezone.now() - datetime.timedelta(hours=1)
    ):
        # without the record, nobody would find the object once it arrives
        raise RuntimeError("still uploading")
    # object first: once the record is gone, nobody knows the address to retry.
    # files/signals.py then deletes it again, finds nothing, and moves on
    bucket = storage.bucket(uploaded_file.bucket_name)
    object_name = uploaded_file.object_name
    for name in [object_name, *sorted(list_preview_object_names(object_name))]:
        try:
            bucket.blob(name).delete()
        except gcs_exceptions.NotFound:
            pass
    uploaded_file.delete()
