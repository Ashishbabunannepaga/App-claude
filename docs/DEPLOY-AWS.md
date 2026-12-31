# Deploying the client app's server on AWS (version 0.1)

Draft, 31 Dec 2026. Nothing here has been run. Prices are rough on-demand figures for AWS Mumbai (ap-south-1) as last known; check the AWS pricing calculator before you commit.

## The choice

| | A. Beside dhAIrya on its EC2 | **B. Its own small EC2, same AWS account and region (lean)** | C. Google Cloud Run + Cloud SQL (Mumbai) |
|---|---|---|---|
| Extra cost a month | ~0 (more disk) | ~US$22 (t3.small $16 + 30 GB gp3 $3 + public IPv4 $3.6) | ~US$60+ (Cloud SQL + Memorystore Redis + Cloud Run) |
| Effect on dhAIrya | Shares CPU and RAM with a server you can't upsize; an upload spike or OCR job slows the live portal | None | None |
| If the app is breached | Attacker is on the same machine as dhAIrya's employee PII | Separate machine; only the read-only role and one read-only bucket token are exposed | Separate cloud |
| Reaching dhAIrya (read-only) | Local network | Private VPC address; dhAIrya's Postgres port open only to this server's security group, `capitup_reader` role | Across clouds: dhAIrya's database would need a public port or a tunnel |
| Per-network code limit | nginx on that box (shared config with dhAIrya) | nginx on this box | Cloud Armor (extra cost) |

**Why B.** The dhAIrya import is manual and one-way (`python -m app.scripts.import_dhairya`), and e-card PDFs come from dhAIrya's R2 bucket with a read-only token (PR 57). So the app never needs a live link to dhAIrya, which removes A's one advantage. B keeps a public, upload-accepting server off the machine that holds employee PII, costs about the price of one lunch a week, and can grow with a stop/start resize. C costs more and puts dhAIrya's database on the open internet.

## Steps for B

### 1. Server (your AWS console)
1. Launch an EC2 **t3.small**, Ubuntu 24.04, ap-south-1, in **the same VPC as dhAIrya's server**, 30 GB gp3, with an Elastic IP. Name it `capitup-app`.
2. Security group `capitup-app`: inbound 443 and 80 from anywhere; 22 from your office IP only.
3. On dhAIrya's database security group, allow 5432 **from security group `capitup-app` only** (not from an IP range).
4. DNS: `api.<your domain>` → the Elastic IP.

### 2. On the server
```bash
sudo apt update && sudo apt install -y docker.io docker-compose-v2 nginx certbot python3-certbot-nginx
sudo fallocate -l 2G /swapfile && sudo chmod 600 /swapfile && sudo mkswap /swapfile && sudo swapon /swapfile
echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
git clone https://github.com/Ashishbabunannepaga/App-claude.git && cd App-claude
```

### 3. Services (`/opt/capitup/compose.prod.yml`, create on the server)
- `postgres`: `pgvector/pgvector:pg16`, data on a named volume, **no published port**.
- `redis`: `redis:7-alpine`, no published port.
- `api`: built from `backend/Dockerfile`, published on `127.0.0.1:8000` only, `env_file: /opt/capitup/.env`.
- `worker`: same image, command `celery -A app.workers.celery_app worker -l info`.
- `beat`: same image, command `celery -A app.workers.celery_app beat -l info`.

Before each release: `docker compose run --rm api alembic upgrade head`.

### 4. Settings (`/opt/capitup/.env`, mode 600, you type the secrets)
Names are in `replica/deploy.md` and `backend/.env.example`. For this build:
`ENV=production`, `DATABASE_URL` (the compose postgres), `REDIS_URL`, `RATE_LIMIT_BACKEND=redis`, `TASKS_EAGER=false`,
`AI_PROVIDER=openai`, `OPENAI_MODEL=gpt-6-luna`, `WHATSAPP_SENDER=meta` + the three WhatsApp values,
`EMAIL_SENDER=smtp` + SMTP values, storage (`STORAGE_BACKEND=s3`, a **new** private bucket for app uploads),
`ECARD_STORAGE=s3` + a **read-only** R2 token for dhAIrya's e-card bucket only,
`FORWARDED_ALLOW_IPS=*` (so the app sees each phone's real address through nginx, not nginx's; safe only because the api port is published on 127.0.0.1, so nothing but nginx can reach it. Behind Docker, nginx's requests arrive from the bridge gateway, not 127.0.0.1, so gunicorn's default would ignore the forwarded address and every phone would share the 60 code checks an hour).
Keep `DHAIRYA_*` out of this file; set them only in the shell when you run an import.

### 5. nginx in front, with the per-network code limit back
`/etc/nginx/sites-available/capitup`:
```nginx
limit_req_zone $binary_remote_addr zone=otp:10m rate=2r/m;   # about 120 code requests an hour per address

server {
    server_name api.YOURDOMAIN;
    client_max_body_size 25m;

    location = /api/v1/auth/otp/request {
        limit_req zone=otp burst=40 nodelay;    # an office onboarding of 40 people at once still gets through
        limit_req_status 429;
        proxy_pass http://127.0.0.1:8000;
        include /etc/nginx/proxy_params;
    }
    location / {
        proxy_pass http://127.0.0.1:8000;
        include /etc/nginx/proxy_params;
    }
}
```
Then `sudo certbot --nginx -d api.YOURDOMAIN`. This keeps PR 55's 20 codes an hour per number and caps how many paid WhatsApp codes one script can trigger.

### 6. Before testers use it
- [ ] `https://api.YOURDOMAIN/health` returns OK; an uptime check on it.
- [ ] Monthly spend limit and alert set in the OpenAI dashboard.
- [ ] Daily Postgres backup (`pg_dump` to the uploads bucket, or an EBS snapshot policy).
- [ ] One WhatsApp login and one email login from a real phone.
- [ ] Dry-run import for one test company, then `--apply`.
- [ ] Tester APK built with `API_BASE_URL=https://api.YOURDOMAIN/api/v1`.
