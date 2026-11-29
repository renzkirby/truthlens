# Checkpoint 4C — Governance experience

Checkpoint 4B.2 passed 71 backend tests, 23 frontend tests and production build.

The existing Safety Review queue and detail screen recognize partner publications and personal comments, show institutional ownership and current review context, and retrieve review images only through the authorized API. Images are revealed on request rather than automatically loaded. Existing moderation outcomes distinguish institutional notices, historical recipient access, and reversal from actual public restoration. Community Guidelines v1.3 adds publishing scope, responsibility, reputation and restriction boundaries while retaining older versions. Standing uses the updated live capabilities. No activation switches, dependencies or migrations added.

Policy publication date is the current development date; confirm before release. Existing report reasons and violation codes remain unchanged. Staff direct flagging remains discussion-only. Policy text does not create a copyright adjudication workflow. Pending: regression/build execution, final API and security audit, PostgreSQL migrations, private storage, full browser walkthrough. Do not deploy the branch before release validation.
