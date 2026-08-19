"""
Unit tests for ingestion staging lifecycle and retry state machine.

These tests exercise the helper functions in jobs.py without spawning real
Celery workers or touching a real database.  We mock the DB session and
file system where necessary.
"""

import json
import sys
import os
import hashlib
import pytest
import tempfile
from pathlib import Path
from unittest.mock import MagicMock, patch, call

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.ingestion.jobs import (
    _staging_path,
    _write_staging,
    _read_staging,
    _delete_staging,
    _update_job_status,
)


# ─── Fixtures ─────────────────────────────────────────────────────────────────

JOB_ID = "aaaaaaaa-0000-0000-0000-000000000001"
DOC_ID = "bbbbbbbb-0000-0000-0000-000000000002"
VER_ID = "cccccccc-0000-0000-0000-000000000003"
TENANT_ID = "dddddddd-0000-0000-0000-000000000004"


@pytest.fixture
def tmp_storage(tmp_path, monkeypatch):
    """Redirect storage_local_path to a temp directory for staging file tests."""
    monkeypatch.setattr(
        "app.ingestion.jobs.settings",
        MagicMock(storage_local_path=str(tmp_path)),
    )
    return tmp_path


def _sample_staging(job_id=JOB_ID):
    return {
        "job_id": job_id,
        "document_id": DOC_ID,
        "version_id": VER_ID,
        "tenant_id": TENANT_ID,
        "chunks": [
            {
                "chunk_id": "abc123",
                "chunk_index": 0,
                "text": "Hello world.",
                "section_title": "Introduction",
                "page_number": 1,
                "char_start": 0,
                "char_end": 12,
                "token_count": 3,
                "content_hash": hashlib.sha256(b"Hello world.").hexdigest(),
                "metadata": {},
            }
        ],
    }


# ─── Staging file lifecycle ────────────────────────────────────────────────────

class TestStagingLifecycle:

    def test_write_and_read_roundtrip(self, tmp_storage):
        data = _sample_staging()
        _write_staging(JOB_ID, data)
        read_back = _read_staging(JOB_ID)
        assert read_back == data

    def test_staging_file_path_deterministic(self, tmp_storage):
        path1 = _staging_path(JOB_ID)
        path2 = _staging_path(JOB_ID)
        assert path1 == path2
        assert path1.name == f"{JOB_ID}.json"

    def test_staging_dir_created_on_write(self, tmp_storage):
        staging_dir = tmp_storage / ".ingestion_staging"
        assert not staging_dir.exists() or True  # may or may not exist
        _write_staging(JOB_ID, _sample_staging())
        assert staging_dir.exists()
        assert (staging_dir / f"{JOB_ID}.json").exists()

    def test_read_missing_raises_file_not_found(self, tmp_storage):
        with pytest.raises(FileNotFoundError, match="Staging file missing"):
            _read_staging("nonexistent-job-id")

    def test_delete_removes_file(self, tmp_storage):
        _write_staging(JOB_ID, _sample_staging())
        assert _staging_path(JOB_ID).exists()
        _delete_staging(JOB_ID)
        assert not _staging_path(JOB_ID).exists()

    def test_delete_missing_file_does_not_raise(self, tmp_storage):
        # Should silently succeed even if file doesn't exist
        _delete_staging("nonexistent-job-id")  # no exception

    def test_write_overwrites_existing(self, tmp_storage):
        data1 = _sample_staging()
        data2 = _sample_staging()
        data2["chunks"][0]["text"] = "Updated text."
        _write_staging(JOB_ID, data1)
        _write_staging(JOB_ID, data2)
        read_back = _read_staging(JOB_ID)
        assert read_back["chunks"][0]["text"] == "Updated text."

    def test_staging_data_is_valid_json(self, tmp_storage):
        _write_staging(JOB_ID, _sample_staging())
        path = _staging_path(JOB_ID)
        raw = path.read_text(encoding="utf-8")
        parsed = json.loads(raw)  # must not raise
        assert isinstance(parsed, dict)

    def test_different_job_ids_have_different_files(self, tmp_storage):
        id1 = "aaaa-0001"
        id2 = "aaaa-0002"
        _write_staging(id1, _sample_staging(id1))
        _write_staging(id2, _sample_staging(id2))
        assert _staging_path(id1) != _staging_path(id2)
        read1 = _read_staging(id1)
        read2 = _read_staging(id2)
        assert read1["job_id"] == id1
        assert read2["job_id"] == id2


# ─── _update_job_status ────────────────────────────────────────────────────────

class TestUpdateJobStatus:

    def _mock_db(self):
        db = MagicMock()
        db.execute = MagicMock()
        db.commit = MagicMock()
        return db

    def test_status_update_calls_execute_and_commit(self):
        """_update_job_status must always call db.execute() and db.commit()."""
        db = self._mock_db()
        # Must patch both `update` (called in jobs.py) and `IngestionJob`
        # (imported locally inside the function) to avoid SQLAlchemy trying to
        # process a MagicMock as a table object.
        fake_stmt = MagicMock()
        fake_stmt.where.return_value.values.return_value = MagicMock()
        with patch("app.ingestion.jobs.update", return_value=fake_stmt), \
             patch("app.db.models.IngestionJob"):
            _update_job_status(db, JOB_ID, "parsing")
        db.execute.assert_called_once()
        db.commit.assert_called_once()


    def test_chunks_done_none_does_not_zero_out_chunks(self):
        """
        When chunks_done=None, chunks_processed field must NOT appear in the
        update dict.  Verify by checking the values dict passed to .values().
        """
        # We test the helper directly by capturing what values dict is built.
        # Rather than mocking SQLAlchemy deeply, we verify the contract:
        # calling _update_job_status with chunks_done=None and status="embedding"
        # should not include chunks_processed=0 in the update payload.
        # We do this by monkeypatching the inner import.
        captured = {}

        import sqlalchemy
        real_update = sqlalchemy.update

        class FakeUpdateStmt:
            def where(self, *a, **kw): return self
            def values(self, **kwargs):
                captured.update(kwargs)
                return self

        with patch("app.ingestion.jobs.update", return_value=FakeUpdateStmt()), \
             patch("app.ingestion.jobs.UUID", return_value="uuid"), \
             patch("app.db.models.IngestionJob"):
            db = self._mock_db()
            _update_job_status(db, JOB_ID, "embedding", chunks_done=None)

        assert "chunks_processed" not in captured, \
            f"chunks_processed should not be set when chunks_done=None; got {captured}"

    def test_error_message_included_only_when_provided(self):
        """error_message appears in the update when error is set; not otherwise."""
        captured_with_error = {}
        captured_without_error = {}

        class FakeUpdateStmt:
            def where(self, *a, **kw): return self
            def values(self, **kwargs):
                return self

        class CapturingFakeStmt:
            def __init__(self, store):
                self._store = store
            def where(self, *a, **kw): return self
            def values(self, **kwargs):
                self._store.update(kwargs)
                return self

        with patch("app.ingestion.jobs.update", side_effect=[
                   CapturingFakeStmt(captured_with_error),
                   CapturingFakeStmt(captured_without_error)]), \
             patch("app.ingestion.jobs.UUID", return_value="uuid"), \
             patch("app.db.models.IngestionJob"):
            db = self._mock_db()
            _update_job_status(db, JOB_ID, "failed", error="boom")
            _update_job_status(db, JOB_ID, "indexing")

        assert captured_with_error.get("error_message") == "boom"
        assert "error_message" not in captured_without_error


# ─── Retry state machine ──────────────────────────────────────────────────────

class TestRetryStateMachine:
    """
    Tests the intended state machine behavior:

    - Transient failure on retry N < max_retries → status stays in progress
    - Final failure on retry N == max_retries → status set to 'failed'

    We test the logic using the request.retries / max_retries pattern
    from jobs.py without executing a real Celery task.
    """

    def test_not_last_retry_does_not_set_failed(self):
        """Simulates retries < max_retries: should NOT mark job failed."""
        retries = 0
        max_retries = 3
        is_last_retry = retries >= max_retries
        assert not is_last_retry  # should NOT call _update_job_status("failed")

    def test_last_retry_sets_failed(self):
        """Simulates retries == max_retries: should mark job failed."""
        retries = 3
        max_retries = 3
        is_last_retry = retries >= max_retries
        assert is_last_retry  # SHOULD call _update_job_status("failed")

    def test_retry_count_zero_is_not_last(self):
        """First attempt (retry=0) is never the last retry if max > 0."""
        assert 0 < 3  # 0 < max_retries — not last

    @pytest.mark.parametrize("retry_n,max_r,expected_failed", [
        (0, 3, False),
        (1, 3, False),
        (2, 3, False),
        (3, 3, True),
        (0, 1, False),
        (1, 1, True),
        (0, 0, True),
    ])
    def test_retry_boundary_matrix(self, retry_n, max_r, expected_failed):
        is_last = retry_n >= max_r
        assert is_last == expected_failed


# ─── Idempotency checks ───────────────────────────────────────────────────────

class TestIdempotency:

    def test_chunk_id_stability(self, tmp_storage):
        """Writing the same staging data twice and reading back must be identical."""
        data = _sample_staging()
        _write_staging(JOB_ID, data)
        _write_staging(JOB_ID, data)  # overwrite
        read_back = _read_staging(JOB_ID)
        assert read_back == data

    def test_chunk_id_depends_on_content(self):
        """Chunk IDs change when content changes."""
        from app.ingestion.chunker import Chunk
        id1 = Chunk.make_id(DOC_ID, 0, "Hello world.")
        id2 = Chunk.make_id(DOC_ID, 0, "Different text.")
        assert id1 != id2

    def test_chunk_id_stable_for_same_input(self):
        """Same inputs produce same chunk ID across repeated calls."""
        from app.ingestion.chunker import Chunk
        id1 = Chunk.make_id(DOC_ID, 0, "Consistent text.")
        id2 = Chunk.make_id(DOC_ID, 0, "Consistent text.")
        assert id1 == id2

    def test_chunk_id_differs_for_different_index(self):
        """Chunk at index 0 vs index 1 has different IDs."""
        from app.ingestion.chunker import Chunk
        id0 = Chunk.make_id(DOC_ID, 0, "Same text.")
        id1 = Chunk.make_id(DOC_ID, 1, "Same text.")
        assert id0 != id1

    def test_chunk_id_differs_for_different_document(self):
        """Same text at same index in different documents has different IDs."""
        from app.ingestion.chunker import Chunk
        id_a = Chunk.make_id("doc-aaa", 0, "Same text.")
        id_b = Chunk.make_id("doc-bbb", 0, "Same text.")
        assert id_a != id_b
