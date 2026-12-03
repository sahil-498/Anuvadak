# Windows offline distribution: inspection checkpoint

## Windows package verification status

A frozen sales/inventory application was previously exercised on the
developer's Windows 11 x64 machine. This is the only Windows platform tested
for the frozen runtime; it is not a claim of full Windows compatibility.
Default-browser opening from the EXE remains unverified pending manual
testing. A clean Windows installation without Python, enforced offline
execution, and Windows 10 compatibility also remain unverified. These are
verification gaps, not confirmed application defects.

The distribution is unsigned and experimental. Extract and retain the
complete one-folder distribution, including the EXE and its `_internal` folder;
moving only the EXE is unsupported. General upgrades and downgrades are not
supported by this checkpoint.

### Manual verification checklist

Record the Windows version, architecture, package hash, test date, and whether
the environment is a disposable clean installation before filling in results.
Use fresh temporary application data. For enforced-offline checks, use an
already available disposable Windows environment with networking disabled by
its supported isolation configuration; do not disable the host's networking.
Make only the complete extracted distribution available to that environment.
Do not record passwords, secrets, or unrelated browser traffic in the results.

| Check | Expected result | Actual result |
| --- | --- | --- |
| First launch and browser | Administrator setup finishes before the default browser opens the ready application at `127.0.0.1`. |  |
| Duplicate launch | Starting the EXE again reopens the existing local application without starting a second server. |  |
| Startup failure | With a deliberately unavailable data directory in a separate temporary test environment, startup stops without opening an application page. |  |
| Clean installation | In the disposable Windows environment, `python` and `pip` are unavailable on `PATH`; the complete extracted distribution launches without installing either. |  |
| Enforced offline operation | With the disposable environment's networking disabled, login and local CSS, JavaScript, and theme assets work without runtime downloads. |  |
| Business workflow | Create a product with stock 5, an order, and a related line with quantity 2; confirming the order changes stock to 3. |  |
| Shutdown and restart | Stop the launcher, restart it, log in, and confirm the account, order, and stock value persist. |  |
| Windows 10 x64 | Repeat the relevant checks on a separate Windows 10 x64 environment and record that environment's results. |  |

## Source runtime update

The generated source runtime now has an offline profile, a local launcher and
per-project identity. See the generated `OFFLINE_README.md` for operation and
storage. Unique installation identities are an intentional exception to the
plan's byte-for-byte deterministic generation goal. A copied generated
directory retains its ID; a fresh generation receives a different one.

The source runtime was tested on Windows 11 x64 with Python 3.12.9, Django
6.1.2, WhiteNoise 6.7.0 and Waitress 3.0.2. Waitress is pinned separately in
the generated `requirements-offline.txt`. At that source-only checkpoint,
PyInstaller and frozen executables had not yet been verified.

## Historical initial inspection

The text below records the earlier inspection and its then-current gaps; it is
not the current package verification status.

This is an incomplete design checkpoint, not a supported distribution or a
claim that an executable has been built.

The proposed package is a PyInstaller one-folder build of an existing
AppForge-generated Django project, served by Waitress on `127.0.0.1` and opened
in the default browser. It needs a separate settings module that does not import
the normal dotenv-backed settings. User data belongs under
`%LOCALAPPDATA%\AppForgeApps\<opaque-application-id>`, outside the package.
The ID must persist when repackaging a project and must differ for independent
projects, even when their names or specifications match. Copies of a package
with the same ID will use the same local data on the same Windows account.

The existing generator makes migrations and copies templates and the selected
theme; the packaging process must explicitly include these resources, dynamic
Django modules, and collected static files. `setup_roles` also reads optional
administrator credentials from the environment, so the offline launcher must
avoid that bootstrap path while setting up groups. First-run credentials need
interactive password validation and hashing. Existing databases need a safe
backup before pending migrations. The build is intended for trusted
AppForge-generated projects and is not an operating-system sandbox.

Inspection was performed on Windows 11 x64 with Python 3.12.9. The project
virtual environment contains Django 6.1.2 and WhiteNoise 6.12.0. PyInstaller
and Waitress are not installed there and no local pip wheels for them were
found. No PyInstaller or Waitress version has been selected or verified for
this build. A Windows x64 Python environment with compatible, pinned versions
of those two packages is a prerequisite for a real build; build and runtime
dependencies must be declared separately once verified. The generated source
requirements currently specify WhiteNoise 6.7.0, so the version actually used
in an executable must be recorded rather than inferred from that file.

The offline settings, persistent identity and storage, launcher, packaging
command, manifest, migration handling, and executable verification remain to
be implemented. Windows 10, a clean Windows installation without Python, and
any frozen executable have not been tested.
