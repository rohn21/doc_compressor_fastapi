"""Celery application configuration for background compression workers."""

from celery import Celery

from app.core.config import get_settings


def create_celery_app() -> Celery:
    """Create and configure the Celery application instance."""
    settings = get_settings()

    broker_url = (
        "memory://"
        if settings.CELERY_TASK_ALWAYS_EAGER and not settings.CELERY_BROKER_URL
        else settings.celery_broker_uri
    )
    result_backend = (
        "cache+memory://"
        if settings.CELERY_TASK_ALWAYS_EAGER and not settings.CELERY_RESULT_BACKEND
        else settings.celery_result_backend_uri
    )

    app = Celery(
        "document_compressor",
        broker=broker_url,
        backend=result_backend,
        include=["app.workers.tasks"],
    )

    app.conf.update(
        task_serializer="json",
        result_serializer="json",
        accept_content=["json"],
        timezone="UTC",
        enable_utc=True,
        task_track_started=True,
        task_acks_late=True,
        task_reject_on_worker_lost=True,
        worker_prefetch_multiplier=1,
        task_time_limit=settings.CELERY_TASK_TIME_LIMIT,
        task_soft_time_limit=settings.CELERY_TASK_SOFT_TIME_LIMIT,
        task_always_eager=settings.CELERY_TASK_ALWAYS_EAGER,
        task_eager_propagates=False,
        task_default_queue="compression",
        task_routes={
            "app.workers.tasks.compress_file_task": {"queue": "compression"},
            "app.workers.tasks.finalize_batch_task": {"queue": "batch"},
            "app.workers.tasks.cleanup_expired_storage_task": {"queue": "maintenance"},
            "app.workers.tasks.reap_stale_jobs_task": {"queue": "maintenance"},
        },
        beat_schedule={
            "cleanup-expired-storage": {
                "task": "app.workers.tasks.cleanup_expired_storage_task",
                "schedule": max(60, settings.STORAGE_CLEANUP_INTERVAL_MINUTES * 60),
            },
            "reap-stale-jobs": {
                "task": "app.workers.tasks.reap_stale_jobs_task",
                "schedule": 300,
            },
        },
        result_expires=3600,
    )

    return app


celery_app = create_celery_app()
