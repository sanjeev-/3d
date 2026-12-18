# dolly-core

Shared core of [Dolly](../docs/DOLLY.md), used by the backend and the Modal workers.

- `dolly_core.storage`: content-addressed blob storage in S3 (`blobs/sha256/<aa>/<hash>`). S3 holds file contents
  only; projects, revisions and jobs live in Postgres (the backend).
- `dolly_core.importer`: stages a legacy `projects/<name>/` folder in Dolly's layout. It scans every `.blend` for
  dependencies, rewrites paths, verifies headlessly, and can upload the staged files as blobs.
- `dolly_core/blender/`: scripts that run inside Blender (`deps.py` scans and relinks; `verify.py` checks a file).
- `dolly_core.config.store_from_env()`: the one way to get a `Store`. It uses the `dolly-dev` AWS profile by default,
  which wins even when root keys are set in the environment.

```bash
/opt/homebrew/bin/python3.13 -m venv .venv-dolly          # once, at the repo root
.venv-dolly/bin/pip install -e 'core[dev]' -r backend/requirements-dev.txt

.venv-dolly/bin/dolly stage poc_mystery_remake            # stage + verify only, into scratch/dolly_import/
cd backend && ../.venv-dolly/bin/python manage.py import_project poc_mystery_remake   # upload + record revision 1

.venv-dolly/bin/python -m pytest core
```
