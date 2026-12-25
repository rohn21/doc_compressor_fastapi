"""Unit tests for Celery application configuration and routing."""

from app.workers.celery_app import celery_app, create_celery_app


def test_celery_app_configuration() -> None:
    app = create_celery_app()

    assert app.main == "document_compressor"
    assert app.conf.task_serializer == "json"
    assert app.conf.result_serializer == "json"
    assert "json" in app.conf.accept_content
    assert app.conf.timezone == "UTC"
    assert app.conf.enable_utc is True
    assert app.conf.task_acks_late is True
    assert app.conf.task_reject_on_worker_lost is True
    assert app.conf.worker_prefetch_multiplier == 1
    assert app.conf.task_default_queue == "compression"


def test_celery_task_routes_and_registration() -> None:
    routes = celery_app.conf.task_routes
    assert routes["app.workers.tasks.compress_file_task"] == {"queue": "compression"}
    assert routes["app.workers.tasks.finalize_batch_task"] == {"queue": "batch"}
    assert routes["app.workers.tasks.cleanup_expired_storage_task"] == {"queue": "maintenance"}

    # Ensure tasks are registered on the Celery app
    assert "app.workers.tasks.compress_file_task" in celery_app.tasks
    assert "app.workers.tasks.finalize_batch_task" in celery_app.tasks
    assert "app.workers.tasks.cleanup_expired_storage_task" in celery_app.tasks

    # Ensure periodic cleanup beat schedule is configured
    assert "cleanup-expired-storage" in celery_app.conf.beat_schedule
    entry = celery_app.conf.beat_schedule["cleanup-expired-storage"]
    assert entry["task"] == "app.workers.tasks.cleanup_expired_storage_task"
