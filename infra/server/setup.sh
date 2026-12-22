#!/usr/bin/env bash
# Prepares a fresh Ubuntu 24.04 server for Quant Lab. Run once, as root:
#     sudo bash infra/server/setup.sh
#
# What it does:
#   1. Installs security updates, automatic updates, fail2ban and git.
#   2. Installs Docker Engine and Compose from Docker's own repository.
#   3. Creates a user "quant" who can run Docker, with root's SSH key.
#   4. SSH: keys only, no passwords, no root login (only once the new user's key is in place).
#   5. Server firewall (ufw): SSH only. Web ports are opened later, as a separate step.
#
# Docker's published ports bypass ufw, so the Hetzner Cloud Firewall (outside the server) is the
# real gate: keep it to SSH until the web step. The stack's ports are also bound to 127.0.0.1 on
# the server (infra/compose.server.yaml).
set -euo pipefail

NEW_USER="${1:-quant}"
[ "$(id -u)" -eq 0 ] || { echo "run as root"; exit 1; }
. /etc/os-release
[ "${ID}" = "ubuntu" ] || { echo "expected Ubuntu, found ${ID}"; exit 1; }

echo "== 1. updates"
export DEBIAN_FRONTEND=noninteractive
apt-get update -q
apt-get upgrade -y -q
apt-get install -y -q ca-certificates curl git ufw fail2ban unattended-upgrades
dpkg-reconfigure -f noninteractive unattended-upgrades

echo "== 2. Docker"
install -m 0755 -d /etc/apt/keyrings
curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
chmod a+r /etc/apt/keyrings/docker.asc
echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] \
https://download.docker.com/linux/ubuntu ${VERSION_CODENAME} stable" > /etc/apt/sources.list.d/docker.list
apt-get update -q
apt-get install -y -q docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
systemctl enable --now docker

echo "== 3. user ${NEW_USER}"
if ! id -u "${NEW_USER}" >/dev/null 2>&1; then
  adduser --disabled-password --gecos "" "${NEW_USER}"
fi
usermod -aG docker,sudo "${NEW_USER}"
echo "${NEW_USER} ALL=(ALL) NOPASSWD:ALL" > "/etc/sudoers.d/90-${NEW_USER}"
chmod 440 "/etc/sudoers.d/90-${NEW_USER}"
install -d -m 700 -o "${NEW_USER}" -g "${NEW_USER}" "/home/${NEW_USER}/.ssh"
if [ -s /root/.ssh/authorized_keys ]; then
  install -m 600 -o "${NEW_USER}" -g "${NEW_USER}" /root/.ssh/authorized_keys \
    "/home/${NEW_USER}/.ssh/authorized_keys"
fi

echo "== 4. SSH"
if [ -s "/home/${NEW_USER}/.ssh/authorized_keys" ]; then
  cat > /etc/ssh/sshd_config.d/90-quantlab.conf <<CONF
PasswordAuthentication no
KbdInteractiveAuthentication no
PermitRootLogin no
CONF
  sshd -t
  systemctl reload ssh
else
  echo "!! no SSH key for ${NEW_USER}: root login left on so you are not locked out"
fi

echo "== 5. firewall"
ufw default deny incoming
ufw default allow outgoing
ufw allow OpenSSH
ufw --force enable

echo
echo "Done. Keep this window open, and in a NEW terminal check you can log in:"
echo "    ssh ${NEW_USER}@$(hostname -I | cut -d' ' -f1)"
