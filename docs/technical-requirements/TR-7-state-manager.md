# TR-7. State Manager

> Status: Specified & **implemented** (unit-tested), including the FR-16
> pending-prompt record (DD-6).

## Traceability
- Functional requirements: FR-13 (processed transaction state / idempotency), FR-16 (record of pending Telegram prompts)
- Non-functional requirements: NFR-3 (lightweight local runtime state), NFR-7 (single container)
- Architecture: [State Manager](../architecture.md) (§7)

## Purpose & Scope
Guarantees idempotent processing (FR-13) by tracking processed transaction identifiers
in a lightweight local file. It is the single authority for "have we handled this
transaction before?". This is **runtime state, not business data** — it is never
written to Google Sheets and can be reasoned about independently of the spreadsheet.

It also keeps the second, much smaller piece of runtime state: the **pending-prompt
record** (FR-16) — which Telegram prompts are awaiting an answer — so a restarted
application can find and remove them (DD-6).

---

## System Decomposition
Two layers:

1. **In-memory index** — a set of processed identifiers loaded at startup; answers membership checks in O(1) with no I/O (NFR-6).
2. **Durable store** — the local state file; the in-memory index is a mirror of it. Every mark-processed appends to the store *before* the operation is considered complete (FR-13 "immediately persisted").

The in-memory index is derived state; the file is the source of truth for runtime
state and is fully reconstructable by replaying it at startup.

```mermaid
flowchart TB
    TR1["Transaction Poller<br/>(TR-1)"]
    TR2["Transaction Processor<br/>(TR-2)"]

    subgraph TR7["TR-7 · State Manager"]
        direction TB
        INDEX["In-memory index<br/><i>set of processed ids, O(1) lookup</i>"]
        STORE["Durable store<br/><i>append-only log; load on startup,<br/>append + fsync on mark</i>"]
        PROMPTS["Pending-prompt record<br/><i>tiny file, rewritten atomically</i>"]
    end

    FILE[("State file<br/>(local volume)")]
    PFILE[("Pending-prompts file<br/>(local volume)")]
    TR0["Bootstrap / Config<br/>(TR-0)"]

    TR1 -->|"already processed?"| INDEX
    TR2 -->|"already processed?"| INDEX
    TR2 -->|"mark processed"| STORE
    STORE <-->|"append (fsync) · load"| FILE
    STORE -->|"add id · replay on load"| INDEX
    TR2 -->|"record · forget · list prompts"| PROMPTS
    PROMPTS <-->|"read · atomic rewrite"| PFILE
    TR0 -.->|"state-file path · startup load"| STORE

    classDef ext fill:#f5f0ff,stroke:#7c3aed,stroke-width:1px,color:#000;
    classDef other fill:#eef6ff,stroke:#2563eb,stroke-width:1px,color:#000;
    class FILE,PFILE ext;
    class TR1,TR2,TR0 other;
```

**Legend:** boxes inside the *TR-7* frame are the two layers; **blue** nodes are the
callers; the **purple** node is the local state file (the durability boundary). Reads
(`already processed?`) hit the **in-memory index** only; `mark processed` goes to the
**durable store** first (append + fsync) and *then* updates the index — the ordering
behind the FR-13 "immediately persisted" guarantee. The **pending-prompt record** is
independent of both: its own file, no in-memory mirror (DD-6).

---

## Key Design Decisions

### DD-1. Append-only log format
The store is an **append-only** file, one identifier per record, rather than a
serialized set rewritten on each change. Rationale:
- FR-13 requires persisting an identifier *immediately* after each success; a single
  append is a small, near-atomic write, whereas rewriting a whole JSON blob risks
  truncation/corruption if the process dies mid-write.
- Startup load is a linear replay into the in-memory set; duplicates in the log are
  harmless (set semantics).
- Trade-off: the file grows monotonically. Bounded and acceptable at this scale
  (single user, one spreadsheet/year → hundreds–low-thousands of records/year). See
  DD-4 for rotation.

### DD-2. Durability on write
Each append is flushed and fsync'd (or an equivalent durability barrier) before
`mark_processed` returns, so "immediately persisted" (FR-13) is a real guarantee and
survives an abrupt container stop. `mark_processed` updates the in-memory set only
after the durable write succeeds.

### DD-3. Crash-consistency contract with TR-2 (accepted at-least-once window)
The overall flow is **not atomic** across Google Sheets and the local file. TR-2's
ordering is: perform the side effect (write expense to sheet **or** complete the
ignore) → then `mark_processed`. This yields:
- **No lost work / no silent drops** — a crash *before* `mark_processed` means the
  transaction is simply reprocessed next cycle.
- **Rare duplicate on crash** — if the process dies *after* the sheet write but
  *before* the append, the expense row can be written twice.

This window is **explicitly accepted** for v1: single-user, low volume, and a
duplicate row is easy to spot and delete manually. Eliminating it would require a
transactional protocol Google Sheets does not natively support. Alternatives
(pre-write intent marker, reconciliation scan) are out of scope unless the user
requests stronger guarantees — see Open Questions.

### DD-4. Retention / rotation
Because the business data is scoped to one spreadsheet per year, the state file is
**keyed to the same year** (e.g. one state file per year). On year rollover a new file
is used; old files may be retained or archived. This keeps each file small and aligns
runtime state with the yearly business boundary. Exact path scheme is a TR-0 config
concern.

### DD-5. Corruption tolerance
A malformed trailing record (e.g. a partial line from a crash mid-append) is tolerated
at load: the reader skips unparseable trailing bytes rather than failing startup.
Fully unreadable files fail loudly (misconfiguration), not silently.

### DD-6. Pending-prompt record (FR-16)
A separate store, in its own file next to the state file, holding the Telegram
prompts that are awaiting an answer as `(chat id, message id)` pairs.
- **Not the append-only log.** Entries are *removed* when a workflow completes, and
  the set is tiny (normally zero or one entry, DD-5 of TR-2 allows one live prompt),
  so the file is a small JSON document **rewritten whole and atomically** (write a
  temporary file, fsync, `os.replace`) — a crash leaves either the old or the new
  version, never a torn one.
- **No in-memory mirror.** Every operation reads the file; it happens once or twice
  per conversation, so there is nothing to optimize and nothing to load at startup.
- **The chat id is stored with the message id.** Message ids are only meaningful
  inside one chat; if `EXPENSES_TELEGRAM_CHAT_ID` changes between runs, cleanup must
  still target the chat the prompt was sent to, never the same number in another chat.
- **Corruption is tolerated, not fatal** (unlike DD-5): a missing, unreadable or
  malformed file reads as *no pending prompts*, with a warning. The worst outcome is a
  leftover message in the chat, which must never stop the application from starting.

---

## Data Model / Interface Contract

Persisted: a set of provider transaction identifiers (the `Transaction.id` owned by
TR-1). **Record format (decided): the plain id, one per line** — trivial replay into a
set, and a partial trailing line is a harmless bogus id (DD-5).

Public API (conceptual):

| Operation | Contract |
|-----------|----------|
| `load()` | Called once at startup, **before** any transaction is processed (FR-13). Replays the store into the in-memory set. Idempotent. |
| `is_processed(id) -> bool` | Pure in-memory membership check; no I/O. |
| `mark_processed(id)` | Durably append (DD-2), then add to the in-memory set. Safe to call with an already-present id (no-op append avoidance or harmless duplicate). |

Pending-prompt record (DD-6) — persisted as `{"prompts": [{"chat_id": …, "message_id": …}]}`:

| Operation | Contract |
|-----------|----------|
| `add(chat_id, message_id)` | Record a prompt that now awaits an answer. No-op if already recorded. |
| `discard(chat_id, message_id)` | Forget a prompt (answered, or removed from the chat). No-op if absent. |
| `all() -> list[(chat_id, message_id)]` | Every recorded prompt, oldest first. Empty for a missing or unreadable file. |

---

## Interfaces
- **Inbound — read:** Transaction Poller (TR-1) and Transaction Processor (TR-2) call `is_processed`.
- **Inbound — write:** Transaction Processor (TR-2) and Telegram workflow (TR-6) call `mark_processed` after a successful ignore (FR-4/FR-8) or expense write (FR-5/FR-7/FR-12).
- **Inbound — pending prompts:** the Processor's conversation orchestrator (TR-2 DD-12) calls `add` / `discard` / `all`.
- **Outbound:** local filesystem only. No network, no Sheets.

---

## Dependencies
- TR-0 — state-file path / naming scheme, the pending-prompts file path, and the durable volume both live on (Docker packaging decision, NFR-7).
- Consumed by TR-1, TR-2, TR-6.

---

## Risks & Assumptions
- ✅ **Durable volume for the state file (NFR-7)** — no longer just an assumption:
  [TR-0's Docker packaging decision](TR-0-app-bootstrap-and-configuration.md#design-decisions)
  requires a named/bind volume for `state_file_path` that survives restarts/redeploys.
  If a deployment omits it anyway, idempotency is lost across restarts — TR-0 tracks
  that as an accepted infrastructure-layer risk it cannot enforce in code.
- **Assumption:** `Transaction.id` is stable and unique. Per the [TR-1 finding](TR-1-transaction-poller.md#finding--provider-transaction-id-is-not-always-stable-affects-tr-7), some banks omit the provider `transaction_id`, in which case the poller supplies a **derived hash** (`id_is_derived = true`). A derived id is only as stable as the fields it hashes; if the bank's payload for the "same" transaction varies between polls, dedup fails and a duplicate expense can be written. **Mock-validated (2026-07-26):** against the Enable Banking Mock ASPSP — which never returns a `transaction_id` — derived ids were identical across repeated polls, so the derived-id path is the *primary* path in testing and is empirically stable there. This must still be re-validated against production Revolut.
- **Concurrency (resolved):** `mark_processed`/`is_processed` are **synchronous**, so within the single asyncio event loop a call runs to completion without yielding — no interleaving, no lock needed. (A lock would only be required if called from multiple OS threads, which the design does not do.)
- **Accepted risk:** the at-least-once duplicate window in DD-3.

---

## Open Questions
1. **Derived-id composition** — when no provider `transaction_id` exists, should the id be the raw `entry_reference` (present in the Mock ASPSP data, e.g. `p1a2b`) or the current hash of `entry_reference` + date + amount + currency + direction + description? Raw is simpler and more stable if the description shifts; the hash is more collision-resistant. Decide once Revolut's payload is known.
2. Confirm the at-least-once window (DD-3) is acceptable, or do you want a stronger guarantee (e.g. intent-marker / reconciliation)?
3. ✅ Record serialization → bare identifier, one per line.
4. Year-rollover handling (DD-4): auto-detect current year and switch files, or restart-per-year? (Owned by TR-0; `StateManager` just takes a path.)
5. Confirm the deployment provides a durable volume for the state file.

## Implementation
[`src/expenses/state/manager.py`](../../src/expenses/state/manager.py) — `StateManager(path)`
with `load()`, `is_processed(id)`, `mark_processed(id)`. Synchronous; append + `os.fsync`
before the in-memory set update (DD-2); creates the parent directory; tolerates missing
file and blank/partial lines (DD-5). Config: `EXPENSES_STATE_FILE_PATH` (default
`state/processed_transactions.log`, gitignored). Satisfies the poller's `ProcessedStore`
port. Tests in [`tests/test_state_manager.py`](../../tests/test_state_manager.py) cover
persistence across instances, idempotent marking, immediate append, and corruption
tolerance.

[`src/expenses/state/prompts.py`](../../src/expenses/state/prompts.py) —
`PendingPromptStore(path)` with `add(chat_id, message_id)`, `discard(chat_id,
message_id)`, `all()` (DD-6). Synchronous, no in-memory mirror; every write replaces
the JSON file atomically (temporary file + `os.fsync` + `os.replace`) and creates the
parent directory; a missing, corrupt or oddly shaped file reads as empty and malformed
entries are skipped, each with a warning. Config: `EXPENSES_PENDING_PROMPTS_FILE_PATH`
(default `state/pending_prompts.json`, gitignored with the rest of `state/`). Satisfies
the conversation orchestrator's `PendingPrompts` port. Tests in
[`tests/test_pending_prompts.py`](../../tests/test_pending_prompts.py) cover ordering,
persistence across instances, idempotent add/discard, the chat id being part of the
key, the file format, no temporary file left behind, and corruption tolerance.
