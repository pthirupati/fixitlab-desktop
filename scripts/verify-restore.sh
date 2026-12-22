#!/usr/bin/env bash
# Restore verification: prove a Postgres backup can be restored and is intact.
#
# Everything runs in containers THIS SCRIPT STARTS (unique names, removed on exit).
# It never touches fixitlab_db or any other pre-existing container, and it never
# talks to production.
#
# Modes
#   (default) drill   source container -> real Django migrations -> seeded known
#                     data -> pg_dump|gzip (same shape as ci-pg-backup-cron.sh) ->
#                     restore into a SECOND fresh container -> compare source vs
#                     restored: row counts, completion-event checksum, ledger
#                     checksum, FK orphan scan, unique-key scan.
#   --dump FILE       restore an existing .sql.gz (e.g. a copy of last night's
#                     backup) into a fresh container and run the integrity checks
#                     (no source to compare against, so no count equality).
#
# Exit 0 only when every check passes.
#
# Usage:  scripts/verify-restore.sh [--dump /path/fixitlab-....sql.gz]
# Needs:  docker, python3, gzip, openssl, backend/.venv (drill mode only)
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
IMAGE="${PG_IMAGE:-postgres:16}"
PY="${PY:-$ROOT/backend/.venv/bin/python}"
RUN_ID="$$-$(openssl rand -hex 3)"
SRC="fl-verify-src-$RUN_ID"
DST="fl-verify-dst-$RUN_ID"
PGPW="$(openssl rand -hex 12)"
DB="fixitlab_verify"
MODE="drill"; DUMP_IN=""
WORK="$(mktemp -d)"
STARTED=()

while [ $# -gt 0 ]; do
  case "$1" in
    --dump) MODE="dump"; DUMP_IN="${2:?--dump needs a file}"; shift 2;;
    -h|--help) sed -n '2,22p' "$0"; exit 0;;
    *) echo "unknown arg $1" >&2; exit 2;;
  esac
done

cleanup() {
  for c in "${STARTED[@]:-}"; do [ -n "$c" ] && docker rm -f "$c" >/dev/null 2>&1 || true; done
  rm -rf "$WORK"
}
trap cleanup EXIT

now() { python3 -c 'import time;print(time.time())'; }
elapsed() { python3 -c "import sys;print(round(float(sys.argv[2])-float(sys.argv[1]),1))" "$1" "$2"; }

start_pg() {  # $1 name
  docker run -d --name "$1" -e POSTGRES_PASSWORD="$PGPW" -e POSTGRES_DB="$DB" \
    -p 127.0.0.1::5432 "$IMAGE" >/dev/null
  STARTED+=("$1")
  for _ in $(seq 1 60); do
    docker exec "$1" pg_isready -U postgres -d "$DB" >/dev/null 2>&1 && break; sleep 1
  done
  # the image restarts once after init; wait for a stable connection
  sleep 2
  docker exec "$1" pg_isready -U postgres -d "$DB" >/dev/null
}
port_of() { docker port "$1" 5432/tcp | head -1 | sed 's/.*://'; }
psqlc() { docker exec "$1" psql -v ON_ERROR_STOP=1 -X -At -U postgres -d "$DB" "${@:2}"; }

# Critical tables (skipped individually if the dump predates them).
TABLES="auth_user billing_paymenttransaction billing_technologysubscription billing_subscription billing_processedwebhookevent labs_labsession progress_userscenarioprogress progress_userachievement question_bank_bookmark account_data_labcompletionevent account_data_usernote account_data_userpreference account_data_bookmarktombstone audit_auditlog"

snapshot() {  # $1 container -> "table|count" lines + checksums
  for t in $TABLES; do
    if [ "$(psqlc "$1" -c "select to_regclass('public.$t') is not null")" = "t" ]; then
      echo "$t|$(psqlc "$1" -c "select count(*) from $t")"
    fi
  done
  echo "constraints_by_type|$(psqlc "$1" -c "select string_agg(contype::text||'='||c, ',' order by contype) from (select contype, count(*) c from pg_constraint where connamespace='public'::regnamespace group by contype) x")"
  if [ "$(psqlc "$1" -c "select to_regclass('public.account_data_labcompletionevent') is not null")" = "t" ]; then
    echo "checksum_completions|$(psqlc "$1" -c "select coalesce(md5(string_agg(session_id::text||'/'||user_id||'/'||scenario_slug||'/'||score||'/'||completed_at::text, ',' order by id)),'empty') from account_data_labcompletionevent")"
  fi
  if [ "$(psqlc "$1" -c "select to_regclass('public.billing_paymenttransaction') is not null")" = "t" ]; then
    echo "checksum_ledger|$(psqlc "$1" -c "select coalesce(md5(string_agg(id::text||'/'||user_id||'/'||amount||'/'||status||'/'||idempotency_key, ',' order by id)),'empty') from billing_paymenttransaction")"
  fi
}

integrity() {  # $1 container -> prints problems, returns count
  local bad=0 n
  # 1. FK orphans, generated from the catalog (single-column FKs), plus validity.
  local sql
  sql="$(psqlc "$1" -c "
    select format('select %L, count(*) from %I.%I c where c.%I is not null and not exists (select 1 from %I.%I p where p.%I = c.%I)',
      con.conname, n.nspname, cl.relname, ca.attname, fn.nspname, fcl.relname, fa.attname, ca.attname)
    from pg_constraint con
    join pg_class cl on cl.oid=con.conrelid join pg_namespace n on n.oid=cl.relnamespace
    join pg_class fcl on fcl.oid=con.confrelid join pg_namespace fn on fn.oid=fcl.relnamespace
    join pg_attribute ca on ca.attrelid=con.conrelid and ca.attnum=con.conkey[1]
    join pg_attribute fa on fa.attrelid=con.confrelid and fa.attnum=con.confkey[1]
    where con.contype='f' and array_length(con.conkey,1)=1 and n.nspname='public'")"
  local fk_count=0 orphans=0
  while IFS= read -r q; do
    [ -z "$q" ] && continue
    fk_count=$((fk_count+1))
    r="$(psqlc "$1" -c "$q")"; cnt="${r##*|}"
    if [ "$cnt" != "0" ]; then echo "  ORPHANS: $r"; orphans=$((orphans+1)); fi
  done <<< "$sql"
  echo "  fk constraints scanned: $fk_count, with orphans: $orphans"
  # A scan can only check FKs that exist: a dump that lost its constraints would scan
  # clean. Drill mode catches that by diffing constraint counts against the source;
  # --dump mode has no source, so it enforces a floor (override MIN_FKS; the
  # schema had 164 FKs on 2026-10-26, so 140 tolerates schema churn but not a
  # dump that lost ~15% of its constraints).
  if [ "$fk_count" -lt "${MIN_FKS:-140}" ]; then
    echo "  only $fk_count FK constraints (< MIN_FKS=${MIN_FKS:-140}): constraints missing or empty restore"; bad=$((bad+1))
  fi
  bad=$((bad+orphans))
  n="$(psqlc "$1" -c "select count(*) from pg_constraint where not convalidated")"
  echo "  unvalidated constraints: $n"; bad=$((bad+n))
  # 2. completion events: session_id unique, no duplicates
  if [ "$(psqlc "$1" -c "select to_regclass('public.account_data_labcompletionevent') is not null")" = "t" ]; then
    n="$(psqlc "$1" -c "select count(*)-count(distinct session_id) from account_data_labcompletionevent")"
    echo "  duplicate completion session_ids: $n"; bad=$((bad+n))
  fi
  # 3. ledger rows must keep their idempotency key
  if [ "$(psqlc "$1" -c "select to_regclass('public.billing_paymenttransaction') is not null")" = "t" ]; then
    n="$(psqlc "$1" -c "select count(*) from billing_paymenttransaction where coalesce(idempotency_key,'')=''")"
    echo "  ledger rows without idempotency key: $n"; bad=$((bad+n))
  fi
  return "$bad"
}

restore_into() {  # $1 container, $2 dump
  local t0 t1
  t0="$(now)"
  gzip -dc "$2" | docker exec -i "$1" psql -v ON_ERROR_STOP=1 -X -q -U postgres -d "$DB" >/dev/null
  t1="$(now)"
  RESTORE_SECS="$(elapsed "$t0" "$t1")"
}

FAIL=0
echo "[verify] mode=$MODE image=$IMAGE run=$RUN_ID"
if [ "$MODE" = "drill" ]; then
  start_pg "$SRC"
  P="$(port_of "$SRC")"
  echo "[verify] migrating + seeding source container $SRC (127.0.0.1:$P)"
  ( cd "$ROOT/backend" && GITHUB_ACTIONS=true DJANGO_SETTINGS_MODULE=config.test_settings \
      DATABASE_URL="postgres://postgres:$PGPW@127.0.0.1:$P/$DB" \
      "$PY" manage.py migrate --noinput >"$WORK/migrate.log" 2>&1 ) || { tail -20 "$WORK/migrate.log"; exit 1; }
  ( cd "$ROOT/backend" && GITHUB_ACTIONS=true DJANGO_SETTINGS_MODULE=config.test_settings \
      DATABASE_URL="postgres://postgres:$PGPW@127.0.0.1:$P/$DB" \
      "$PY" manage.py shell < "$ROOT/scripts/restore_verify_seed.py" 2>&1 | tail -3 ) | grep -q SEED_OK \
      || { echo "[verify] seeding failed"; exit 1; }
  snapshot "$SRC" > "$WORK/src.snap"
  if grep -q '|$' "$WORK/src.snap"; then echo "[verify] FAIL source snapshot has empty values"; exit 1; fi
  DUMP="$WORK/fixitlab-$DB.sql.gz"
  docker exec "$SRC" pg_dump -U postgres "$DB" | gzip > "$DUMP"     # same shape as the nightly job
  gzip -t "$DUMP"
  [ -z "${KEEP_DUMP:-}" ] || cp "$DUMP" "$KEEP_DUMP"
  echo "[verify] dump: $(wc -c < "$DUMP") bytes gz, $(gzip -dc "$DUMP" | wc -c) bytes raw"
else
  [ -f "$DUMP_IN" ] || { echo "no such dump: $DUMP_IN" >&2; exit 2; }
  gzip -t "$DUMP_IN"
  DUMP="$DUMP_IN"
fi

start_pg "$DST"
restore_into "$DST" "$DUMP"
echo "[verify] restored into fresh container $DST in ${RESTORE_SECS}s"
snapshot "$DST" > "$WORK/dst.snap"
echo "[verify] restored snapshot:"; sed 's/^/  /' "$WORK/dst.snap"
# A query that errored inside snapshot() yields an empty value; never let that pass.
if grep -q '|$' "$WORK/dst.snap"; then echo "[verify] FAIL snapshot has empty values (a check errored)"; FAIL=1; fi
[ "$(grep -c '|' "$WORK/dst.snap")" -ge 5 ] || { echo "[verify] FAIL snapshot nearly empty"; FAIL=1; }

if [ "$MODE" = "drill" ]; then
  if diff -u "$WORK/src.snap" "$WORK/dst.snap" >"$WORK/diff.txt"; then
    echo "[verify] PASS source == restored (counts and checksums identical)"
  else
    echo "[verify] FAIL source and restored differ:"; cat "$WORK/diff.txt"; FAIL=1
  fi
  # the seed must actually have produced rows, else equality proves nothing
  grep -q '^account_data_labcompletionevent|[1-9]' "$WORK/dst.snap" || { echo "[verify] FAIL no completion events in restored data"; FAIL=1; }
fi
echo "[verify] integrity checks on restored database:"
integrity "$DST" || FAIL=1
if [ "$FAIL" = "0" ]; then echo "[verify] RESULT: PASS"; else echo "[verify] RESULT: FAIL"; fi
exit "$FAIL"
