# imports/

ANSWERS-9 (Stage 6 learning, decided 22 Dec 2026: public-engagement proxy now, real Ads Manager CSV later).

When a real Meta Ads Manager export exists:

1. In Meta Ads Manager, export the ads table as CSV (columns such as Ad name, Campaign name, Ad set name, Amount spent, Impressions, Link clicks, Purchases, Purchases conversion value, Reporting starts).
2. In GitHub, open this `imports` folder, choose **Add file > Upload files**, and upload it named `<brand>-ad-results.csv` (for example `swoveralls-ad-results.csv`).
3. Nothing else to run: the next **Collect** run reads it by itself in its Public engagement step (the same rows are never added twice).

The run prints which columns it read and which are missing. A figure the export does not have stays missing: no spend, purchase or sales number is ever made up. Until an export is imported, Stage 6 learns only from public engagement and ad run duration, labelled a resonance proxy, not performance.
