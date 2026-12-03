"""Offline/local SQLite online-backup API plus private-artifact snapshot/restore.

Callers must quiesce workers when a consistent DB/artifact pair is required.
Destinations must not exist. This script never removes an existing destination.
"""
import argparse
from contextlib import closing
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
import sqlite3


BACKUP_MANIFEST = 'appforge-backup.json'


def _check_tree(path):
    if path.is_symlink() or (hasattr(path, 'is_junction') and path.is_junction()) or not path.is_dir():
        raise ValueError('Artifact source must be a real directory')
    for item in path.rglob('*'):
        if item.is_symlink() or (hasattr(item, 'is_junction') and item.is_junction()):
            raise ValueError('Artifact trees containing links are not supported')


def _backup_database(source, destination):
    source = Path(source)
    if source.is_symlink() or not source.is_file():
        raise ValueError('Database source must be a real file')
    # Reserve a new destination before opening SQLite; never overwrite a DB.
    fd = os.open(destination, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    os.close(fd)
    with closing(sqlite3.connect(source.resolve().as_uri() + '?mode=ro', uri=True)) as src:
        with closing(sqlite3.connect(destination)) as dst:
            src.backup(dst)
            if dst.execute('PRAGMA quick_check').fetchone()[0] != 'ok':
                raise ValueError('SQLite backup integrity check failed')


def snapshot(database, artifacts, destination):
    artifacts, destination = Path(artifacts), Path(destination)
    _check_tree(artifacts)
    if destination.resolve().is_relative_to(artifacts.resolve()):
        raise ValueError('Backup destination must be outside artifact source')
    destination.mkdir(exist_ok=False)
    _backup_database(database, destination / 'portal.sqlite3')
    shutil.copytree(artifacts, destination / 'artifacts', symlinks=False)
    (destination / BACKUP_MANIFEST).write_text(json.dumps({
        'format': 1,
        'artifact_root': str(artifacts.resolve()),
        'created_at': datetime.now(timezone.utc).isoformat(),
    }), encoding='utf-8')


def _rebase_build_paths(database, old_root, new_root):
    with closing(sqlite3.connect(database)) as connection, connection:
        if not connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'web_generationrequest'"
        ).fetchone():
            return
        rows = connection.execute("SELECT id, zip_path, pdf_path FROM web_generationrequest")
        for pk, zip_path, pdf_path in rows:
            rebased = []
            for value in (zip_path, pdf_path):
                if not value:
                    rebased.append("")
                    continue
                path = Path(value)
                if not path.is_absolute() or ".." in path.parts or not path.is_relative_to(old_root):
                    rebased.append("")
                    continue
                target = new_root / path.relative_to(old_root)
                rebased.append(str(target) if target.is_file() else "")
            connection.execute("UPDATE web_generationrequest SET zip_path = ?, pdf_path = ? WHERE id = ?", (*rebased, pk))


def restore(snapshot_dir, database, artifacts):
    snapshot_dir, database, artifacts = Path(snapshot_dir), Path(database), Path(artifacts)
    source_artifacts = snapshot_dir / 'artifacts'
    _check_tree(source_artifacts)
    if database.exists() or artifacts.exists():
        raise FileExistsError('Restore destinations must not exist')
    if artifacts.resolve().is_relative_to(source_artifacts.resolve()):
        raise ValueError('Restore destination must be outside artifact source')
    marker = snapshot_dir / BACKUP_MANIFEST
    old_root = None
    if marker.is_symlink():
        raise ValueError('Backup manifest must be a real file')
    if marker.is_file():
        manifest = json.loads(marker.read_text(encoding='utf-8'))
        old_root = Path(manifest['artifact_root'])
        if manifest.get('format') != 1 or not old_root.is_absolute() or '..' in old_root.parts:
            raise ValueError('Invalid backup manifest')
    _backup_database(snapshot_dir / 'portal.sqlite3', database)
    shutil.copytree(source_artifacts, artifacts, symlinks=False)
    if old_root is not None:
        _rebase_build_paths(database, old_root, artifacts.resolve())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('operation', choices=['snapshot', 'restore'])
    parser.add_argument('--database', required=True)
    parser.add_argument('--artifacts', required=True)
    parser.add_argument('--snapshot', required=True)
    args = parser.parse_args()
    if args.operation == 'snapshot':
        snapshot(args.database, args.artifacts, args.snapshot)
    else:
        restore(args.snapshot, args.database, args.artifacts)


if __name__ == '__main__':
    main()
