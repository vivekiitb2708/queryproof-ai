# Proposed QueryProof design-partner pilot

## Target buyer and use case
Data/AI engineering teams evaluating text-to-SQL systems, internal analytics copilots, and AI evaluation vendors. The initial product hypothesis is that fixture-based comparison finds defects that execution-validity checks miss and provides concrete debugging evidence.

## Two-week pilot proposal (not a customer commitment)
- Day 1: agree on one synthetic or de-identified-by-construction schema and 12–30 task intents. Keep all customer records, secrets and production database connections out of the prototype.
- Days 2–4: partner independently authors and approves reference queries and expected output semantics. Identify edge fixtures before seeing candidate results.
- Days 5–8: obtain candidate SQL from the partner's own evaluation pipeline. Use local Studio or CLI; record agreement, coverage, counterexamples, manual review outcomes and supplied model costs.
- Days 9–10: review false acceptances and false rejections, investigate mismatch cases, and document limitations and next requirements.
- Deliver JSON/CSV/HTML results and a readout of observed patterns. Partner signs off on labels and any publishable results separately.

## Success metrics (targets, not observed customer outcomes)
- All selected fixtures use non-sensitive data; zero live database credentials.
- At least 90% of submitted pairs evaluated without reference, worker or budget errors.
- Compare agreement with independently reviewed labels and quantify false acceptance/rejection.
- Measure manual review time before/after on the same labelled tasks.
- Obtain written feedback on usefulness, integration effort, and willingness to pay.
- Do not treat a target as achieved until measured.

## Commercial hypothesis
A developer edition could support local fixture evaluation. A paid team offering could add secured hosted evaluation, custom schema adapters, run history, CI integration and review workflows. Dedicated deployments, customer security review and service commitments would be future enterprise features. No pricing, revenue, customers or contracts are claimed.

## Outreach draft (not sent)
Subject: Could QueryProof help catch semantic defects in your text-to-SQL evaluations?

Hi [name], I'm developing QueryProof, a fixture-based verifier that compares generated SQL with trusted references and returns concrete counterexamples. I'm looking for feedback from teams evaluating text-to-SQL systems. Would you be interested in a short discussion or a local synthetic-data pilot using your independently reviewed tasks? No production connectivity or sensitive data is required.

## Feedback questions
1. What SQL error class escapes your current evaluation?
2. How do you label references and order/multiplicity requirements?
3. How often does execution validity disagree with business correctness?
4. Which evidence would let an engineer resolve a defect faster?
5. What integration, security review or compliance conditions are essential?
6. Would you pay for an evaluated workflow? What would justify that spend?
