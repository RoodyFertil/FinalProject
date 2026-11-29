# Ingredient Runway (FinalProject)

A working prototype of **Ingredient Runway: A Human-Reviewed Early-Warning System for Restaurant Ingredient Shortages**,
the design in my Assignment 2 Solution Design Report (`docs/Solution Design Report - Ingredient Runway (Assignment 2).pdf`).

Author: Roody Fertil, fertilr2023@fau.edu. FAU CEN 4010.

## What it does

A manager or cook enters a stock count, the next delivery date and daily usage. For every ingredient the system works out how many
service days the stock will last, compares that with the days until the next delivery, and shows a tier (**OK**, **At Risk**,
**Shortage Likely**) with a confidence level and the evidence behind it. A person reviews each alert and records what they did.
When the inputs cannot support an answer (no count, a count older than 24 h, no delivery date, under 14 days of usage), it says
**Needs Verification** and shows no tier. It never places, drafts or suggests an order.

## Run it

```bash
pip install -r requirements.txt
python -m pytest                       # 73 tests
python -m ingredient_runway demo       # prints the demo board in the terminal
python -m ingredient_runway backtest   # synthetic backtest, reproducible with --seed
./scripts/run_demo.sh                  # web app with demo data at http://127.0.0.1:5000
```

Demo logins (invented data, demo password `demo-password`): `staff@demo.test`, `manager@demo.test`, `owner@demo.test`.
Without `--demo`, start with `python -m ingredient_runway serve` and create users from a Python shell with `RunwayService.create_user`
(there is no sign-up page on purpose).

Python 3.12 or newer. Flask for the web app. `requests` is only needed if the optional AI wording is turned on.

## Optional AI wording

Off by default. Set `ANTHROPIC_API_KEY` and `RUNWAY_LLM_MODEL` to turn it on. The model receives 13 approved fields and
no names, emails or free text. It cannot compute or change a number. Its text is shown only if the Output Checker confirms
that every number, the tier label, the ingredient name and the delivery date match the engine's result and that no ordering or
advice language is present. Otherwise the fixed template text is used and the rejection is logged. Everything works with no AI at all.
The AI path is tested with a fake provider; **it has not been run against the live API in this repo's tests.**

## How the code maps to the report

| Report component | Module |
|---|---|
| C1 Intake and validation | `intake.py`, `units.py` |
| C2 Data store | `db.py`, `store.py` (SQLite, append-only triggers) |
| C3 Evidence builder | `evidence.py`, `calendar_utils.py` |
| C4 Runway engine | `engine.py` (pure functions, no AI) |
| C5 Explanation assistant | `explain.py` |
| C6 Output checker | `checker.py` |
| C7 Review workspace | `web/` |
| C8 Notification and escalation | `notify.py`, `services.RunwayService.tick` |
| C9 Audit log | `audit.py` (SHA-256 hash chain) |
| Rules and thresholds | `config.py` (versioned in the database) |
| Orchestration | `services.py` |
| Data and evaluation | `synthetic.py`, `backtest.py`, `demo.py` |

## Documents

- `docs/TEST_REPORT.md`: T-01 to T-20 with results and deviations.
- `docs/backtest_results.md`: backtest output as generated.
- `docs/LIMITATIONS.md`: what this does not prove. Read this before trusting any number.
- `docs/T17_WALKTHROUGH.md`: the usability test protocol (not yet run).

## Deviations from the report

1. Ingredient names accept letters, digits, spaces and hyphens (the report says letters and digits only), because "Half-and-half" and
   "Roma tomatoes" are real names. Names of more than four words, and names containing words such as "ignore" or "system", are rejected.
2. Email is a stub that records messages (and can write them to a folder). No SMTP is wired up.
3. Login is email and password with hashed passwords. There is no password reset, lockout or MFA.
4. Escalation and reminders run from a once-a-minute background thread in the web process. If the process is down, they do not run.
