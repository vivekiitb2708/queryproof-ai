# Product and commercialization roadmap

## v0.1 — evidence-first foundation (implemented)
- SQLite verification, four fixtures, bounded execution, CLI, local API
- Original synthetic benchmark and measured regression results
- Interactive lab and technical documentation

## v0.2 — quality and coverage (implemented)
- Reproducible 72-case mutation experiment with 4 comparative baselines, per-case labels and counterexamples
- 8 seeded stress fixtures; expanded profile now runs 12 instances
- Structured row/multiplicity, column and order differences
- Fresh process for local CLI and API, parent wall timeout and Linux resource ceilings
- Updated interactive lab and automated benchmark checks

Still pending: independent annotation and externally held-out data, formal dialect parser, query-plan analysis and public Pages deployment.
 
## v0.3 — integration foundation (implemented in combined v0.4)
- Typed custom SQLite catalog and restricted-column policy.
- Optional disposable PostgreSQL fixture adapter, parser policy and service CI.
- SQLite and PostgreSQL plan inspection; local SQLite timing observations.

## v0.4 — evaluation workspace (implemented)
- Batch evaluation of supplied candidate SQL; coverage, agreement and optional supplied-cost comparison.
- Studio, local API, JSON/CSV/HTML reports, example input and recorded evidence.
- Pilot landing page, protocol, outreach draft and demo script.

## v0.5 — validation and commercialization (pending)
- Real independently reviewed outputs, design-partner interviews and pilot.
- Public static demo deployment; record actual two-minute video.
- Production-grade isolation, authentication, tenant security, audit logs, persistence and hosted deployment.

## Commercial hypotheses (not existing revenue)
- Developer tier: local verification and regression benchmark.
- Team tier: paid hosted evaluation, custom datasets and workflow integrations.
- Enterprise: dedicated deployment, security and policy integrations, reporting and support.

Validate by interviewing data engineering and AI evaluation teams, measuring integration effort and identifying a team willing to run a limited synthetic-data pilot. No real customer validation or revenue is claimed.
