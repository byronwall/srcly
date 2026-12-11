---
id: task-act-first-list-caps-each-rule-and-honors-per-finding-stakes
label: Act-first list caps each rule and honors per-finding stakes
type: task
status: implemented
parent: area-findings-structure-rules-eval-2026-12
---
In explorEDA and Visual Notes one boundary rule took 10 of 10 act-first bug slots; on srcly 13 of the top 25. Stakes come from `stakes.level(rule)` only, so a rule cannot say one finding matters more (a TDZ cycle, a drift helper).

Done: `act_first` takes at most N per rule (N small, e.g. 3) and says how many more each rule has; a finding may carry its own stakes that `rank_key` uses before the rule default. Rerun `srcly findings .` on explorEDA: the `analysis` and bin leaks show in the top 10.
