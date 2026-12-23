# Deploying Dolly

Phase 10, part 1: the production configuration. Nothing here creates cloud resources; the AWS side (ECS, RDS, the
load balancer, S3 and SQS) is Terraform, written separately and applied only by the owner.

## What runs

| Service | Image | What it does |
|---|---|---|
| `web` | `frontend/Dockerfile` | The browser app, built with Vite and served by nginx. Proxies `/api`, `/admin` and `/static` to `backend` (same origin, as in development), with buffering off for the `/api/stream/` server-sent events. Unknown paths serve `index.html` (the app's own routes). |
| `backend` | `backend/Dockerfile` | Django under gunicorn (gthread: the event stream holds a thread per open tab). Runs migrations on start, serves the API and the admin's static files. Runs as an unprivileged user. Health check: `GET /api/health/` (no login; 200 when Postgres answers, 503 when not). |
| `consumer` | `backend/Dockerfile` | `manage.py consume_events`: job events from SQS into Postgres. One copy is enough. |

Workers stay on Modal (`modal deploy workers/app.py`); they never talk to the backend directly. Deploy them with `tools/deploy-workers`: it runs that deploy, then `manage.py refresh_versions`, which proposes
whatever the new code brings to each base model (`dolly_core.upgrades`) as a **Latest** version with its review, next
to the **Approved** one. Nothing is applied until the filmmaker approves.

On AWS (DOLLY.md section 10, [infra/terraform](../infra/terraform/README.md)) the `web` and `backend` containers run
in one Fargate task, where nginx reaches the backend on localhost (`DOLLY_BACKEND=127.0.0.1:8000`; in docker compose
it's `backend:8000`), the consumer is a second service from the backend image, and the load balancer ends TLS and
calls `/api/health/` over plain HTTP. The Terraform is written and validated but only the owner applies it; it costs
about $75 a month (see its README).

## Try it on one machine

```sh
cp backend/.env.prod.example backend/.env.prod        # fill it in (see below); never commit it
docker compose -f docker-compose.prod.yml --profile local-db up --build
open http://localhost:8080
```

With `--profile local-db`, set `DATABASE_URL=postgres://dolly:dolly@db:5432/dolly`. Without it, point `DATABASE_URL`
at a real Postgres. For a plain-HTTP local trial set `SECURE_SSL_REDIRECT=false` and `SECURE_COOKIES=false`
(production keeps both on). Create the first login with `docker compose -f docker-compose.prod.yml exec backend
python manage.py adduser`.

## Settings

Everything is an environment variable (django-environ), so one image runs everywhere. `backend/.env.prod.example`
lists them with production values; `manage.py check --deploy --fail-level WARNING` is clean with them
(`tests/test_deploy.py` checks that, and that every variable is documented here).

| Variable | Production value | What it's for |
|---|---|---|
| `SECRET_KEY` | 50+ random characters (`python -c "import secrets; print(secrets.token_urlsafe(50))"`), from Secrets Manager | Signs sessions and CSRF tokens. |
| `DEBUG` | `false` | Never on in production. |
| `ALLOWED_HOSTS` | the site's host name, e.g. `dolly.example.com` | Host header check. |
| `CSRF_TRUSTED_ORIGINS` | `https://` + the host name | CSRF origin check for the browser app. |
| `DATABASE_URL` | `postgres://user:password@host:5432/dolly` (RDS), from Secrets Manager | The source of truth. |
| `BEHIND_TLS_PROXY` | `true` | TLS ends at the load balancer; trust its `X-Forwarded-Proto`. Only set it behind a proxy that sets that header. |
| `SECURE_SSL_REDIRECT` | `true` | Redirect HTTP to HTTPS (except `/api/health/`, which the load balancer calls over HTTP). |
| `SECURE_COOKIES` | `true` | Session and CSRF cookies only over HTTPS. |
| `SECURE_HSTS_SECONDS` | `31536000` | Browsers use HTTPS only for a year. Start lower (e.g. `3600`) the first time, then raise it. |
| `SECURE_HSTS_INCLUDE_SUBDOMAINS` | `true` | HSTS for subdomains too. |
| `SECURE_HSTS_PRELOAD` | `false` until the domain is final | Opt-in to browsers' preload list; hard to undo. When you turn it on, remove `security.W021` from `SILENCED_SYSTEM_CHECKS`. |
| `DOLLY_BUCKET` | the S3 bucket | File contents by hash. |
| `DOLLY_PREFIX` | `dolly-prod/` | Keeps production apart from `dolly-dev/` in the bucket. |
| `DOLLY_AWS_PROFILE` | empty | Empty = the default credential chain (the ECS task role). Locally it names a profile. |
| `AWS_DEFAULT_REGION` | `us-east-1` | S3 and SQS region. |
| `DOLLY_EVENTS_QUEUE_NAME` | `dolly-prod-events.fifo` | The job events FIFO queue (or set `DOLLY_EVENTS_QUEUE` to its URL). |
| `MODAL_TOKEN_ID`, `MODAL_TOKEN_SECRET` | a Modal token, from Secrets Manager | Starting jobs and asking Modal about stuck ones. |
| `LOG_LEVEL` | `INFO` | Logs go to stdout (CloudWatch on ECS). |

Also read, with defaults that suit production: `SILENCED_SYSTEM_CHECKS` (default: the two drf-spectacular schema
warnings for function views, which nothing depends on, and `security.W021`, HSTS preload).

## Not yet

- CI pushing the images to ECR and deploying them: `.github/workflows/ci.yml` runs the checks and builds the images
  on main, but pushes nothing until AWS credentials are added to the repository (the owner's call).
- Who may log in stays `manage.py adduser`; there is no sign-up (DOLLY.md section 3).
