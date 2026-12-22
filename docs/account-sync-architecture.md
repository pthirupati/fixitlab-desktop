# Account durability architecture (web app)

Status: implemented 2026-10 (app `apps.account_data`, webhook hardening in `apps.billing`). Tests: `backend/tests/test_account_durability.py`, `backend/tests/test_billing_webhook_ordering.py`.
Scope: the **website is the single client**. A browser tab, a second browser or a
second computer is a *session*. Nothing a user owns may live only in browser storage.
Future clients: see the last section; nothing here depends on them.

## 1. Principle

The backend database is the source of truth for everything the user would be upset
to lose. Browser storage (`localStorage`, IndexedDB, cookies) is a cache and a
draft buffer only. Logout, closing the browser, clearing site data, switching
browser or device must lose nothing. Labs are **server-side simulations whose
completion is decided by the server** (`apps/labs/completion.py:
finalize_validated_session`, called only from validators after the grader passed),
so there is no client-reported completion to reconcile. The browser cannot claim a
completion; it can only ask the server to validate.

## 2. Data classes

| Class | Data | Source of truth (model) | Write path | Conflict policy |
|---|---|---|---|---|
| A account-critical | identity, email, password hash, MFA | `auth.User`, `accounts.Profile`, `accounts.mfa_models` | auth views | single writer (user), password change revokes all sessions |
| A | subscriptions / entitlements | `billing.TechnologySubscription`, `billing.Subscription`, `interviews.InterviewEntitlement`, `billing.PaymentTransaction` | **only** verified gateway webhooks / verified-return fulfilment / admin refund | server-authoritative, never client-writable |
| A | lab completions | `account_data.LabCompletionEvent` (append-only) + `labs.LabSession` | `finalize_validated_session` only | append-only, unique per session, never overwritten |
| A | scores, best time, attempts, achievements | `progress.UserScenarioProgress`, `progress.UserAchievement` | server (monotonic: best score only rises, `completed` never reset) | derived, recomputed server-side |
| A | audit trail | `audit.AuditLog` | server | append-only |
| B user work | notes | `account_data.UserNote` | `/api/account/notes/` | versioned, `If-Match`, 409 + server copy, fork-on-conflict |
| B | bookmarks | `question_bank.Bookmark` + `account_data.BookmarkTombstone` | `/api/account/bookmarks/<slug>/` and legacy toggle | set-union with tombstones |
| B | preferences (UI) | `account_data.UserPreference` | `/api/account/preferences/` | per-key last-writer-wins with server version |
| B | coding-IDE draft | `labs.LabSession.simulation_snapshot['ide_draft']` (existing `IdeDraftView`) | existing | last-writer-wins per session (documented limitation, see 8) |
| B | tutorial progress, certificates, interview history | `tutorials.TutorialProgress`, `certifications.*`, `interviews.*` | existing | existing (server-side) |
| C re-creatable | running lab state, terminal scrollback, caches, leaderboard cache | `LabSession.simulation_snapshot`, redis | server | reset freely; a lab reset never touches A or B |

Lab reset / restart / stop only mutate execution state of a `LabSession`
(`container_id`, `status`, snapshot). `LabCompletionEvent`, `UserScenarioProgress`
and achievements are not touched (tested).

## 3. API contract

All endpoints require authentication (cookie or `Authorization: Bearer`) and are
strictly scoped to `request.user`. Another user's object always yields **404**
(never 403, so existence does not leak). Errors: JSON `{"error": "<message>", "code": "<machine_code>"}`.
Cookie-authenticated unsafe requests need the `X-Requested-With` header (existing CSRF control).

### 3.1 Sessions (browser sessions)
Each login creates a session id (`sid`, 32 hex) carried as a claim in the refresh
and access token and preserved across refresh rotation.

* `GET /api/account/sessions/` -> `200 {"sessions":[{"sid","created_at","last_refreshed_at","current":bool}]}`
  (derived from non-blacklisted, unexpired refresh tokens; sessions started before
  this release have no `sid` and are listed with `"sid": null, "legacy": true` -
  they are revoked by `revoke-others` when the caller's own session has a `sid`).
* `DELETE /api/account/sessions/<sid>/` -> `204`. Blacklists every refresh token of
  that session and marks the sid revoked (cached for 16 min so already-issued access
  tokens are refused too). Other sessions and **all data are untouched**.
  Unknown sid -> `404 session_not_found`.
* `POST /api/account/sessions/revoke-others/` -> `200 {"revoked": n}` keeps the current session.

### 3.2 Notes (versioned documents)
Note: `{"id": uuid, "scenario_slug": str|"", "title": str<=200, "body": str<=65536 bytes, "version": int, "created_at", "updated_at", "deleted": bool}`.
Response header `ETag: "<version>"`.

* `GET /api/account/notes/?scenario=<slug>&include_deleted=1` -> `200 {"notes":[...]}`
* `GET /api/account/notes/<uuid>/` -> note or 404
* `PUT /api/account/notes/<uuid>/` body `{title, body, scenario_slug?, mutation_id?}`
  * create: id chosen by client (idempotent create), header `If-None-Match: *` or no `If-Match` and note does not exist -> `201`.
  * update: **`If-Match: "<version>"` required** -> `428 precondition_required` if missing.
  * stale `If-Match` -> `409 version_conflict {"server": <note>}`; the stored note is **not** modified.
  * `?on_conflict=fork` on a stale PUT -> `201` creating a second note (new uuid, title suffixed `(conflict copy)`) containing the submitted text; the server note is left intact. Response `{"forked_from": id, "note": <fork>}`.
  * retry safety: a PUT repeating the `mutation_id` last applied to the note returns `200` with the current note and does not bump the version.
  * body too large -> `413 payload_too_large`; invalid -> `400 validation_error`.
  * PUT to a deleted note with a stale version -> 409; with the current (tombstone) version -> resurrects it (`version+1`).
* `DELETE /api/account/notes/<uuid>/` with `If-Match` -> `204`, soft-delete (tombstone, version+1). Already deleted -> `204`. Stale -> `409`.
* Per-user cap: 2000 live notes (`409 note_limit_reached`).
* Merge guidance: on 409 the caller has {base, local, server}; a 3-way merge is a client decision, then resubmit with the server version. When in doubt, use fork.

### 3.3 Bookmarks
* `GET /api/account/bookmarks/` -> `{"bookmarks":[{"scenario_slug","added_at"}],"tombstones":[{"scenario_slug","removed_at"}]}`
* `PUT /api/account/bookmarks/<scenario_slug>/` body `{"client_ts": iso8601?}` -> `200 {"bookmarked": true}`. Idempotent. If a tombstone newer than `client_ts` exists, the add is stale and loses (`200 {"bookmarked": false, "stale": true}`); otherwise it clears the tombstone. `client_ts` is clamped to [now-30d, now].
* `DELETE /api/account/bookmarks/<scenario_slug>/` -> `200 {"bookmarked": false}`. Idempotent; writes a tombstone.
* Legacy `POST /api/bookmarks/` (toggle) keeps working and now also maintains tombstones. Toggle is not retry-safe; new code must use PUT/DELETE.

### 3.4 Preferences
* `GET /api/account/preferences/` -> `{"preferences": {key: {"value": any, "version": int, "updated_at"}}}`
* `PUT /api/account/preferences/` body `{"preferences": {key: {"value": any, "base_version": int?}}}` -> per-key last-writer-wins; the response lists `applied` versions and `superseded: [keys]` where `base_version` was stale (the write still applies). Key regex `^[a-z0-9_.-]{1,64}$`, value JSON <= 4 KB, <= 200 keys per user, <= 50 per request (`400 validation_error`, `413`).
* `DELETE /api/account/preferences/<key>/` -> `204`.

### 3.5 History / completions / progress
* `GET /api/account/completions/?after=<event_id>&limit<=500` -> `{"events":[{"id","session_id","scenario_slug","score","hints_used","completed_at"}],"next_after": id|null}` ordered by id ascending. Read-only; no write endpoint exists (POST/PUT/DELETE -> 405).
* `GET /api/account/summary/` -> derived `{"completed_scenarios": n, "total_attempts", "best_scores": {slug: score}, "achievements":[...], "completions_total": n}`.
  Computed from server tables on each call.

### 3.6 Entitlements
* `GET /api/account/entitlements/` -> `{"as_of", "plan": "free|pro|...", "complimentary": bool, "technologies":[{"technology_slug","expires_at","cancelled","in_grace"}], "interview": {"plan","active","period_end"}|null}`.
  Server-verified at request time; never cached by a CDN (`Cache-Control: no-store`). Two browsers calling it see the same answer.

### 3.7 Security log
* `GET /api/account/security-log/` -> the caller's own critical audit events (logins excluded to keep it small): `session_revoked`, `export`, `password_changed`, `account_delete_requested`, `entitlement_changed`, `refund_applied`.

### 3.8 Existing endpoints (unchanged contract)
`/api/auth/*` (register, verify OTP, login, logout, refresh, forgot/reset password, change password),
`GET /api/auth/account/export/` (export_version 2 adds notes, bookmarks, preferences, completions, progress, achievements),
`POST /api/auth/account/delete/` (see 6).

## 4. Idempotency keys

| Operation | Key | Behaviour on repeat |
|---|---|---|
| payment webhook | provider event id (`X-Razorpay-Event-Id` / Stripe `evt_`) in `ProcessedWebhookEvent` (unique) | no-op `{"status":"duplicate"}` |
| fulfilment | `PaymentTransaction.status` row lock | no second activation |
| refund | refund id in `gateway_response['refunds']` | counted once |
| completion | `LabCompletionEvent.session_id` unique | `get_or_create` |
| note create/update | note uuid + `mutation_id` | same result |
| bookmark add/remove | `(user, scenario)` | same result |
| session revoke | sid | `204` / `404` |

## 5. Subscription authority and webhook ordering

Entitlement changes come **only** from (a) signature-verified gateway webhooks,
(b) the server-side verify-after-checkout path that re-fetches the payment from the
gateway, (c) admin refund. No browser-writable field grants access.

Rules implemented in `apps/billing/payment_controller.py`:
* The event row and the state change commit atomically. If processing raises, the
  exception is **re-raised**, the row rolls back, the endpoint returns 5xx and the
  gateway retries. (Previously the handler swallowed errors, the dedupe row was
  committed, and a paid customer could be left without access forever.)
* Replay window: an event with a durable id may be up to 24 h old (gateway redelivery keeps the original `created_at`; the old flat 5-minute limit dropped every retry of a failed event). Replays are stopped by `ProcessedWebhookEvent`. Events with no id keep the 5-minute limit.
* `payment.captured` after `refunded`/`success` never re-activates (terminal states win).
* `payment.failed` never overrides `success`/`refunded` (pre-existing).
* `refund.processed` adds the refund once (by refund id) and on full refund revokes the entitlement through the same `_revoke_entitlement_for_transaction` as the admin action. A refund for a payment we have not recorded yet (arrived before `payment.captured`) returns 5xx so the gateway redelivers later.
* Stripe legacy `customer.subscription.updated` carries the event `created` time; an event older than the last applied one is ignored (`Subscription.last_event_at`).
* Expiry is time based (`expires_at`), evaluated at read time - it needs no event and cannot be missed.
* Cancel is a user action that sets `cancelled_at`; access continues to `expires_at`.

## 6. Export, deletion, retention

* Export: `GET /api/auth/account/export/` returns everything user-scoped, no credentials. Rate limited.
* Deletion: `POST /api/auth/account/delete/` (typed confirmation + password). Cascades to user-owned rows. `PaymentTransaction.user` is `PROTECT`: before this change `user.delete()` raised `ProtectedError` (HTTP 500) for any user with payment history (proved by `LedgerDeletionConstraintTests`); the implementation now anonymises such users (below).
  Policy implemented: users with payment records are *anonymised* (personal fields blanked, account deactivated, credentials cleared, sessions revoked, user-owned content deleted) so the financial ledger required for tax/audit survives; users without payments are hard-deleted. The legal retention period for ledger rows is an **owner/legal decision** (not encoded).
  An `audit.AuditLog` row (user_id only, no email) is written first.
* Notes, bookmarks, preferences cascade with the user.

## 7. Backups and restore

See `docs/runbooks/backup-restore-verification.md` and `scripts/verify-restore.sh`
(restores a dump into a throwaway postgres container and checks critical tables).
RPO/RTO are stated there with measured numbers and honest caveats.

## 8. Known limitations

* Session list has no device name/IP (tokens carry none); `last_refreshed_at` is the proxy for activity.
* Revoked-sid enforcement for access tokens is cache backed (<= 15 min exposure after a Redis flush); refresh tokens are revoked durably in the DB.
* IDE drafts remain last-writer-wins per session.
* Stripe refund events are not handled (Razorpay is the live gateway); only legacy subscription-status ordering is hardened.
* Pre-release sessions have no `sid`.

## 9. Future clients

Another client (mobile, desktop) can use the same endpoints unchanged: sessions are
refresh-token based, and every write above is versioned or idempotent. A change
cursor, offline event outbox and client-version gating are deliberately **not**
built; add them when a second client exists.
