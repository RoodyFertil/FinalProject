# Test report

Run: `python -m pytest` on Python 3.13, 73 tests, 73 passed (about 17 s). Automated tests live in `tests/`.

| ID | What it checks | Result | Test(s) |
|---|---|---|---|
| T-01 | S1 Chicken: runway 1.63 / 1.46, shortfall 68 / 80, Shortage Likely, High | Pass | `test_engine::test_T01_s1_chicken` |
| T-02 | S2 Salmon: At Risk, 3.00 / 2.71 | Pass | `test_T02_s2_salmon_at_risk` |
| T-03 | S3 Romaine: OK | Pass | `test_T03_s3_romaine_ok` |
| T-04 | S6 exact boundary is OK | Pass | `test_T04_s6_exact_boundary_is_ok` |
| T-05 | S8a/S8b same stock, different pace: At Risk then Shortage Likely | Pass | `test_T05_s8_same_stock_different_pace` |
| T-06 | 30-hour-old count: Needs Verification, no tier, no alert | Pass | `test_evidence::test_T06_stale_count_30h` |
| T-07 | Missing delivery: Needs Verification | Pass | `test_T07_missing_delivery` |
| T-08 | 10 days of history: Needs Verification | Pass | `test_T08_ten_days_history` |
| T-09 | AI down: template text, notice, alert still created | Pass | `test_pipeline::test_T09_*` |
| T-10 | Altered number rejected, template used, failure logged | Pass | `test_T10_*` |
| T-11 | Staff cannot dismiss or correct; unauthenticated requests redirected; denial logged; forged role ignored | Pass | `test_T11*`, `test_web::test_T11_*`, `test_staff_blocked_*` |
| T-12 | Urgent alert escalates at exactly 60 min, Owner notified, not twice | Pass (simulated clock) | `test_T12_*` |
| T-13 | Correction supersedes the old alert, which is kept | Pass | `test_T13_*`, `test_T13b_*` |
| T-14 | No order function or route in the code; no banned language in explanations or notifications | Pass | `test_guardrails::test_T14_*` |
| T-15 | Every state change audited; edits and deletes blocked; tampering detected | Pass, with a caveat (see below) | `test_T15_*`, `test_T15b_*` |
| T-16 | Outbound AI payload has only the 13 approved fields, no names, emails, or supplier | Pass | `test_T16_*` |
| T-17 | Usability walkthrough with 3+ non-developers | **PENDING: not performed, no participants yet.** Protocol and blank results table in `docs/T17_WALKTHROUGH.md` | n/a |
| T-18 | Backtest: catch rate and false alarms | Pass on synthetic data (see `docs/backtest_results.md` and its caveats) | `test_backtest::test_T18_*` |
| T-19 | 50 ingredients assessed within 5 s | Pass (about 0.02 s), but this times a cached re-check; see LIMITATIONS 9 | `test_T19_*` |
| T-20 | Instruction-like names rejected; injected AI output still rejected | Pass | `test_T20_*`, `test_T20b_*` |

## Deviations and caveats

- **T-15:** protection against edits is enforced by database triggers. The hash chain detects tampering by someone who drops the triggers, but cannot prevent it.
- **T-17:** not performed. NFR-05 is unverified. The alert screen now also shows an expected run-out date (added after the first push), but this has not been tested with real users.
- **T-18:** the 80% target is met on a generator I wrote; this is a consistency check, not validation.
- **Name validation** allows hyphens, which the report did not (see README).
- **Not tested:** live AI provider, real email delivery, concurrent users, browsers (only the Flask test client), accessibility.
