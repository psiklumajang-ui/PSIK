#!/usr/bin/env bash
# Backup database PostgreSQL dan berkas privat SIVERENJA.
# Pemakaian (di server Docker):  ./scripts/backup.sh /path/folder/backup
set -euo pipefail
DEST="${1:-./backup}"
STAMP="$(date +%Y%m%d-%H%M%S)"
mkdir -p "$DEST"
docker compose exec -T db pg_dump -U siverenja -Fc siverenja > "$DEST/siverenja-db-$STAMP.dump"
docker compose run --rm -T --entrypoint tar web czf - -C /data storage > "$DEST/siverenja-berkas-$STAMP.tar.gz"
# simpan 30 cadangan terakhir
ls -1t "$DEST"/siverenja-db-*.dump | tail -n +31 | xargs -r rm --
ls -1t "$DEST"/siverenja-berkas-*.tar.gz | tail -n +31 | xargs -r rm --
echo "Backup selesai: $DEST (stempel $STAMP)"
