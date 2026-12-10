# Running ZORA with Docker

ZORA runs as four containers ("boxes"), started together by Docker Compose:

| Box | What it runs | Reachable from outside? |
|---|---|---|
| `db` | PostgreSQL 18 with pgvector. Data lives in the `db-data` volume | No |
| `app` | FastAPI and the built React screen. Runs database migrations on every start | No |
| `proxy` | Caddy. The only way in; on a server with a domain it gets HTTPS certificates by itself | Yes (ports 80 and 443) |
| `ollama` | The AI models (`qwen3:4b`, `nomic-embed-text`). Optional: started with `--profile ollama` | No |

The files: `Dockerfile` (the app image), `docker-compose.yml` (the four boxes), `deploy/Caddyfile` (the proxy), `deploy.env.example` (settings), and `deploy/backup.sh` and `deploy/restore.sh`.

## Everyday commands

Run from the repository root.

| Task | Command |
|---|---|
| Start (models from Ollama on this Mac) | `docker compose up -d --build` |
| Start (models in Docker too, on a Linux server) | `docker compose --profile ollama up -d --build` |
| See what is running | `docker compose ps` |
| See the app's log | `docker compose logs -f app` |
| Stop (data is kept) | `docker compose down` |
| Back up the database | `sh deploy/backup.sh` (keeps the newest 14 in `backups/`; also copies to S3 when `BACKUP_S3_BUCKET` is set in `.env`) |
| Restore a backup | `sh deploy/restore.sh backups/FILE.dump` (replaces all data; asks first) |
| Add a user | `docker compose exec app python -m app.auth.users add USERNAME "Name"` |
| Download the models (server, first time) | `docker compose exec ollama ollama pull qwen3:4b` and `docker compose exec ollama ollama pull nomic-embed-text` |

Never run `docker compose down -v`: `-v` deletes the volumes, which hold the database and the models.

## On this Mac (testing)

Docker runs inside Colima, a small Linux machine (3 GB of memory while running).

```sh
colima start --cpu 4 --memory 3 --disk 40   # start Docker (after a restart of the Mac)
cp deploy.env.example .env                  # first time only; then set POSTGRES_PASSWORD (openssl rand -hex 24)
docker compose up -d --build                # open http://localhost:8080/app/
docker compose down && colima stop          # stop and give the memory back
```

On the Mac, `OLLAMA_URL=http://host.docker.internal:11434` uses the Ollama already installed here, because Docker on a Mac cannot use the Mac's graphics chip and would be much slower.

A new database is empty. To copy the data from the Mac's own database (plan facts, help pages, users):

```sh
mkdir -p backups
pg_dump -d zora_dev --format=custom --no-owner -f backups/mac-zora_dev.dump
sh deploy/restore.sh backups/mac-zora_dev.dump
```

## On AWS: an ARM server (m7g.xlarge, Ubuntu)

`m7g.xlarge` is an ARM (Graviton) server with 4 vCPUs and 16 GB of memory, enough for `qwen3:4b` on the processor (no GPU, so drafts are slower than on the Mac). Every image ZORA uses has an ARM version. Check the current hourly price for your region in the AWS pricing calculator before starting it; it is billed while it runs.

### 1. Create the server (AWS console)

Shortcut: `deploy/aws-create-server.sh` does all of step 1 (key pair, security group, server, Elastic IP) plus a monthly budget alarm. Upload it to **AWS CloudShell** (Actions → Upload file) and run `MY_IP=<your public IP> ALERT_EMAIL=<you> bash aws-create-server.sh`. It defaults to Mumbai and `m7i-flex.large` (x86, 8 GB), the largest type a free-plan account may launch; for `m7g.xlarge` (paid plan) add `INSTANCE_TYPE=m7g.xlarge ARCH=arm64`. Then download `zora-key.pem` (Actions → Download file). Run it in CloudShell, not on a computer whose AWS CLI is signed in to another account. On 8 GB servers, add swap before starting the models (`docs/deployment.md` step 3).

Or by hand in the console:

- **EC2 → Launch instance**: Ubuntu Server 24.04 LTS, architecture **64-bit (Arm)**, type **m7g.xlarge**, a key pair for SSH, and a **40 GB gp3** disk (the models, images and database need about 15 GB).
- **Security group**: SSH (22) from **your IP only**; HTTP (80) and HTTPS (443) from anywhere. Never open 5432, 8000 or 11434.
- **Elastic IP**: allocate one and associate it with the server, so its address never changes.
- For S3 backups (optional): create a bucket, and give the server an **IAM role** allowed to `s3:PutObject` on it (EC2 → Actions → Security → Modify IAM role). Then no keys are stored on the server.

### 2. A free name with DuckDNS

At duckdns.org, sign in, create a name (for example `zora-yourname`), and set its IP to the Elastic IP. The address is then `zora-yourname.duckdns.org`. Because the Elastic IP never changes, no update script is needed. Caddy fetches the HTTPS certificate by itself once ports 80 and 443 are open and the name points at the server.

### 3. Install Docker (on the server)

```sh
ssh -i your-key.pem ubuntu@zora-yourname.duckdns.org
sudo apt-get update && sudo apt-get install -y ca-certificates curl git
curl -fsSL https://get.docker.com | sudo sh           # Docker Engine and the compose plugin
sudo usermod -aG docker ubuntu && exit               # log out and back in so 'docker' works without sudo
ssh -i your-key.pem ubuntu@zora-yourname.duckdns.org
docker compose version                               # check it works
```

For S3 backups, also install the AWS CLI: `sudo snap install aws-cli --classic`.

On an 8 GB server (`m7i-flex.large`), add 4 GB of swap so a busy moment slows down instead of crashing:

```sh
sudo fallocate -l 4G /swapfile && sudo chmod 600 /swapfile
sudo mkswap /swapfile && sudo swapon /swapfile
echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab   # keep it after a restart
free -h                                                      # Swap: 4.0Gi
```

### 4. Get the code

The repository is private, so give the server a read-only **deploy key**:

```sh
ssh-keygen -t ed25519 -f ~/.ssh/zora_deploy -N ""
cat ~/.ssh/zora_deploy.pub      # GitHub → repository → Settings → Deploy keys → Add (leave "write access" off)
printf 'Host github.com\n  IdentityFile ~/.ssh/zora_deploy\n' >> ~/.ssh/config
git clone git@github.com:selvaganapathiramaraj-gif/zora.git ~/zora && cd ~/zora
```

### 5. Settings (.env)

```sh
cp deploy.env.example .env && nano .env
```

| Setting | Value on the server |
|---|---|
| `POSTGRES_PASSWORD` | the output of `openssl rand -hex 24` |
| `SITE_ADDRESS` | `zora-yourname.duckdns.org` |
| `COOKIE_SECURE` | `true` |
| `HTTP_PORT` / `HTTPS_PORT` | `80` / `443` |
| `OLLAMA_URL` | `http://ollama:11434` |
| `BACKUP_S3_BUCKET` | your bucket name, or leave it commented out |

### 6. Start everything and download the models

```sh
docker compose --profile ollama up -d --build      # first build takes several minutes
docker compose exec ollama ollama pull qwen3:4b
docker compose exec ollama ollama pull nomic-embed-text
docker compose ps                                  # db, app and ollama healthy or up; proxy up
```

### 7. Copy the data in

The new database is empty. On the Mac, make a dump and copy it to the server:

```sh
# on the Mac, in the repository folder
pg_dump -d zora_dev --format=custom --no-owner -f backups/mac-zora_dev.dump
scp -i your-key.pem backups/mac-zora_dev.dump ubuntu@zora-yourname.duckdns.org:zora/backups/
```

```sh
# on the server, in ~/zora
sh deploy/restore.sh backups/mac-zora_dev.dump     # type yes
```

The dump includes the Mac's user accounts and their password hashes; delete it from both machines once restored if those accounts should not exist on the server.

### 8. Accounts and a first check

```sh
docker compose exec app python -m app.auth.users add USERNAME "Display Name"   # asks for the password
docker compose exec app python -m app.auth.users list
curl -s https://zora-yourname.duckdns.org/api/health                          # "status":"ok"
```

Open `https://zora-yourname.duckdns.org/app/`, sign in, and run one draft and one question.

### 9. Daily backup with cron

```sh
mkdir -p ~/zora/backups
crontab -e
# add this line: every day at 02:00 server time (UTC on EC2)
0 2 * * * cd /home/ubuntu/zora && sh deploy/backup.sh >> backups/backup.log 2>&1
```

The next morning, check `backups/backup.log` and, if S3 is set, the bucket. Try one restore on a copy before relying on the backups.

### Updating to a new version

```sh
cd ~/zora && git pull
docker compose --profile ollama up -d --build      # rebuilds the app; migrations run on start
```

Take a backup first (`sh deploy/backup.sh`). Use anonymised notes only until backups, monitoring and access rules are in place.

## Checked on 2026-11-15 (Mac, Colima)

The image builds (333 MB). The containers start healthy, and migrations reach 0006. A dump of `zora_dev` restores (149 plan facts, 1,577 embedded chunks, users). `/api/health` returns ok through the proxy. Inside the container, Test 3 drafts Books Premium and the coupons question is answered with citations and the plan table. A failed sign-in is logged from the visitor's address, not the proxy's, so lockout works behind the proxy. `backup.sh` writes a 6.4 MB dump.

On 2026-11-15 again: the Ollama image was pinned to 0.34.4 (the Mac's version; ARM and Intel images exist, as do ARM images for pgvector, Caddy, Python and Node). A round trip worked: `backup.sh` made a dump, all plan facts were deleted (149 → 0), and `restore.sh` brought them back (149, with 1,577 chunks and the users), and `/api/health` was ok afterwards. The S3 copy was checked with a stand-in `aws` command (correct `s3://BUCKET/zora/FILE` path), and with the AWS CLI missing (local copy kept, exit 1). It has not yet run against a real bucket.
