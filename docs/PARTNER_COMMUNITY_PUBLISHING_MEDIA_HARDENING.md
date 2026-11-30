# Phase 5B — Private media hardening

Phase 5A passed 129 targeted tests and the model/migration state check; actual PostgreSQL migration execution remains pending.

- Reject unauthorized/stale upload requests before image decoding or object storage calls. Stage the private uniquely named image outside the service's database locks and recheck current authorization, Safety state, and revision before committing the pointer. On failure clean the unreferenced staged object. Draft image reads similarly recheck permission and object identity after I/O. Draft discard validates the object key belongs to that draft before scheduling cleanup.
- The test suite uses in-memory storage and simulates a concurrent revision change and membership revocation; these are not real PostgreSQL concurrency tests. Interrupted processes or failed storage deletions can leave private orphan objects. Do not treat this as durable orphan reconciliation. Live bucket ACLs, actual migrations, storage I/O, performance and browser testing remain release gates.
- No new migrations, dependencies, or activation settings. Do not deploy before final validation.
