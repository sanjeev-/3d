import pytest


class RealModalSpawn(BaseException):
    """BaseException so start_job's 'mark the job failed' handler can't swallow it."""


@pytest.fixture(autouse=True)
def no_real_modal(monkeypatch):
    """Tests must never start real Modal jobs."""
    def refuse(*a, **k):
        raise RealModalSpawn("a test tried to spawn a real Modal job")
    monkeypatch.setattr("jobs.services.modal_spawn", refuse)
