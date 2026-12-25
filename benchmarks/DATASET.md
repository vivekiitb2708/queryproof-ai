# QueryProof Synthetic SQL-43 v0.1

## Design
43 original, manually authored synthetic query pairs with trusted reference queries and intended verdict labels. Each record provides an ID, category, plain-language intent, candidate SQL, reference SQL, comparison flags, and expected verdict. Four deliberately varied in-memory fixture instances use a simple customer/order/refund schema.

| Variant | Purpose |
|---|---|
| base | Ordinary customer and order relationships |
| edges | NULL amount and customer ID; duplicate amounts/names; zero amounts; multiple refunds |
| shifted | Changed region distributions, date boundaries, duplicate amounts, multiple refunds |
| empty | Empty orders and refunds; customer with NULL region |

All names, dates, amounts and email addresses are fabricated. No third-party dataset or personal information is used. The benchmark is public-facing project material; it is licensed under Apache 2.0 with the rest of the repository.

## Evaluation protocol
Run both queries on fresh identical fixture instances. Determine the candidate verdict using the policy and comparison algorithm. Check the observed verdict against the authored label; summarize by category. The benchmark includes 12 agreement pairs, 19 intentional semantic mismatches, 8 policy violations and 4 invalid SQL cases.

## Limitations and intended use
This corpus is for developer regression and demonstrations, not competitive ranking of LLMs. No randomized held-out benchmark, human annotation agreement, real production distribution, or model output sampling is included. Labels and engine were developed in the same project; results are susceptible to development-set bias. Agreement on finite fixtures cannot establish equivalence across all databases.

## v0.2 mutation extension

The separate `mutation-cases.json` adds 72 self-authored pairs (24 intent families, 24 intended equivalent controls, 48 intentionally non-equivalent mutants). Fixed seeded stress instances are used by expanded verification, while `label-witness` is reserved for label auditing only. See [EXPERIMENT.md](../docs/EXPERIMENT.md) for label assumptions, baseline protocols, confusion counts, and known misses. No independent or external validation is implied.
