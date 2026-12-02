# Risk Register

Likelihood and impact use H/M/L. Review this register at every phase gate.

| ID | Risk | L | I | Mitigation / owner action | Status |
|---|---|---|---|---|---|
| R1 | Custody chain rebuilt by someone with write access goes unnoticed | M | H | Sign events and anchor the head hash externally (ADR-0009, proposed; remediation plan). Until then, store the report's head hash outside the case. | Open (KI-001) |
| R2 | Genesis engines mistaken for real-app parsers | M | H | Engine names and limitations say "synthetic". Reports copy limitations. Real parsers arrive via validated adapters in 0.2. | Mitigated |
| R3 | Read-only working copy is writable by administrators | M | M | Hash before and after each engine; verifier checks mode bits; recommend read-only mounts. | Mitigated |
| R4 | Ephemeral cloud session loses unpushed work | H | M | Local commits plus a Git bundle sent to the owner; push only after approval. | Open (owner decision) |
| R5 | Private strategy or IP published in the public repository | M | H | Kept in a private repository. Public history is built without it, and every push follows the check in `docs/governance/PUBLIC_SCOPE.md`; `tests/test_public_scope.py` guards the tree. | Mitigated |
| R6 | Third-party license conflict (MVT consent clause, GPL components) | M | H | Registry rules: field-of-use licenses excluded; GPL only as isolated processes; legal review before distribution. | Mitigated by policy |
| R7 | Plugin sends code to a provider | M | M | security-guidance sends diffs to the Anthropic API; context7 receives queries. Never use them in a workspace with real cases. | Mitigated by policy |
| R8 | Owner's Windows machine differs from the CI environment | M | M | CI runs on windows-latest; owner runs `scripts/environment_audit.py` and reports the result. | Open |
| R9 | Single SQLite query runs too long on a hostile database | L | M | Progress-handler interruption at the run's deadline, and a check before each row (KI-003, `tests/test_fia_time_budget.py`). One long built-in call is not interrupted (KI-021). | Mitigated |
| R10 | Authorization is self-declared | M | H | Record reference and scope now; signed authorization records on ADR-0009's key list later (KI-009, remediation plan). | Open |
| R11 | An external tool run by an adapter misbehaves: wrong values within the schema, network use, memory exhaustion, writes outside its workspace | M | H | Pinned release and commit, copy of the evidence, scrubbed environment, output validation and row cross-check, process-group stop, size checks, contained real run before each new pin (ADR-0008, T16). No OS sandbox yet (KI-028): analyse real evidence offline or in a network namespace. | Open |
