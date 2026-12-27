# Security Policy & Threat Model

## Supported Components

- **Backend:** FastAPI + SQLAlchemy (`backend/`)
- **Web Portals:** React + Vite (`web/`) for Recruiters, TPO Admins, and Super Admins
- **Mobile App:** Kotlin Android (`app/`) for Students (plus TPO/Super Admin views)
- **Offline / Storage Rules:** Firebase Firestore (`firestore.rules`) & Storage (`storage.rules`)

---

## Threat Model

### Trust Boundaries
1. **Unauthenticated public surface:** Health check, login, token refresh, student/recruiter registration, `GET /api/admin/universities`, and `GET /api/admin/departments?university_code=...` (for signup). Login and registration are rate-limited per IP.
2. **FastAPI Backend (Authoritative):** Enforces HS256 JWT authentication, database-backed token revocation (`revoked_tokens` JTI blacklist), RBAC, university/company ownership checks, and server-side eligibility evaluation.
3. **Clients (Web & Android):** Treated as untrusted; all authorization, academic integrity, and URL validation are enforced server-side, with client-side output sanitization as defense-in-depth.

### Roles & Access Matrix

| Role | Allowed Access | Explicitly Denied |
|---|---|---|
| **STUDENT** | View `APPROVED`/`ACTIVE` drives in own university; check eligibility; apply/withdraw own applications; view/edit own phone, `resume_url` (`http`/`https`), and skills; book/cancel interview slots for drives they applied to; read own university announcements. | Cannot view `PENDING_APPROVAL`/`REJECTED` drives, unverified companies, other students, or other universities' data; cannot modify `current_cgpa`, `active_backlogs`, or `is_verified`; cannot approve drives or companies. |
| **RECRUITER** | View/create drives only for their own `company_id` (requires `is_approved=true`, drives start as `PENDING_APPROVAL`); view/update applications, rounds, and interview slots only for their own company's drives; read student profiles only for students who applied to their company's drives. | Cannot access other companies' drives, applications, rounds, or slots; cannot read arbitrary students; cannot approve drives, companies, or recruiters; cannot access TPO stats. |
| **TPO_ADMIN** | Manage departments, students, academic records (`current_cgpa`, `active_backlogs`, `is_verified`), announcements, drive approvals (`APPROVED`/`REJECTED`), applications, rounds, slots, and analytics **scoped to their own `university_id`**. | Cannot read or modify another university's drives, students, applications, departments, or stats; cannot approve companies or recruiters globally; cannot create `TPO_ADMIN` or `SUPER_ADMIN` accounts. |
| **SUPER_ADMIN** | Global administrative access across universities, `TPO_ADMIN` account creation, company verification (`PUT /api/companies/{id}/verification`), and recruiter approval (`PUT /api/recruiters/{id}/approval`). | — |

### Key Security Controls
- **JWT & Session Lifecycle:** `SECRET_KEY` (>= 32 chars, non-default) is required at startup outside `ENVIRONMENT=test`. Access and refresh tokens carry unique `jti` claims and are persistently revoked in `revoked_tokens` on logout and refresh rotation.
- **Database Concurrency:** Interview slot booking uses `SELECT ... FOR UPDATE` plus an atomic compare-and-swap (`UPDATE ... WHERE booked_count < total_capacity AND is_cancelled = false`) and a unique `(slot_id, student_id)` constraint.
- **Input/Output Hardening:** `resume_url`, `website`, and `logo_url` reject non-`http`/`https` schemes on save (Pydantic) and on display (web & Android). Web CSV exports use RFC 4180 quoting and neutralize formula-injection prefixes (`=`, `+`, `-`, `@`, `\t`, `\r`).
- **Android Hardening:** Cleartext HTTP and debug demo credentials are restricted to debug builds; release builds enable R8 minification, `allowBackup="false"`, `EncryptedSharedPreferences`, and `SafeLog` (no HTTP/PII logs).
- **Firestore Rules:** Users cannot set or escalate their own `role` or `isVerified`; students cannot read/write other students' profiles or tamper with academic fields; recruiters cannot read `/students` or `/resumes` directly in Firestore.

---

## Known Gaps & Accepted Tradeoffs

1. **Web Token Storage (`localStorage`):** `access_token` and `refresh_token` are currently stored in `localStorage` in `web/src/api/client.ts` and `web/src/context/AuthContext.tsx` (accepted tradeoff for the current SPA architecture). Any XSS vulnerability could read tokens; mitigated by strict URL sanitization and React escaping, with migration to `HttpOnly` cookies recommended for future hardening.
2. **In-Memory Auth Rate Limiter:** `backend/app/core/rate_limit.py` uses an in-process sliding window (`AUTH_RATE_LIMIT_PER_MINUTE`). In multi-worker or multi-instance deployments, move rate limiting to Redis or an API gateway.
3. **PostgreSQL Concurrency Verification:** Slot-booking concurrency tests currently run against SQLite in CI; live PostgreSQL row-locking (`FOR UPDATE`) has not yet been executed in a local Docker PostgreSQL container.
4. **Android Client-Side Firestore Notification Write:** `FirebaseManager.saveApplicationToFirestore()` attempts to write to `/notifications` from the student client, which hardened Firestore rules (`TPO_ADMIN` only) intentionally deny. Notifications should be emitted server-side.
5. **Firebase Storage Rules (`storage.rules`):** Any authenticated Firebase user can currently read `/resumes/{studentId}/{fileName}` and `/profiles/{userId}/{fileName}` paths if they know the exact path.

---

## Reporting a Vulnerability

Please report security issues privately to the repository maintainers rather than opening a public issue. Include steps to reproduce, affected endpoints or components, and potential impact.
