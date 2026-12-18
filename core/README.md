# dolly-core

Shared core of [Dolly](../docs/DOLLY.md), used by the backend and the Modal workers.

- `dolly_core.storage`: S3 source of truth. It holds content-addressed blobs, revision manifests, and a per-project
  head pointer that is moved with conditional writes (two writers can't both win).
- `dolly_core.importer`: imports a legacy `projects/<name>/` folder into Dolly's layout. It scans every `.blend` for
  dependencies, rewrites paths, verifies headlessly, and uploads the result as revision 1.
- `dolly_core/blender/`: scripts that run inside Blender (`deps.py` scans and relinks; `verify.py` checks a file).

```bash
/opt/homebrew/bin/python3.13 -m venv .venv-dolly          # once, at the repo root
.venv-dolly/bin/pip install -e 'core[dev]'

.venv-dolly/bin/dolly import poc_mystery_remake           # stage + verify into scratch/dolly_import/
env -u AWS_ACCESS_KEY_ID -u AWS_SECRET_ACCESS_KEY \
  .venv-dolly/bin/dolly import poc_mystery_remake --commit  # upload as revision 1 (dolly-dev profile)

env -u AWS_ACCESS_KEY_ID -u AWS_SECRET_ACCESS_KEY .venv-dolly/bin/python -m pytest core
```

The CLI always uses the `dolly-dev` AWS profile (override with `DOLLY_AWS_PROFILE`), never whatever keys are in the
environment. If `AWS_ACCESS_KEY_ID` is set in your shell it takes precedence over profiles, which is why the
examples unset it.
