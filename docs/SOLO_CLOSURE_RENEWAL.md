# Solo-Owner Gitleaks Closure Renewal

Scope: GL-1..GL-4 historical credential findings only. This is an owner attestation
(`authority_kind: owner-attestation`, `independent_review: false`), not independent review.
Validation in `scripts/ci/evaluate-gitleaks-gate.py` is never relaxed: new, unknown or
changed findings still fail the gate.

## Expiry
- Statement (`GITLEAKS_SOLO_CLOSURE_JSON`, Actions secret): at most 24 h from `issued_at`,
  and never beyond the policy `conditions.expires_at`.
- Policy (`GITLEAKS_SOLO_POLICY_JSON`, Actions variable): window of at most 96 h.
  Extending it requires a new owner decision and a new policy, not an edit of expiry alone.
- Bound to one source SHA (`--expected-source` / `GITHUB_SHA`). Every new SHA, including
  each merge commit, needs a new statement.

## Renewal (owner, outside Git; private key never committed or printed)
1. Check out the exact target SHA in a clean worktree; confirm `git rev-parse HEAD`.
2. Run the existing gate once without solo inputs and keep the redacted history report
   (use the hosted `gitleaks-raw-ci-*` artifact when the hosted report differs from local).
   Confirm the same six findings (GL-1..GL-6) and the report hash in
   `deploy/readiness/phase3a/finding-dispositions.PROPOSED.json`.
3. Create a new statement: update `source_sha`, `catalog_sha256`, `raw_report_sha256`
   (report hash + records digest), `receipt_id`, `issued_at`, `expires_at`, increment
   `sequence`, set `previous_sha256` to the hash of the prior canonical statement.
   Keep evidence hashes, finding IDs, scope and restrictions unchanged. If rotation
   evidence changed, that is a new attestation and needs fresh evidence files.
4. Sign the canonical statement (`scripts/durable-release.py: canonical`) with the owner
   private key (`openssl dgst -sha256 -sign`). The public key text must hash (without
   trailing newline) to the policy `owner_key_sha256`.
5. Validate locally: `python3 scripts/ci/evaluate-gitleaks-gate.py --out-dir <dir>
   --history-report <report> --solo-policy ... --solo-closure ... --solo-pubkey ...
   --expected-source <SHA>`; a different SHA must be rejected.
6. Upload from stdin: `gh secret set GITLEAKS_SOLO_CLOSURE_JSON < closure.json`
   (and `gh variable set` for policy/public key only if they changed).
7. Re-run CI and Security on that SHA.
