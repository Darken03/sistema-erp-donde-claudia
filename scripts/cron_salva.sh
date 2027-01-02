#!/bin/sh
# Cron cada 10 minutos en CPanel (sin SDK, sin dependencias extra):
#   */10 * * * * /home/algomio/public_html/dondeclau.algomio.com/scripts/cron_salva.sh
#
# Lee las credenciales de .env_salvas (chmod 600, NUNCA commitear):
#   BACKUP_DESTINO=https://dondeclau.pythonanywhere.com
#   BACKUP_SECRETO=<secreto compartido HMAC, 64 hex>
#   BACKUP_KEY=<frase de cifrado AES-256, NO compartir con el servidor>
#   DB_ENGINE=django.db.backends.mysql
#   DB_NAME=algomio_dondeclaudia
#   DB_USER=...
#   DB_PASSWORD=...
#   DB_HOST=localhost
cd /home/algomio/public_html/dondeclau.algomio.com || exit 1

if [ -f .env_salvas ]; then
  . ./.env_salvas
else
  echo "$(date) ERROR: falta .env_salvas" >> logs/salva.log
  exit 1
fi

export DB_ENGINE DB_NAME DB_USER DB_PASSWORD DB_HOST
export BACKUP_DESTINO BACKUP_SECRETO BACKUP_KEY
export MYSQL_PWD="$DB_PASSWORD"

mkdir -p logs
python3.13 manage.py enviar_salva >> logs/salva.log 2>&1
