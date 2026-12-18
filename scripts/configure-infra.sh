#!/bin/sh
# Never source an env file or echo a secret to stdout.
set -euC
umask 077
target=infra/.env.local
if [ -e "$target" ]; then
  echo "$target already exists" >&2
  exit 1
fi

if [ -d infra/db_data/pgdata ] && [ "${1:-}" != "--import-existing" ]; then
  echo "Восстановите infra/.env.local. Генерация другого ключа сделает старые записи нечитаемыми." >&2
  exit 1
fi
if [ -f infra/.env ]; then
  password=$(sed -n 's/^POSTGRES_PASSWORD=//p' infra/.env)
  case "$password" in
    ''|*[!0-9a-fA-F]*) echo 'Проверьте исходный пароль в infra/.env' >&2; exit 1 ;;
  esac
elif [ -d infra/db_data/pgdata ]; then
  echo 'Нет исходного пароля PostgreSQL' >&2
  exit 1
else
  password=$(openssl rand -hex 32)
fi
cipher=$(openssl rand -base64 32)
token=$(openssl rand -hex 32)
cat > "$target" <<EOF
POSTGRES_DB=accounts_db
POSTGRES_USER=reg_user
POSTGRES_PASSWORD=$password
REDIS_HOST=redis
REDIS_PORT=6379
SECRET_CIPHER_KEY=$cipher
GAMESTONE_SUBMIT_TOKEN=$token
GAMESTONE_API_URL=http://127.0.0.1:8000/api/gamestone/submit/
GAMESTONE_PUBLIC_ORIGIN=
FIRSTMAIL_CREATE_URL=
FIRSTMAIL_API_KEY=
EOF
