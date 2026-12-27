#!/usr/bin/env bash
# Use the running DB only. Never recreate application containers or change image tags.
set -euo pipefail
cd "$(dirname "$0")/.."
case "${1:-}" in
  "") sql='SELECT count(*) AS due FROM collection_studies s WHERE holdout_expired(s)' ;;
  --apply) sql='WITH expired AS (DELETE FROM collection_studies s WHERE holdout_expired(s)
                 RETURNING 1) SELECT count(*) AS removed FROM expired' ;;
  *) exit 2 ;;
esac
docker compose --env-file .env.production -p auvylen-b -f docker-compose.prod.yml \
  exec -T postgres sh -c 'exec psql -X -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"' \
  <<<"SET lock_timeout='5s'; SET statement_timeout='60s'; $sql;"
