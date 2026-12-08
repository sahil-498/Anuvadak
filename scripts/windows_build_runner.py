"""Poll a configured Anuvadak host for trusted Windows packaging jobs."""
import argparse
from http.client import HTTPException
import json
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path, PurePosixPath
import re
import shutil
import sys
import tempfile
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from generator.offline_package import build, _platform_check, _versions


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def unpack(source, app, target):
    with zipfile.ZipFile(source) as archive:
        seen = set()
        if sum(member.file_size for member in archive.infolist()) > 64 * 1024 * 1024:
            raise ValueError('Source exceeds the unpacked size limit')
        for member in archive.infolist():
            parts = PurePosixPath(member.filename).parts
            key = member.filename.casefold()
            if (len(parts) < 2 or parts[0] != app or '..' in parts or '\\' in member.filename
                    or ':' in member.filename or key in seen or member.is_dir()):
                raise ValueError('Invalid source archive entry')
            seen.add(key)
            destination = target.joinpath(*parts)
            destination.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(member) as entry, destination.open('xb') as output:
                shutil.copyfileobj(entry, output)


def run_job(call, job):
    app = job['app']
    if not re.fullmatch(r'[A-Z][A-Za-z0-9]{0,40}', app):
        raise ValueError('Invalid application identifier')
    route = f"{int(job['id'])}"
    headers = {'X-Build-Claim': job['claim']}
    with tempfile.TemporaryDirectory(prefix='anuvadak-build-') as folder:
        root = Path(folder)
        source = root / 'source.zip'
        with call(f'{route}/source/', headers=headers) as response, source.open('xb') as output:
            data = response.read(32 * 1024 * 1024 + 1)
            if len(data) > 32 * 1024 * 1024:
                raise ValueError('Source exceeds the download limit')
            output.write(data)
        try:
            unpack(source, app, root)
            output_dir = root / 'output'
            output_dir.mkdir()
            result = build(root / app, output_dir)
        except (OSError, RuntimeError, ValueError, zipfile.BadZipFile) as exc:
            logging.error('Packaging failed: %s', exc)
            with call(f'{route}/finish/', b'', {**headers, 'X-Build-Failed': '1'}):
                return
        with result.open('rb') as stream:
            with call(f'{route}/finish/', stream, {**headers, 'Content-Length': str(result.stat().st_size),
                        'Content-Type': 'application/zip'}):
                logging.info("Published Windows package for job %s.", route)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--host', required=True)
    parser.add_argument('--token-file', required=True, type=Path)
    parser.add_argument('--log', type=Path)
    parser.add_argument('--once', action='store_true')
    args = parser.parse_args()
    log_options = {'handlers': [RotatingFileHandler(args.log, maxBytes=1024 * 1024, backupCount=1)]} if args.log else {}
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(message)s', **log_options)
    url = urlsplit(args.host)
    if url.scheme != 'https' or not url.hostname or url.username or url.password or url.path not in ('', '/') or url.query or url.fragment:
        parser.error('Use the HTTPS origin of the Anuvadak portal')
    _platform_check()
    _versions()
    credential = args.token_file.read_text(encoding='ascii').strip()
    opener = build_opener(NoRedirect())

    def call(path, data=None, headers=None):
        request = Request(args.host.rstrip('/') + '/internal/windows/' + path,
                          data=data, headers={'Authorization': f'Bearer {credential}', **(headers or {})})
        return opener.open(request, timeout=120)

    while True:
        try:
            with call('claim/', b'') as response:
                job = json.load(response) if response.status == 200 else None
            if job:
                run_job(call, job)
            if args.once:
                return
        except (HTTPError, URLError, HTTPException, OSError, ValueError) as exc:
            logging.warning("Azure request failed (%s).", getattr(exc, "code", type(exc).__name__))
            if args.once:
                raise SystemExit(1) from None
        time.sleep(30)


if __name__ == '__main__':
    main()
