# Case study: Finance document intake on n8n

**What it does.** Finance back-office documents (remittance advices, statements, deduction reports) arrive by e-mail, often inside ZIP archives. The pipeline sorts them without humans: it reads the mailbox, checks the sender, unpacks archives, identifies the customer and document type, delivers one record per document to a downstream API, and tells the team in plain language about anything that needs a person.

**Design rules** (taken from the brief): never guess, never fail silently, never duplicate records, keep business rules in tables that staff can edit.

![Architecture](architecture.png)

## How the brief was covered

| Requirement | What was built |
|---|---|
| E-mail polling with sender allowlist and message dedup | IMAP trigger; `senders` table decides who is accepted; every message is claimed by Message-ID so replays and re-reads are skipped |
| Attachment fan-out, single-level ZIP only, reject nested or invalid archives | One item per attachment; ZIP unpacked one level; nested, empty, oversized or corrupt archives are rejected with a stated reason |
| SHA-256 dedup, text extraction, customer identification | Hash of the raw bytes; PDF text, DOCX XML, CSV headers; JPEG scans read by a vision model; customer found by account number in the content or a file-name hint |
| Tier 1: deterministic rules | File-name patterns, subject aliases, CSV header signatures, content fingerprints, all rows in the `classification_rules` table (regex, priority, on/off) |
| Tier 2: LLM fallback with strict JSON and confidence thresholds | Used only when Tier 1 is not confident; fixed JSON schema, known customers only, threshold from `settings`; below threshold the document becomes an exception, never a guess |
| Error classification: 400, 401, 403, 409, 429, 5xx | 2xx done, 409 treated as "already delivered", 429 and 5xx retried with backoff (Retry-After respected), 400 stops with an exception, 401 and 403 stop and alert |
| Multi-level idempotency | Message-ID, file SHA-256, and an Idempotency-Key at the API; a crash after the API call is safe because the retry returns 409 |
| Global error workflow, structured exception rows, real-time Slack alerts | A separate error workflow writes an exception row and posts a readable alert (workflow, step, what to do) |
| Data Tables for rules and state | `customers`, `senders`, `classification_rules`, `settings` (staff-editable) and `processed_messages`, `processed_files`, `audit_logs`, `exceptions` (state and audit) |
| Modular workflows | Intake, Process Message, Process File, Error Handler, Daily Metrics, plus an add-sender form and a test entry |
| Test harness with a mock API | 18 scenarios run end-to-end against a mock API that forces 400, 401, 403, 409, 429 and 500 on demand |

## Beyond the brief

- **Add-sender web form.** A manager adds an allowed sender in seconds, without access to the n8n editor. The alert for an unknown sender links straight to the form with the address pre-filled.
- **Slack written for people, not engineers.** Every message says what happened, which file and who sent it, how confident the classification was, and what to do next. Success, duplicate-skipped, unknown-sender and failure each have their own message; success messages can be switched off in `settings`.
- **Everything is auditable.** Every step of every file writes an audit row tied to the execution.

## Results on the test suite

All 18 scenarios pass: single documents by rules, a scanned JPEG classified by the AI, a three-document ZIP, nested and corrupt ZIPs, the same file sent twice, a replayed e-mail, an unknown sender, an unsupported file type, an unrelated PDF (refused, not guessed), API rate limit and server errors with retry, validation error, expired token, and a duplicate at the API.

## Notes

- All data in this demo is synthetic (fictional customers, amounts and accounts); the downstream API is a mock.
- Real documents will need their own rows in `classification_rules`; the table is designed so this takes minutes and needs no workflow change.
- Stack: n8n 2.x with Data Tables, Gemini for the fallback tier, Slack, Docker.
