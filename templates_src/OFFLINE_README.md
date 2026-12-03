# Source-mode offline launcher

This checkpoint requires Python on the developer's Windows machine; it does
not produce an executable or installer. Install the local runtime dependencies
in a virtual environment, then run `python offline_launcher.py` from this
project. `requirements-offline.txt` pins the additional Waitress dependency;
the project's ordinary `requirements.txt` is unchanged. For this checkpoint
Python 3.12.9, Django 6.1.2, WhiteNoise 6.7.0, and Waitress 3.0.2 were used.

On first start, create an administrator at the console using a password that
passes Django's validators. No administrator password is supplied by default.
The launcher is designed to open a browser after the local server is ready. Keep the console
window open and press Enter or Ctrl+C there to stop the server. Closing the
browser does not stop it. A second launcher for the same application opens the
existing local page. `--no-browser` suppresses browser opening; `--port N`
requests a specific loopback port (the default selects an available port).

Database, media, persistent secret, logs and installation metadata are stored
in `%LOCALAPPDATA%\AppForgeApps\<application-id>`. Keep this folder safe:
the secret and database are needed for the existing installation. The opaque ID
is stored in `appforge-offline.json`. Copies of the same generated project
share local data for the same Windows user; independently generated projects
have distinct IDs. A fresh generation is a different installation.

The launcher backs up an existing SQLite database before pending migrations.
If migration fails, startup stops and the original database and backup remain
in place; the launcher does not automatically restore either. Missing or
incompatible metadata, a missing database or secret after setup, and an
unavailable data directory stop startup. Do not delete these files as a repair.
General upgrades and downgrades are not supported by this checkpoint.

The local HTTP service is restricted to 127.0.0.1 and is not an OS sandbox.
Only run generated projects from sources you trust.

## Windows package checkpoint

A frozen sales/inventory example was previously exercised on a developer's
Windows 11 x64 machine. Default-browser opening from the EXE remains
unverified pending manual testing. Clean Windows without Python, enforced
offline execution, and Windows 10 compatibility remain unverified. This is not
a claim of full Windows compatibility.

The Windows distribution is experimental. The package manifest records whether
the launcher was signed and verified. Extract and retain the
complete one-folder distribution, including the EXE and `_internal` folder;
moving the EXE alone is unsupported. General upgrades and downgrades remain
unsupported. See `OFFLINE_DISTRIBUTION_CONTRACT.md` in the Anuvadak repository
for the manual verification checklist.
