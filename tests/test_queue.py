import json

import pytest

from modules import common, queue as queue_module


@pytest.fixture
def project(tmp_path, monkeypatch):
    slug = "test-project"

    monkeypatch.setattr(common, "PROJECTS_DIR", tmp_path / "projects")
    monkeypatch.setattr(queue_module, "QUEUE_DIR", tmp_path / "queue")
    monkeypatch.setattr(queue_module, "READY_FOR_TIKTOK_DIR", tmp_path / "ready_for_tiktok")

    pdir = common.project_dir(slug)
    pdir.mkdir(parents=True)
    (pdir / "meta.json").write_text(
        json.dumps(
            {
                "title": "Test Title",
                "description": "Test description",
                "hashtags": {"youtube": ["#shorts"], "tiktok": ["#fyp"]},
                "tags": ["test"],
            }
        ),
        encoding="utf-8",
    )
    return slug


def test_enqueue_starts_pending(project):
    queue_module.enqueue(project)

    pending = queue_module.list_queue(status_filter="pending")
    assert [e["slug"] for e in pending] == [project]


def test_approve_moves_to_approved(project):
    queue_module.enqueue(project)
    queue_module.approve(project)

    assert queue_module.list_queue(status_filter="pending") == []
    approved = queue_module.list_queue(status_filter="approved")
    assert [e["slug"] for e in approved] == [project]


def test_reject_moves_to_rejected(project):
    queue_module.enqueue(project)
    queue_module.reject(project)

    rejected = queue_module.list_queue(status_filter="rejected")
    assert [e["slug"] for e in rejected] == [project]


def test_set_status_rejects_invalid_status(project):
    queue_module.enqueue(project)
    with pytest.raises(ValueError):
        queue_module.set_status(project, "not-a-status")


def test_prep_for_tiktok_copies_video_and_caption(project):
    pdir = common.project_dir(project)
    (pdir / "final.mp4").write_bytes(b"fake video bytes")

    dest = queue_module.prep_for_tiktok(project)

    assert (dest / "final.mp4").read_bytes() == b"fake video bytes"
    caption = (dest / "caption.txt").read_text(encoding="utf-8")
    assert "Test Title" in caption
    assert "#fyp" in caption


def test_prep_for_tiktok_requires_final_video(project):
    with pytest.raises(queue_module.QueueError):
        queue_module.prep_for_tiktok(project)
