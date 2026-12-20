# Dolly on AWS: Terraform

Phase 10, part 2. **Written and validated (`terraform fmt -check`, `terraform validate`), never applied by an
agent.** Only the owner runs `plan` and `apply`, with their own AWS credentials, when they decide Dolly should run in
the cloud. See [docs/DEPLOY.md](../../docs/DEPLOY.md) for the images and settings.

## What it makes

| File | Resources |
|---|---|
| `network.tf` | A VPC across two zones: public subnets (load balancer, tasks), private subnets (database), security groups (internet → load balancer → app → database). No NAT gateway, to save about $32 a month: tasks get public IPs, and only the load balancer may reach them. |
| `alb.tf` | An application load balancer: HTTPS with your ACM certificate, HTTP redirected to HTTPS, health check `GET /api/health/`, a 1-hour idle timeout for the event stream. |
| `ecs.tf` | A Fargate cluster; the **app** service (one task: the `web` nginx container in front, the Django `backend` beside it on localhost) and the **consumer** service (`manage.py consume_events`); CloudWatch logs. |
| `database.tf` | RDS Postgres 16 (`db.t4g.micro`, 20 GiB gp3, encrypted, private), automated backups with point-in-time recovery (14 days), deletion protection and a final snapshot. |
| `secrets.tf` | Secrets Manager: `SECRET_KEY` and `DATABASE_URL` (generated), and two empty secrets for the Modal token. |
| `storage.tf` | Reads the existing blob bucket (never creates or deletes it); optionally a TLS-only bucket policy (`manage_bucket_policy`, off: it would replace the bucket's current policy); the events FIFO queue and its dead-letter queue (DOLLY.md section 7.1); ECR repositories for the two images, keeping the last 20. |
| `iam.tf` | The ECS execution role (pull, logs, these secrets), the task role (blobs under this environment's prefix, consume events) and an IAM user for the Modal workers (the same blobs, send events). No access keys are created here. |

## Applying it (owner only)

1. Request an ACM certificate for your domain in `us-east-1` and validate it.
2. Make a `prod.tfvars`:
   ```hcl
   domain          = "dolly.example.com"
   certificate_arn = "arn:aws:acm:us-east-1:...:certificate/..."
   ```
3. `terraform init`, then `terraform plan -var-file=prod.tfvars`, read it, and `terraform apply -var-file=prod.tfvars`.
   (Move the state to S3 first: see the commented backend in `versions.tf`.)
4. Put the Modal token in the two `modal_token_secrets` outputs
   (`aws secretsmanager put-secret-value --secret-id dolly-prod/modal-token-id --secret-string ...`).
5. Create an access key for the `workers_iam_user` output and store it as the Modal secret `dolly-prod-aws`; deploy the
   workers with that environment (`modal deploy workers/app.py`).
6. Build and push the images to the two ECR outputs (CI does this once Phase 10, part 3 is set up), then
   `aws ecs update-service --cluster dolly-prod --service dolly-prod-app --force-new-deployment`.
7. Point the domain at `load_balancer_dns`, then create a login:
   `aws ecs execute-command --cluster dolly-prod --task <id> --container backend --interactive --command "python manage.py adduser"`.

## What it costs (us-east-1, list prices, roughly)

| | per month |
|---|---|
| Load balancer | ~$17 |
| Fargate: app (0.5 vCPU, 1 GB) + consumer (0.25 vCPU, 0.5 GB), always on | ~$27 |
| Public IPv4 addresses (load balancer and tasks) | ~$15 |
| RDS `db.t4g.micro` + 20 GiB + backups | ~$15 |
| Secrets, logs, ECR, SQS | ~$3 |
| **Total** | **~$75** |

That is most of VISION.md's $100 a month for Modal and AI services, so it's worth deciding before applying: keep
running locally (free) until collaborators need it, or budget for it separately.

## Notes

- `.terraform.lock.hcl` pins the providers with hashes for `linux_amd64` (CI) and `darwin_arm64` (your Mac).
- The backend runs migrations when it starts, so the app service never runs two versions side by side
  (`deployment_minimum_healthy_percent = 0`): a deploy has a short outage. Running migrations as a one-off task first
  would remove it.
- The frontend runs as the `web` container. DOLLY.md mentions S3 + CloudFront for it later; the routing would be the
  same (`/api/*` to the load balancer).
