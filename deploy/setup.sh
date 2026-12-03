#!/usr/bin/env bash
# Run on a new Ubuntu 24.04 AWS server, from the project folder: bash deploy/setup.sh
# Safe to run again (also after `git pull`, to update the site).
set -euo pipefail
cd "$(dirname "$0")/.."

[ -f backend/.env ] || { echo "backend/.env is missing. Create it first: it holds your keys."; exit 1; }

sudo apt-get update -q
sudo apt-get install -y -q docker.io docker-compose-v2 docker-buildx

# 2 GB of swap: spare room while the company job list is being rebuilt.
if [ ! -f /swapfile ]; then
  sudo fallocate -l 2G /swapfile
  sudo chmod 600 /swapfile
  sudo mkswap /swapfile
  sudo swapon /swapfile
  echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
fi

# Free HTTPS address made from this server's public IP, e.g. 13-200-1-2.sslip.io
if [ ! -f .env ]; then
  token=$(curl -sfX PUT http://169.254.169.254/latest/api/token -H "X-aws-ec2-metadata-token-ttl-seconds: 60")
  ip=$(curl -sf -H "X-aws-ec2-metadata-token: $token" http://169.254.169.254/latest/meta-data/public-ipv4)
  echo "SITE_ADDRESS=${ip//./-}.sslip.io" > .env
fi

sudo docker compose up -d --build --wait   # returns once the site really answers
echo "Done. Open https://$(grep -oP '(?<=SITE_ADDRESS=).*' .env)"
