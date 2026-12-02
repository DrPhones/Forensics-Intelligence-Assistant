# Roadmap

Moving between versions depends on proven capabilities, not on elapsed time or file counts. This
file lists public milestones as they start. Later plans are kept privately by the owner.

| Version | Name | Scope | Status |
|---|---|---|---|
| 0.1 | Genesis | Core, architecture, contracts, security, tests, engineering memory | Phase Zero delivered on Linux (see ACCEPTANCE_CRITERIA.md); Windows CI pending |
| 0.2 | Mobile Foundation | Engine protocol v2; adapters for authorized iOS and Android sources (iLEAPP first, then ALEAPP); resource limits | In progress |

## Release gates

| Gate | Requirements | Status |
|---|---|---|
| G1 Technical Readiness | Tests on Ubuntu and Windows CI, documented architecture, no known critical defects | Partial: tests pass on Linux; Windows CI pending (KI-010) |
| G2 Forensic Validation | Results checked against reference datasets with known ground truth | Not started |
| G3 Security Assurance | Threat model reviewed by an independent human, secret scanning, dependency review | Not started (threat model drafted) |
| G4 AI Assurance | Model evaluation, prompt-injection defense, labelled AI output | Not applicable yet |
| G5 Legal Review | Counsel review of licenses, evidence law and data protection | Not started |
| G6 Institutional Pilot | Pilot with an authorized lab | Not started |

AI review never replaces independent human review at a gate.
