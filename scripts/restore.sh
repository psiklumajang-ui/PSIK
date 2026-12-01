#!/usr/bin/env bash
# Pemulihan dari cadangan.  ./scripts/restore.sh backup/siverenja-db-XXXX.dump backup/siverenja-berkas-XXXX.tar.gz
set -euo pipefail
DB_DUMP="$1"; FILES="$2"
read -r -p "Data saat ini akan DITIMPA. Ketik YA untuk melanjutkan: " ok
[ "$ok" = "YA" ] || { echo "Dibatalkan."; exit 1; }
docker compose exec -T db pg_restore -U siverenja -d siverenja --clean --if-exists < "$DB_DUMP"
docker compose run --rm -T --entrypoint sh web -c "rm -rf /data/storage/* && tar xzf - -C /data" < "$FILES"
echo "Pemulihan selesai."
