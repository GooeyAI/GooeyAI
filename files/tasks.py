import gooey_gui as gui
from celery import shared_task

from bots.models import SavedRun, Workflow


@shared_task(autoretry_for=(Exception,), retry_backoff=60, max_retries=5)
def purge_deleted_runs(run_ids: list[int]):
    """Remove what deleted runs left outside their rows. Safe to run again at any time."""
    for sr in SavedRun.objects.filter(id__in=run_ids, is_deleted=True):
        # the last output stays in redis for good, so overwrite it and let it expire
        channel = Workflow(sr.workflow).page_cls.realtime_channel_name(
            sr.run_id, sr.uid
        )
        gui.realtime_push(channel, {}, ex=60)
