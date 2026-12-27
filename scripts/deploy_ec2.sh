#!/usr/bin/env bash
# Idempotent EC2 deployment script for the XAU/USD 6-Agent FastAPI Backend.
# Safe around existing strategies: checks port conflicts before starting.
set -euo pipefail

REPO_URL="${REPO_URL:-https://github.com/ajithkumar31082004-bit/multi-agent-trading-.git}"
APP_DIR="${APP_DIR:-$HOME/multi-agent-trading-}"
HOST_PORT="${HOST_PORT:-8000}"

echo "==> [1/5] Checking Docker & Docker Compose..."
if ! command -v docker >/dev/null 2>&1; then
  sudo apt-get update -y
  sudo apt-get install -y ca-certificates curl gnupg git
  curl -fsSL https://get.docker.com | sudo sh
  sudo usermod -aG docker "$USER" || true
fi

if ! docker compose version >/dev/null 2>&1; then
  sudo apt-get update -y
  sudo apt-get install -y docker-compose-plugin
fi

echo "==> [2/5] Syncing repository into ${APP_DIR}..."
if [ -d "${APP_DIR}/.git" ]; then
  git -C "${APP_DIR}" fetch origin main
  git -C "${APP_DIR}" pull --ff-only origin main
else
  git clone --branch main "${REPO_URL}" "${APP_DIR}"
fi

cd "${APP_DIR}"
mkdir -p data

echo "==> [3/5] Checking .env and port ${HOST_PORT}..."
if [ ! -f .env ]; then
  cp .env.example .env
  # Set production-safe defaults with live Vercel CORS origin
  sed -i 's|^CORS_ALLOWED_ORIGINS=.*|CORS_ALLOWED_ORIGINS=https://multi-agent-trading-nine.vercel.app,http://localhost:5173|' .env
  sed -i 's|^SUPABASE_URL=.*|SUPABASE_URL=https://ausjoahohcaezmqvnmhc.supabase.co|' .env
  echo "WARNING: Created .env from .env.example in safe paper/mock mode."
  echo "         Populate SUPABASE_SECRET_KEY, OANDA_API_TOKEN/OANDA_ACCOUNT_ID, and LLM keys before switching off mock mode."
fi

# Respect HOST_PORT override from .env if present
if grep -q '^HOST_PORT=' .env; then
  HOST_PORT="$(grep '^HOST_PORT=' .env | cut -d'=' -f2- | tr -d '[:space:]')"
fi

# Prevent clobbering another running strategy on the same port
if ss -tlnp 2>/dev/null | grep -q ":${HOST_PORT} " && ! docker ps --format '{{.Names}}' | grep -q '^xauusd-trading-api$'; then
  echo "ERROR: Port ${HOST_PORT} is already in use by another process!"
  echo "       Set HOST_PORT=8001 (or another free port) in ${APP_DIR}/.env and re-run."
  ss -tlnp | grep ":${HOST_PORT} " || true
  exit 1
fi

echo "==> [4/5] Building and starting xauusd-trading-api..."
docker compose up -d --build

echo "==> [5/5] Verifying container status, logs, and /health..."
docker ps --filter "name=xauusd-trading-api"
sleep 5
docker logs --tail 25 xauusd-trading-api
curl -sf "http://127.0.0.1:${HOST_PORT}/health" | python3 -m json.tool || {
  echo "WARNING: /health not ready yet; inspect logs with: docker logs -f xauusd-trading-api"
  exit 1
}
echo "==> Deployment complete! Backend listening on port ${HOST_PORT}."
