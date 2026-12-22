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
 
## v0.3 — enterprise evaluation
- PostgreSQL adapter in ephemeral test containers, customer-defined fixture import
- Schema/policy contracts, evaluation pipelines and exportable evidence
- Model comparison by observed failure class, cost and verified pass rates

## v0.4 — pilot-ready commercial product
- Authentication, tenant isolation, secure task submission, API keys and audit logs
- CI integration and a dashboard for SQL evaluation runs
- Documented privacy, retention, operations and security review

## Commercial hypotheses (not existing revenue)
- Developer tier: local verification and regression benchmark.
- Team tier: paid hosted evaluation, custom datasets and workflow integrations.
- Enterprise: dedicated deployment, security and policy integrations, reporting and support.

Validate by interviewing data engineering and AI evaluation teams, measuring integration effort and identifying a team willing to run a limited synthetic-data pilot. No real customer validation or revenue is claimed.
