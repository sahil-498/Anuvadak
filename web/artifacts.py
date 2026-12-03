"""Private artifact path checks shared by delivery and maintenance."""
import os
from pathlib import Path
import re

from django.conf import settings


ATTEMPT_DIR = re.compile(r"job-(\d+)-([a-f0-9]{32})\Z")


def is_link(path):
    return path.is_symlink() or path.is_junction()


def contained_path(root, value):
    """Allow only absolute, link-free paths beneath the designated root."""
    root = Path(root).absolute()
    if not value:
        return None
    path = Path(value)
    try:
        if not path.is_absolute() or ".." in path.parts or path == root or not path.is_relative_to(root):
            return None
        if any(is_link(item) for item in (path, *path.parents)):
            return None
        if not path.resolve().is_relative_to(root.resolve()):
            return None
    except (OSError, RuntimeError, ValueError):
        return None
    return path


def artifact_path(record, file_type):
    root = Path(settings.MEDIA_ROOT).absolute()
    value = record.pdf_path if file_type == "pdf" else record.zip_path
    path = contained_path(root, value)
    expected_suffix = ".pdf" if file_type == "pdf" else ".zip"
    if path is None or path.suffix.lower() != expected_suffix:
        return None

    parts = path.relative_to(root).parts
    attempt = ATTEMPT_DIR.fullmatch(parts[0])
    jobs = record.background_jobs.all()
    if attempt or jobs.exists():
        if not (attempt and len(parts) == 3 and parts[1] == "package"
                and jobs.filter(pk=int(attempt[1]), owner_id=record.owner_id, draft_id=record.draft_id,
                                operation="build", status="succeeded", published_attempt__in=("", attempt[2])).exists()):
            return None

    other_value = record.zip_path if file_type == "pdf" else record.pdf_path
    if other_value and Path(other_value).parent != path.parent:
        return None
    return path


def still_same_file(path, stream):
    """After opening, verify the handle still identifies the checked file."""
    checked = contained_path(settings.MEDIA_ROOT, path)
    if checked is None:
        return False
    opened = os.fstat(stream.fileno())
    return opened.st_nlink == 1 and os.path.samestat(checked.stat(follow_symlinks=False), opened)
