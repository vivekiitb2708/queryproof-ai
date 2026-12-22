# Two-minute demonstration script

This is a recording script and reproducible walkthrough, not an already produced video.

| Time | Screen | Spoken narration |
|---|---|---|
| 0:00–0:15 | README / landing page | "AI-generated SQL can execute without answering the question. QueryProof compares its output against a trusted reference across synthetic fixtures." |
| 0:15–0:40 | Verification Lab, case-folding example, standard then expanded | "On four clean fixtures the lower-case filter agrees. The expanded profile adds dirty-data cases and identifies a counterexample." |
| 0:40–1:00 | Inspect divergent rows | "The report identifies the exact fixture, missing or extra result rows, and the policy outcome." |
| 1:00–1:25 | Studio recorded batch | "Import externally generated candidate SQL and compare model groups using agreement and coverage. This recorded sample is synthetic controls and mutations, not real LLM performance." |
| 1:25–1:45 | Query-plan comparison and report export | "Inspect planner observations, then export decisions as JSON or CSV. Custom SQL needs the local API." |
| 1:45–2:00 | Pilot page / experiment report | "The internal 72-pair experiment detected 46 of 48 intentionally incorrect queries. QueryProof is a research prototype, not proof or a production sandbox. We're seeking independently reviewed synthetic-data pilots." |

Start with `python -m queryproof.api` and visit localhost port 8080. Record the screen at 1080p, avoid any private data and show the scope notes. Add captions rather than unsupported marketing claims.
