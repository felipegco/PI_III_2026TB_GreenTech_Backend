#!/bin/sh
set -e

HASH_ATUAL=$(sha256sum requirements.txt | cut -d' ' -f1)
HASH_SALVO=$(cat /tmp/requirements.sha 2>/dev/null || true)
if [ "$HASH_ATUAL" != "$HASH_SALVO" ]; then
    echo "→ requirements.txt mudou, instalando dependências..."
    pip install --no-cache-dir -q -r requirements.txt
    echo "$HASH_ATUAL" > /tmp/requirements.sha
fi

echo "→ Aplicando migrações..."
python manage.py migrate --noinput

exec python manage.py runserver 0.0.0.0:8000
