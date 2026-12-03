import sqlite3

import pytest

from scripts.sqlite_artifact_backup import snapshot, restore


def test_sqlite_backup_and_non_overwriting_restore(tmp_path):
    database = tmp_path / 'live.sqlite3'
    artifacts = tmp_path / 'private'
    artifacts.mkdir()
    (artifacts / 'test.zip').write_bytes(b'private')
    with sqlite3.connect(database) as db:
        db.execute('PRAGMA journal_mode=WAL')
        db.execute('CREATE TABLE example (value TEXT)')
        db.execute('INSERT INTO example VALUES (?)', ['preserved'])
        db.commit()
        snapshot(database, artifacts, tmp_path / 'snapshot')
    restored = tmp_path / 'restored.sqlite3'
    restore(tmp_path / 'snapshot', restored, tmp_path / 'restored-artifacts')
    with sqlite3.connect(restored) as db:
        assert db.execute('SELECT value FROM example').fetchone() == ('preserved',)
    assert (tmp_path / 'restored-artifacts/test.zip').read_bytes() == b'private'
    before = restored.read_bytes()
    with pytest.raises(FileExistsError):
        restore(tmp_path / 'snapshot', restored, tmp_path / 'other-artifacts')
    assert restored.read_bytes() == before


def test_restore_rebases_private_artifact_paths(tmp_path):
    database = tmp_path / 'live.sqlite3'
    artifacts = tmp_path / 'private'
    artifacts.mkdir()
    archive = artifacts / 'app.zip'
    archive.write_bytes(b'private')
    with sqlite3.connect(database) as db:
        db.execute('CREATE TABLE web_generationrequest (id INTEGER PRIMARY KEY, zip_path TEXT, pdf_path TEXT)')
        db.execute('INSERT INTO web_generationrequest VALUES (?, ?, ?)', (1, str(archive), str(tmp_path / 'outside.pdf')))
    snapshot(database, artifacts, tmp_path / 'snapshot')
    restored = tmp_path / 'restored.sqlite3'
    new_root = tmp_path / 'restored-artifacts'
    restore(tmp_path / 'snapshot', restored, new_root)
    with sqlite3.connect(restored) as db:
        assert db.execute('SELECT zip_path, pdf_path FROM web_generationrequest').fetchone() == (str(new_root / 'app.zip'), '')
    assert (new_root / 'app.zip').read_bytes() == b'private'
