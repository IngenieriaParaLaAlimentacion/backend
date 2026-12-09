# Authentication and Authorization

## Overview

Authentication is handled with custom JWT tokens. There are no external auth providers.

Authorization has two levels:
1. **Role-based**: what actions a user can perform globally.
2. **Per-establishment**: which establishments a user can access. Resolved at request time by querying the DB — not encoded in the token.

---

## Authentication

### Login flow

1. Client sends credentials via login or registration.
2. Backend verifies the password against the hashed value in `user_passwords`.
3. On success, the backend issues two tokens:
   - **Access token**: short-lived JWT, used on every request.
   - **Refresh token**: long-lived, stored hashed in `user_tokens`, bound to a `device_id`.
4. Both tokens are returned to the client.

### Access token

- Format: JWT, signed with `JWT_SECRET_FIELD_WORKER`, `JWT_SECRET_ADMIN` or `JWT_SECRET_ANALYST`, depending on the role. `superadmin` uses the admin secret.
- Payload contains: `user_id`, `role`.
- Short-lived: 15 minutes (`ACCESS_TOKEN_EXPIRE_MINUTES`).
- Sent by the client in the `Authorization: Bearer <token>` header.
- Not stored in the DB. Every request verifies the signature and then reads the user's status
  from the DB, so a blocked user is rejected at once (see [Blocking users](#blocking-users)).

### Refresh token

- Long-lived: 7 days (`REFRESH_TOKEN_EXPIRE_DAYS`).
- Stored **hashed** in the `user_tokens` table — the raw token is never persisted.
- Bound to a `device_id` so sessions can be managed per device.
- Can be revoked individually (sets `revoked = true`).
- The `role` is snapshotted at issue time and stored in `user_tokens` for audit purposes.

### Token refresh flow

1. The client sends the refresh token and device ID. It may include
   `report_user_blocked: true` to receive the account-block response.
2. The backend matches the hash and device ID, locks the user row, then rechecks the
   credential. Login, refresh, block and unblock share the user row lock.
3. If the credential is active and unexpired and the account can refresh, the backend
   rotates the refresh token and issues a new access token. For an opted-in request
   with an unexpired credential revoked by the current block, it returns
   `403 /errors/user-blocked`. Other rejected refresh attempts return
   `401 /errors/auth/invalid-refresh-token`.

---

## Rate limiting

The public authentication endpoints are rate limited per origin (IP) and, where the request
carries an email, per account. Every request counts against a limit, successful or not. Decision
and alternatives: [ADR-0019](adr/0019-auth-rate-limiting.md).

| Endpoint | Per email | Per IP |
|---|---|---|
| `POST /auth/login` | `RATE_LIMIT_LOGIN_EMAIL` | `RATE_LIMIT_LOGIN_IP` |
| `POST /auth/password-recovery/request` | `RATE_LIMIT_MAIL_SENDING_EMAIL` (shared) | `RATE_LIMIT_MAIL_SENDING_IP` |
| `POST /auth/verify-email/resend` | `RATE_LIMIT_MAIL_SENDING_EMAIL` (shared) | `RATE_LIMIT_MAIL_SENDING_IP` |
| `POST /auth/register/field-worker` | — | `RATE_LIMIT_REGISTER_IP` |
| `POST /auth/refresh` | — | `RATE_LIMIT_TOKEN_IP` |
| `POST /auth/password-recovery/confirm` | — | `RATE_LIMIT_TOKEN_IP` |
| `POST /auth/verify-email/confirm` | — | `RATE_LIMIT_TOKEN_IP` |
| `POST /auth/invite/accept` | — | `RATE_LIMIT_TOKEN_IP` |

- Each endpoint has its own counters. The only shared one is the per-email counter of password
  recovery and email verification resend, since both send mail to the same person.
- Limits are written `<count>/<period>` (`5/minute`, `3/hour`) and read from `settings` on every
  request. A value that is not written that way stops the backend at startup. Defaults are in
  `app/config/settings.py` and `.env.example`.
- The email is lowercased and trimmed before counting. IPv4 addresses count individually and IPv6
  addresses by their /64 network.
- The address a request is counted against comes from the first of these that applies:
  1. A request forwarded by the backoffice that carries `X-Internal-Token` equal to
     `INTERNAL_SERVICE_TOKEN` is counted against the user address in `X-Client-IP`. Without a
     matching token the header is ignored, so a public caller cannot choose its counter. If the
     token matches but the address is missing or is not an IP address, a warning is logged and the
     request goes to the next rule. With `INTERNAL_SERVICE_TOKEN` unset this rule is skipped.
  2. Any other request is counted against the header named by `RATE_LIMIT_CLIENT_IP_HEADER`
     (`X-Real-IP`, set by the Railway edge proxy). When it is missing or is not an IP address, the
     socket address is used and a warning is logged.
- Requests that fail validation still count against the per-IP limit but never reach the per-email
  one. `POST /auth/verify-email/resend` counts per email whether or not the account exists, so the
  limit does not reveal which emails are registered.
- Going over a limit returns `429` with `Retry-After`; see [Rate limit responses](api.md#rate-limit-responses).

### Counter storage

Counters live in Redis (`RATE_LIMIT_REDIS_URL`), so they survive restarts and agree across
instances. Locally, `docker compose up redis` starts one. On Railway, add a Redis service and set
`RATE_LIMIT_REDIS_URL` on the backend to its connection URL.

If Redis becomes unreachable the backend keeps limiting with in-memory counters and logs
`rate_limit.storage_unreachable`. It checks for Redis again after 1 s, then at doubling intervals up
to 30 s, and returns to it on its own, logging `rate_limit.storage_recovered`. The memory counters
are exact while the backend is a single instance; with several instances the effective limit would
be multiplied by their number. What was counted in memory is not carried over to Redis when it
returns, and it is lost if the backend restarts during the outage.

The Redis connections are closed when the backend shuts down.

### Adding a limited endpoint

Add the limits to the route's `dependencies`, per-IP first so it is checked first:
`limit_by_ip("<setting>", scope="<scope>")` and, for an endpoint that carries an email,
`limit_by_email(<RequestModel>, "<setting>", scope="<scope>")`. The route's body parameter must be
named `data`. Declare `**RATE_LIMITED_RESPONSES` (from `app/api/v1/params.py`) in `responses`. See
`app/api/v1/auth.py`.

---

## Roles

| Role | Description                                                                |
|---|----------------------------------------------------------------------------|
| `superadmin` | Same as `admin`, and can also change the role of admins and turn AI off for the whole platform. Never assignable through the API. |
| `admin` | Full access to all data and all establishments. Can manage users.          |
| `analyst` | Can view data across all establishments, including dashboards and reports. |
| `field_worker` | Can only load and view data for their assigned establishments.             |

Role is stored in the `users` table and included in the access token payload. A token
refresh reissues the access token with the role snapshotted in `user_tokens`, so a role
only changes for a session through a new login.

### Changing a user's role

`PATCH /api/v1/admin/users/{user_id}/role` (contract in the Swagger UI, `/docs`). The rule lives in
`AdminService` (`_MANAGEABLE_ROLES`):

| Actor | May change users with role | To |
|---|---|---|
| `admin` | `field_worker`, `analyst` | `field_worker`, `analyst`, `admin` |
| `superadmin` | `field_worker`, `analyst`, `admin` | `field_worker`, `analyst`, `admin` |

- Nobody may change a `superadmin` or their own role.
- Only `active` users can change role: a pending invitation's link depends on the role.
- The change revokes all of the user's refresh tokens in the same transaction, forcing a
  new login. The access token already issued keeps the old role until it expires
  (≤ 15 min); this window is accepted.
- The user gets an email with the old and the new role.
- Requesting the role the user already has is a no-op: `200`, no email, sessions kept.

### Blocking users

A block cuts a user off from the whole platform and is reversible: the user keeps their data and
their establishment memberships. It is unrelated to removing a user from an establishment.
Decision and alternatives: [ADR-0029](adr/0029-blocked-user-cutoff.md).

The rule lives in `AdminService` and uses the same role table as the role change
(`_MANAGEABLE_ROLES`):

| Actor | May block and unblock users with role |
|---|---|
| `admin` | `field_worker`, `analyst` |
| `superadmin` | `field_worker`, `analyst`, `admin` |

- Nobody may block a `superadmin` or themselves.
- Only `active` users can be blocked, and unblocking always returns them to `active`.
- Blocking an already blocked user, or unblocking one who is not blocked, changes nothing and
  returns `200`.
- Blocking revokes all of the user's refresh tokens in the same transaction and
  marks the ones that were still unexpired and unrevoked. Unblocking clears these
  markers and leaves the tokens revoked.
- No email or push is sent about the block. While blocked, the user receives no push
  notifications.

#### Effects

- **Login** is rejected with `403`, error type `user-blocked`, only after the password is
  verified, so a wrong password still gets `invalid-credentials`.
- **Open sessions** with a valid access token receive the same `403 user-blocked`
  when `_get_authenticated_actor` sees the committed block through
  `check_user_not_blocked` (`app/services/access.py`). Requests already authorized can
  finish. This also applies to endpoints that accept an optional token.
- **Refresh** can report the block after access token expiry if the client proves
  possession of an unexpired, device-bound credential revoked by the current block.
  Clients that omit the opt-in continue to receive generic `401` on refresh failure.
- A user with no row in `users` is not rejected by this check.

The backend assumes a single instance; see the ADR for what changes if that stops being true.

### Platform administration

Admins can turn the AI features (receipt photo proposal, recipe proposals and the
monthly nutrition report summary) off without a redeploy. The switches live in the
database, so a change applies to the next request.

| Switch | Endpoint | Who |
|---|---|---|
| Whole platform (`platform_settings.ai_enabled`) | `PUT /api/v1/admin/ai` | `superadmin` |
| One establishment (`establishments.ai_enabled`) | `PUT /api/v1/admin/establishments/{id}/ai` | `admin`, `superadmin` |

`GET /api/v1/admin/ai` returns both, for `admin` and `superadmin`. AI runs only when both
switches are on. Services that call the LLM check them through `check_ai_enabled`
(`app/services/access.py`), after the establishment access check, and with AI off never
call OpenRouter:

- Receipt photo proposals answer `200` with no lines and a message to enter the intake by
  hand, as when the LLM fails.
- Nutrition reports are still calculated and saved, with `summary_status` `unavailable`.
  The summary is written on the next request once AI is back on. Saved reports, their
  PDFs and months without intakes work as usual.
- Recipe proposals answer `403`, error type `ai/disabled`, with `scope` set to `global`
  or `establishment`.

Manual intakes, and confirming an intake with its photo, do not use AI and are unaffected.

Admins and superadmins can also follow what the AI costs:

- `GET /api/v1/admin/ai/usage`: calls, tokens and cost (USD, as OpenRouter reports it)
  over a period, which defaults to the current month, in total and broken down by
  feature and by establishment. It can be filtered by establishment and feature. Every
  completed OpenRouter response that reports usage is recorded in `ai_usage_records`,
  apart from the request's own transaction, including answers that could not be used.
  Attempts that failed and were retried, and responses cut by the completion deadline,
  are not recorded, so the key's spending can be higher. Who made the call is not
  recorded.
- `GET /api/v1/admin/ai/key`: what the OpenRouter key has spent, asked of OpenRouter on
  each request. Nothing is stored. It answers `503 ai/unavailable` when
  the key is not configured or OpenRouter does not answer.

Admins and superadmins can also manage the receipt photos in the R2 bucket. The bucket is
the source of truth: sizes and upload dates come from listing it, so photos whose intake
was never saved are counted and cleaned too.

- `GET /api/v1/admin/storage`: photos and bytes, in total and per establishment, against
  `STORAGE_LIMIT_BYTES` (10 GB by default).
- `GET /api/v1/admin/storage/cleanup-preview`: what a cleanup with the same filter
  (`uploaded_before`, `establishment_id`) would delete. Nothing is deleted.
- `POST /api/v1/admin/storage/cleanup`: deletes the photos the filter covers and keeps
  their intakes with `photo_key = null`. Deleting every photo takes `{"all": true}`; a
  body with neither a filter nor `all`, with both, or with an unknown field answers
  `422` and deletes nothing. Photos
  uploaded in the last 15 minutes are never deleted (nor counted by the preview): their
  intake may still be being saved. Photos are detached from their intakes and committed
  before they are deleted, so a failed delete leaves files that the next cleanup removes,
  never intakes pointing at a missing file.

All three answer `503 storage/unavailable` when the bucket cannot be reached.

Admins and superadmins can also follow email delivery:

- `GET /api/v1/admin/mail`: never contacts the mail server.
  - `enabled`: whether `SMTP_ENABLED` is on. When it is off, nothing is sent.
  - `last_delivery`: when an email was last sent and when one last failed, with its
    `error_type`. Every delivery through `_send_email` (`app/services/email_service.py`)
    updates `platform_settings` through `EmailDeliveryRecorder` (`app/db/recorders.py`),
    in a transaction of its own bounded to 5 seconds, so a failure is kept even when the
    request rolls back, and a busy connection pool delays the request only briefly.
    Neither the number of emails nor their recipients are stored.
- `POST /api/v1/admin/mail/check`: connects and logs in to the mail server with the
  delivery settings, without sending anything, and reports `reachable`, `checked_at` and
  `error_type`. A server that does not answer is reported in the body, not as an error,
  and the check can take up to 10 seconds. With `SMTP_ENABLED` off it answers
  `409 mail/disabled` without contacting the server. It runs only on demand, so loading
  the admin panel never logs in to the mail provider.

`error_type` is one of `authentication`, `timeout`, `rejected` (sender, recipient or
message refused), `connection` and `other`.

---

## Per-establishment authorization

Establishment access is **not encoded in the JWT**. It is resolved at the endpoint level on every request by querying the `user_establishments` table.

This means:
- Permissions can be updated without invalidating active sessions.
- One shared service helper, `app/services/access.py::check_establishment_access`, owns the check — **never re-implement the rule inline**.

### How it works

There is **no middleware**. A service that touches establishment-scoped data calls
`check_establishment_access(uow, actor, establishment_id)` explicitly:

1. The route's auth dependency validates the JWT and builds a `UserActor` from `user_id` and `role`.
2. The service passes that actor and the establishment id to `check_establishment_access`.
3. `admin` and `analyst` return immediately — only `field_worker` is establishment-scoped.
4. For a field worker, the helper queries `user_establishments` and requires an `APPROVED` relation.
5. Otherwise it raises `EstablishmentAccessDeniedError`, which surfaces as `403 Forbidden`.

Field work that only field workers get by role — today, submitting and editing survey
responses — also lets in an analyst who is linked like a field worker. It goes through
`check_field_work_access(uow, actor, establishment_id)` in the same module:

1. Every role except `analyst` returns immediately.
2. An analyst needs an `APPROVED` relation to `establishment_id`, or to any establishment
   when the work names none (subject or anonymous surveys).
3. Otherwise it raises `EstablishmentAccessDeniedError` (`403`).

Endpoints that are already caller-scoped by construction — such as `GET /api/v1/users/me/activity`,
which only ever returns rows the caller produced — need no establishment check at all.

### Linking to an establishment

Any role can hold `user_establishments` rows. How a row is created depends on the role:

| Role | Link | Unlink |
|---|---|---|
| `field_worker`, `analyst` | `POST /users/me/establishments` opens a `PENDING` request for an admin to review | `PATCH /users/me/establishments/withdraw` sets the row to `WITHDRAWN` |
| `admin`, `superadmin` | `POST /users/me/establishments/subscriptions` creates the rows as `APPROVED`, with no review | `DELETE /users/me/establishments/subscriptions?establishment_ids=...` deletes the rows |

Admins are rejected on the request and withdraw endpoints (`403`), and only admins can use the subscription endpoints.
`GET /users/me` and `GET /users/me/establishments` list the caller's rows for every role.
