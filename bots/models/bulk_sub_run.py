from django.db import models


class BulkSubRun(models.Model):
    """
    Links a bulk run to each run it started. Saved before the sub run is queued, so a
    bulk run whose worker was replaced can pick up where it left off.
    """

    bulk_run = models.ForeignKey(
        "bots.SavedRun",
        on_delete=models.CASCADE,
        related_name="bulk_sub_runs",
    )
    sub_run = models.ForeignKey(
        "bots.SavedRun",
        on_delete=models.CASCADE,
        related_name="used_by_bulk_runs",
        help_text="A resumed bulk run links to the successful sub runs of the previous one, so a sub run can have many parents.",
    )
    position = models.PositiveIntegerField(
        help_text="Order of the sub run in the bulk run. Evaluations come after all the workflow runs.",
    )

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = [
            # stops two copies of the same celery task from starting a sub run twice
            ["bulk_run", "position"],
        ]

    def __str__(self):
        return f"{self.bulk_run} -> {self.sub_run} ({self.position})"
