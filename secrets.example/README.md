# Secrets Directory Specification

In production and development, the `secrets/` directory holds one file per secret, mode `0600`, owned by `uid:gid 1000:1000`.

Mounted as Docker secrets into container runtime at `/run/secrets/`.

Files required in Phase 1:
- `pg_superuser_password`: PostgreSQL root superuser password
- `tr_migrator_password`: Migration runner database user password
- `tr_app_password`: Application worker database user password
- `tr_ro_password`: Read-only reporting database user password
- `tr_bot_password`: Least-privilege Telegram bot database user password (`tr_bot`, SEC-50)
- `telegram_bot_token`: Telegram Bot API token
- `alerter_bot_token`: Standalone security alerter Telegram bot token
- `restic_password`: Encrypted backup repository password

Files required in Phase 4 & Phase 12 (`web` and `jarvis` profiles):
- `api_service_token`: Shared service token sent by `web` and `voice-live` in `X-Service-Token` to `api` and `api-voice` (generate with `openssl rand -hex 32`)
- `voice_live_token`: Reserved token for host-side `voice-live` client authentication (Phase 12)

Files required for optional Stage 3 profiles & features (never required by default `docker compose up -d postgres squid`):
- `changedetection_api_key`: API key for the `changedetection` exam notification watcher (`exams` profile, Phase 3 Task 7; generate with `umask 077 && openssl rand -hex 32 > secrets/changedetection_api_key`)
- `group_salt`: HMAC-SHA256 member ID salt (>= 16 chars) for privacy-mode Telegram study groups (`TR_STUDY_GROUP_IDS`, Phase 9 Task 2, SEC-26; study groups stay disabled when absent; generate with `umask 077 && openssl rand -hex 32 > secrets/group_salt`)
- `searxng_secret`: Server `secret_key` rendered by `bash infra/searxng/render_settings.sh` into `data/searxng/settings.yml` (mode `0600`) before starting the `searxng` container (`world` profile, Phase 7 Task 8; generate with `umask 077 && openssl rand -hex 32 > secrets/searxng_secret`)

## Provisioning `tr_bot` on an Existing Database

`postgres` intentionally does not mount `tr_bot_password` so `docker compose up -d postgres squid` works before `secrets/tr_bot_password` is created. On a fresh database, `01-roles.sh` creates `tr_bot` with `NOLOGIN`. Before starting `bot`, create `secrets/tr_bot_password` (mode `0600`), enable the login role in PostgreSQL via stdin, and run `migrate` (migration `0017_add_tr_bot_role` grants only the exact minimal privileges):

```bash
umask 077 && openssl rand -hex 32 > secrets/tr_bot_password
PW="$(cat secrets/tr_bot_password)"
docker compose exec -T postgres psql -v ON_ERROR_STOP=1 -U postgres -d techradar <<EOSQL
DO \$\$ BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'tr_bot') THEN
        CREATE ROLE tr_bot WITH LOGIN ENCRYPTED PASSWORD '${PW}';
    ELSE
        ALTER ROLE tr_bot WITH LOGIN ENCRYPTED PASSWORD '${PW}';
    END IF;
END \$\$;
GRANT CONNECT ON DATABASE techradar TO tr_bot;
GRANT USAGE ON SCHEMA techradar TO tr_bot;
ALTER ROLE tr_bot SET search_path = techradar;
EOSQL
docker compose run --rm migrate
```
