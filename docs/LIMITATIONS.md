# Limitations

Read these before quoting any result from this repository.

1. **All data is synthetic.** No restaurant supplied data, and no stakeholder interview took place. The backtest therefore measures
   the rules against a generator written by the same person who wrote the rules. A high catch rate there shows the code does what the
   design says. It does not show the design works in a real kitchen.
2. **The 95% recall figure is flattering by construction.** The backtest assumes a correct count every morning, a known delivery date that
   never slips, and cooks who never act on alerts. Real counts are late and wrong, deliveries move, and waste, theft, comps and menu changes
   break "usage equals demand". Expect real performance to be lower, by an amount I cannot estimate from this data.
3. **Usage is a proxy for demand.** After a stock-out, recorded usage understates demand (the generator models this, the product does not correct for it).
4. **The audit log is tamper-evident, not tamper-proof.** Database triggers block edits through the application. Someone with access to the
   database file can remove the triggers and edit rows; the hash chain then fails verification (tested in `test_T15b`), but nothing
   stops the edit. Anchoring the chain head outside the database would be needed for real assurance.
5. **Authentication is minimal.** Hashed passwords and CSRF tokens exist, but there is no lockout, MFA, password reset or HTTPS
   termination. Do not expose this to the internet as is. Run it behind a reverse proxy with TLS.
6. **Single process.** SQLite and an in-process lock. Not designed for several workers.
7. **AI wording is optional and only lightly verified.** It is tested with a fake provider. The checker is strict, which means a real
   model's phrasing will sometimes be rejected and the template used.
8. **T-17 (usability with non-developers) has not been run.** NFR-05 is therefore unverified.
9. **T-19 timing is of a re-check, not a cold build.** Assessments are cached by input digest, so re-checking 50 ingredients takes milliseconds.
   Each ingredient's first assessment happens when its data is entered and is not separately timed.
10. **Tuning risk.** The thresholds (24 h freshness, 14-day minimum, 0.80 to 1.50 pace clamp, 1.25 high factor) were chosen from reasoning,
    not fitted. They are configurable and versioned, and none was adjusted after seeing backtest results.
