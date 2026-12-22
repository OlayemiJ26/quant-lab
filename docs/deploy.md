# Deploying the Phase 1 stack

Server: Hetzner Cloud CX53 (16 shared vCPU, 32 GB RAM, 320 GB disk), Germany, Ubuntu 24.04,
billed hourly. Chosen in milestone 8 from a cost comparison; see PROGRESS.md.

## 1. Create the server (Hetzner Cloud Console)
Project `quant-lab` → Add server → location Falkenstein or Nuremberg → image Ubuntu 24.04 →
Shared vCPU, x86 → CX53 → public IPv4 and IPv6 → add your SSH public key → firewall with one
inbound rule, TCP 22 (SSH) → no backups, no volumes → name `quant-lab-1`.

## 2. Check the outside sources first
```
ssh root@<server-ip>
git clone https://github.com/OlayemiJ26/quant-lab.git && cd quant-lab
python3 tools/connectivity_check.py
```
Every required line should say PASS. HTTP 451 means a source blocks this location: delete the
server (hourly billing) and pick another location before going further.

## 3. Secure the server and install Docker
```
bash infra/server/setup.sh
```
Then, in a new terminal and before closing the first, check `ssh quant@<server-ip>` works.
Root login and passwords are switched off once the `quant` user has a key.

## 4. Start the stack (next step)
Secrets go in `.env` on the server only. All ports listen on 127.0.0.1
(`infra/compose.server.yaml`); the screens are reached through an SSH tunnel until the web step:
```
scp ~/quant-lab/.env quant@<server-ip>:~/quant-lab/.env   # from your own computer
infra/server/stack.sh check    # lists which keys are set, never their values
infra/server/stack.sh up       # build and start everything (first time: about 10 minutes)
infra/server/stack.sh ps       # status of every service
ssh -L 3000:localhost:3000 quant@<server-ip>    # then open http://localhost:3000
```

## Firewall rules
| When | Hetzner Cloud Firewall (inbound) |
|---|---|
| From creation | TCP 22 (SSH) |
| Web step, only once agreed | TCP 443 (HTTPS), plus TCP 80 for the certificate check |
Kafka, kdb, S3 and the API are never opened to the internet.
