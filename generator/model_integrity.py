"""Verify trusted model bytes before executable deserialization."""
import hashlib
from io import BytesIO
from pathlib import Path


SHIPPED_CLASSIFIER_SHA256 = "24812a69aef88789fed806e6875da14dd060bf3f234d1ed15483f08109e6ef61"
SHIPPED_NER_SHA256 = "6e7bc759c10669c29d05e47694c831e19c27a44aa7cdac6099c0f3b6395b6460"


def reject_links(path):
    path = Path(path).absolute()
    if any(item.is_symlink() or item.is_junction() for item in (path, *path.parents)):
        raise ValueError("Model artifact links are not supported")


def verified_bytes(path, expected_digest):
    if not expected_digest:
        raise ValueError("No approved model digest")
    reject_links(path)
    data = Path(path).read_bytes()
    if hashlib.sha256(data).hexdigest() != expected_digest:
        raise ValueError("Classifier artifact hash mismatch")
    # Deserialize the verified bytes rather than opening the pathname twice.
    return BytesIO(data)
