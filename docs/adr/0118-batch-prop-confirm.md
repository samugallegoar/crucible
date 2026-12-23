# ADR-0118: Batch mode for `crucible prop confirm`

- **Status**: accepted
- **Date**: 2026-12-22

## Context

ADR-0107 section 2 made verification the owner's human step: `crucible prop confirm <file>` shows
every rule, asks for the first 12 hex characters of the content hash and writes the sidecar. There
are 201 rulesets under `rulesets/prop`, and the owner can confirm only one at a time. Every
single-file confirmation is a separate TTY session, a separate read of mostly identical rules and a
separate sidecar write; the friction comes from the one-at-a-time loop, not from the review.

## Decision

`crucible prop confirm` accepts a batch of rulesets from ONE firm: either several FILE arguments or
`--firm FIRM [--root DIR] [--exclude GLOB ...]`. `--exclude` matches the file name, is repeatable,
and a glob matching nothing is refused. FILEs plus `--firm` together are refused, as is an empty
selection, a batch mixing firms (named) and a ruleset that cannot be verified (invalid v1/pending
migration, synthetic or incomplete attribution).

**One review.** All files are loaded and validated before anything is printed. Already verified
rulesets are skipped and listed as skipped. The review shows everything single mode shows without
repeating it: identical items (rule, pass condition, fee, not_modeled, conflict — compared on their
full content including phase, values, evidence, source and assumption) are printed once with the
rulesets they apply to (`all N` or the ids). It also prints the actual values of every rule, the
ruleset context values (instruments, commissions, reset) and a per-ruleset line with id, version,
size, full content hash and the counts of conflicts, assumptions and non-immaterial not_modeled
items. `--review` prints this same review, needs no TTY and asks nothing; it writes nothing.

**One human gate, not a weaker one.** A batch still requires a real TTY. The batch digest is the
SHA-256 of the canonical sorted list of `(ruleset_id, version, ruleset_sha256)`. The owner types
the exact number of rulesets to confirm AND the first 12 hex characters of the batch digest (two
prompts); any mismatch writes nothing. After the prompts and before writing, every file is
reloaded and any content hash that changed since display refuses the whole batch with nothing
written. Each ruleset still gets one ordinary `<file>.verification.yaml` through
`write_verification_sidecar`; its `confirmation_note` records that it was a batch confirmation,
with the count and the full batch digest. A mid-write failure names what was written and what was
not; rerunning skips the already verified ones. `--json` prints the written sidecars, the skipped
ones and the batch digest. The command is not exposed over MCP.

Single-file mode without batch flags is unchanged: same output, same prompt, same error messages.

## Alternatives considered

- **A `--yes`/`--all` flag or an env var.** Rejected: it would let an agent bypass the owner's
  review, which is exactly what ADR-0107 section 2 forbids.
- **Batches across firms.** Rejected: the owner reviews one firm's plan at a time, and a mixed
  batch makes the "one firm" guarantee of the printed review and digest ambiguous.
- **One digest prompt only.** Rejected: typing the digest is a copyable string; typing the exact
  count as well forces the owner to read the batch size and catches a selection that silently
  grew or shrank.
- **Writing sidecars as the owner types each hash.** Rejected: a hash change or bad later file
  would leave a half-confirmed batch; validate and reload first, write last.

## Consequences

- Confirming a firm's rulesets takes one owned interactive session instead of dozens, while the
  full review, the two typed challenges, the reload check and the TTY requirement keep
  verification a human step.
- The batch digest depends only on the sorted identity triple, so it is reproducible from
  `rulesets/prop/INDEX.json` and independent of file order or paths.
- `write_verification_sidecar` and the sidecar format are unchanged; a mixed single/batch history
  of confirmations remains valid and tampering still makes a ruleset unverified.
- Tests work on copies under `tmp_path` with injected TTY and reader; the real rulesets are only
  read, never confirmed by a test.
