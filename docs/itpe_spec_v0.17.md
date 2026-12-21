# Intraday Trajectory Probability Engine: Specification v0.17 (draft)

Status: draft for review. Supersedes v0.16; v0.1 through v0.16 are retained unchanged for reference.
Sections 16.1 to 16.6 are results on simulated data. Sections 16.7 to 16.9 are runs on real NQ data. Items marked OPEN block the step named beside them.

## 0. What changed

From v0.1 to v0.2: v0.1 modeled ordered touches of externally supplied price levels. v0.2 models the shape of the session path itself and the session's current position on that shape. Levels and temporal markers are reference points drawn on the output and optional model inputs. Nothing depends on them. This is a directional forecast of the remaining session path, and it is scored as one. The original brief excluded directional forecasting; the owner's restated intent requires it.

From v0.2 to v0.3: reprioritized after the prior-art search (Section 13). The in-session updater is now the primary deliverable and is built first, with no pre-open inputs. The forecast at the open is secondary and no longer gates the project. Deliverables are split into three tiers with separate tests (Section 7), and the plan is reordered (Section 10). Sections 1 to 4, 8, 11, and 13.1 to 13.3 are unchanged from v0.2.

From v0.3 to v0.4: added an abstention rule to the updater's output (Section 6) and its scoring (Section 7); added three diagnostics (Section 14): a scaling test, a spectrum check, and a level touch-map difference diagnostic; listed two deferred options (Section 15); updated the plan and open items to match. No tier definitions or pass thresholds changed.

From v0.4 to v0.5: levels return to a defined role. The owner's statement of the architecture: key levels and time provide the targets; the shape contributes to the probability and provides the expected path to the targets. Section 8 is rewritten around that. A target table is added to the updater's outputs (Section 6) and to the Tier A and Tier B tests (Section 7). The target set is the levels the owner confirmed as fixed by the open: overnight high and low, and the 5-day key levels. Diagnostic 14.3 now uses that set, with the Square of 9 grid as an optional ruler. The Sierra indicator export is no longer needed.

From v0.5 to v0.6: added a wavelet diagnostic (Section 14.4) alongside the spectrum check, and added it to plan step 3. Nothing else changed. The forecasting model's core remains the data-derived shape basis of Section 4; wavelets are used for diagnosis and display only.

From v0.6 to v0.7: at the owner's direction, the target table refreshes on a faster clock than the shape model. The shape model still updates every 15 minutes; the target table recomputes every minute (default) from the current price, time remaining, touched status, and an in-session volatility update. Time windows in the table remain 15-minute buckets and longer. Changes are in Sections 1, 6, 7, and 10.

From v0.7 to v0.8: the session is the owner's confirmed definition, 06:30 to 14:00 Pacific (09:30 to 17:00 Eastern): 450 minutes, 30 buckets, where earlier versions assumed 26 buckets ending at the cash close. All clock times in this document and in the tool are Pacific unless marked otherwise. The last 60 minutes (13:00 to 14:00, after the cash close) are treated as their own segment. A build status section (Section 16) records what exists in code and how it performed on simulated data. Section 13 (prior art) is unchanged and keeps Eastern times as published.

From v0.8 to v0.9: the shape model, the 15-minute updater, and Tier A and Tier B scoring are built and tested on simulated data. Section 4 is amended to describe the predictive model as built (it differs from the v0.2 wording in one important way, explained there). Section 16 is rewritten with the new status and results. No thresholds changed.

From v0.9 to v0.10: the band-width fix and the abstention rule are built. Section 6 now states how the abstention rule's standard error is computed, which earlier versions left undefined. Section 16 is updated. No thresholds changed.

From v0.10 to v0.11: the target table can now be driven by the shape model at any minute, and a first visualization (the session view) is built. Section 16 is updated, with a new Section 16.4 describing the session view. No thresholds changed.

From v0.11 to v0.12: the wavelet time-by-scale map and the cross-scale link (Section 14.4 parts 2 and 3) are built, with a second page to display them, and the target-odds calibration chart is added to the session view. Section 14.4 is amended in two places to match what was built. Section 16 is updated, with a new Section 16.5. No thresholds changed.

From v0.12 to v0.13: the session view takes a user's target and stop and reports the no-edge odds of each coming first (new Section 16.6). No model or threshold changed.

From v0.13 to v0.14: the Sierra Chart reader is built and the validation has been run on real NQ sessions for the first time (new Section 16.7). The open items in Section 12 are updated. No model or threshold changed; the results show one Tier A threshold is not met on real data and name the fix.

From v0.14 to v0.15: the fat-tail fix is built as an empirical baseline and re-run on real NQ data (new Section 16.8). It replaces the Gaussian baseline wherever the shape model reduces to the baseline, which on NQ is everywhere. Section 7's Tier A wording is unchanged; 16.8 records that its 3-point test cannot be decided at the current sample size.

From v0.15 to v0.16: the target set is extended with the prior cash session's high, low and close and a 5-day volume profile frozen at the open, as the owner approved on 2026-12-21. Section 8 is amended, open item 5 is resolved, and the results are in new Section 16.9.

From v0.16 to v0.17: live mode is built (new Section 16.10). No model or threshold changed.

## 1. Scope

| Item | Value | Status |
|---|---|---|
| Instrument | NQ futures (CME E-mini Nasdaq-100) | stated by owner, unconfirmed against data |
| Session | 06:30 to 14:00 Pacific (09:30 to 17:00 Eastern), 450 minutes. Called "the session" below; "RTH" in earlier text means this window | confirmed by owner in chat; to be checked against the Sierra data |
| Post-cash segment | 13:00 to 14:00 Pacific, after the cash equity close | proposed treatment: own volatility profile segment; results reported with and without it |
| Price history | Sierra Chart intraday data, multiple years | unconfirmed: exact span and granularity |
| Resolution | Shape model: 15-minute buckets, 30 per session. Target table: refreshed every 1 minute (default), windows of 15 minutes and longer | 15-minute buckets and faster target refresh stated by owner; the 1-minute default is proposed, not confirmed |
| Normalization | Realized volatility (default) | proposed, owner has not confirmed |
| Target levels | Overnight high and low; 5-day key levels; all fixed at 06:30 Pacific | stated by owner; exact definitions OPEN (Section 12) |
| Optional ruler | Square of 9 grid | owner's settings not yet supplied; not on the critical path |
| Use | Personal research and decision support | stated by owner |

Out of scope: order execution, position sizing, any output distributed to third parties.

## 2. The object

Each session is one path: 31 points (the open plus the end of each of 30 buckets).

- x(b) = (P(b) - P_open) / V, for b = 0..30, with x(0) = 0.
- V is the session's volatility scale, fixed before 06:30: a forecast of RTH realized volatility from trailing sessions (default: exponentially weighted RTH range or realized volatility over the prior 20 sessions). An option-implied scale can be substituted later and compared on out-of-sample score.
- Bucket closes are taken from 1-minute bars. Bucket high and low are retained so the path's envelope can be drawn, but the shape model works on bucket closes.
- Each session uses the front contract actually traded that day. No back-adjusted series is used.

A higher-timeframe path is built the same way: daily closes over a rolling multi-day window (default 20 sessions), normalized by the same volatility scale.

## 3. The sine-wave idea, and why it is not used literally

The owner's framing is that the session can be read as a wave, with the open at some phase of it. The design keeps the intent and replaces the literal sine for one reason: the dominant shapes of a pure random walk are exactly sine functions (a half-wave drift, then a one-bend, then a two-bend, and so on). Fitting a sine to any price path therefore always succeeds and always returns a phase, on noise as readily as on structure. Wave shapes appearing in the history are not evidence of anything.

What would be evidence: the blend of shapes that a session ends up with is predictable, before the session completes, better than a random walk with the same volatility profile allows. Section 7 tests exactly that.

## 4. Shape basis and predictive model

As built in v0.9, this section has two parts with different jobs.

Descriptive shapes. The history of normalized session paths is decomposed into principal components (default 4). Each session is a blend of them. Expected appearance: a session-long drift, a single reversal, a double bend, and so on. These are the "sine components" of the owner's framing, used to describe where a session sits and which shapes remain possible. They carry no forecasting claim: on simulated random walks they come out with 0, 1, 2, and 3 bends exactly as on real-looking data (Section 16).

Predictive model. Forecasts come from a separate model of the session's 30 fifteen-minute returns: a Gaussian whose covariance is the historical sample covariance shrunk toward the random walk's (no correlation between buckets, variances from the 1-minute volatility profile). The shrinkage weight is chosen by cross-validation on the training span, with a preference for the simpler setting when the difference is within one standard error. A drift term is shrunk toward zero the same way.

Why the v0.2 wording was changed: forecasting directly from a truncated set of path shapes would predict a pull back toward typical shapes even on a pure random walk, because dropping the higher components distorts the path's covariance. Modeling the 15-minute returns instead makes the random walk a special case of the model (shrinkage weight zero). The model can then only depart from a flat forecast to the extent held-out data supports it. This is a correction of method, not of intent.

Both parts are fit on the training span only and frozen for each walk-forward fold.

## 5. Prior at the open (secondary, Tier C)

Built after the updater (plan step 5). Until then the updater starts every session from the same unconditional prior: the historical distribution of shape scores.

When built, the model produces at 06:30 a probability distribution over shape scores from information fixed before the open:

- Overnight gap and overnight range, in units of V.
- Prior session's shape scores and close location within its range.
- Higher-timeframe phase: shape scores of the trailing multi-day path (Section 2). This is the slower cycle the intraday path sits inside.
- Scheduled events for the session and their release times (CPI, NFP, FOMC, PCE, GDP, ISM, Treasury auctions, large-cap earnings clusters), from a point-in-time calendar.
- Options calendar (monthly and quarterly expiration).
- Volatility level (V relative to its own history).
- Day of week and month, as weak priors. The fit is run with and without event tags to measure how much apparent seasonality is event clustering.

Default model: regularized linear regression of each score on these inputs, with a residual covariance. Every input is shrunk toward zero effect; an input that does not improve out-of-sample score is dropped. The conditional prior replaces the unconditional one only if it improves the Tier B or Tier C scores out of sample.

## 6. Update every 15 minutes (primary)

At the end of each bucket b, the observed path x(0..b) updates the distribution over shape scores (conditional Gaussian update given the basis, the prior, and the residual noise model), following the dynamic-updating approach in Shang (2017) and follow-on work (Section 13.1). Outputs at each update:

- Expected remaining path x(b+1..30) with 50 percent and 90 percent bands.
- Probability the session closes above the current price, and above the open.
- Archetype probabilities (presentation layer).
- Position: fraction of each live shape already traversed, and share of the session's expected range already used. This is the answer to "where in the wave are we."

Target table, produced at every update for each target level not yet touched (Section 8):

- Probability the level is touched by the end of each remaining bucket, and by the close.
- Median bucket of arrival, conditional on arrival.
- For each pair of untouched targets on opposite sides of price: probability that each is touched first, and that neither is touched.
- Expected path to the target: the mean of the forecast paths that reach the level, with a band. This is the route and timing the session typically takes if it gets there. It is conditional on arrival and is not a claim that arrival is likely; the arrival probability is shown beside it.

These are computed by simulation from the remaining-path distribution, using 1-minute steps so that touches inside a bucket are counted.

Two clocks. The shape model updates at each 15-minute bucket close. The target table refreshes every minute (default; a parameter). At each refresh it recomputes from:

- Current price, and so the current distance to each target.
- Time remaining in the session and in each window.
- Touched status: a target touched in the last minute is marked and removed.
- The in-session volatility update below.
- The most recent shape-model state (unchanged between bucket closes), where Tier B has admitted it.

Windows are still stated in 15-minute buckets and longer: "by 08:00," "by 10:30," "by the close." The window in progress is reported as "by the end of the current bucket."

In-session volatility update. The session's volatility scale V is fixed before the open, but the session itself reveals whether the day is running hot or quiet. At each refresh, V is multiplied by the ratio of realized to expected volatility so far in the session, shrunk toward 1 (heavily early in the session, less as the day accumulates). Expected volatility so far comes from the intraday volatility profile. This adjustment is kept only if it improves Tier A calibration out of sample.

A faster refresh makes the table current; it does not make it more accurate. Odds that swing minute to minute are the correct response to price moving toward or away from a level. Accuracy is established only by the calibration test in Section 7, run at the refresh frequency.

Abstention rule: the default directional output is "no edge." A directional lean is displayed only when both hold: (a) the forecast probability of closing above the current price differs from one half by more than its own out-of-sample standard error at that bucket, by a multiple k (default k = 2); and (b) that bucket has passed Tier B in walk-forward scoring. Otherwise the display shows bands and position only.

As built in v0.10: the standard error is obtained by refitting the predictive model on 50 resamples of the training sessions (shrinkage held fixed) and taking the spread of the forecast probability across the refits. It measures how much the forecast would move with a different draw of history of the same length. One consequence, found in testing: a larger move in the session raises the forecast's departure from even odds and its standard error together, so the rule is triggered mainly by how reliably the relevant relationship is estimated at that time of day, not by the size of the move. The share of buckets in which a lean is shown is reported, and is expected to be small.

Event handling: on sessions with an in-session release, the noise model widens at the release bucket, and the bands are expected to reset there.

A trap this section must not fall into: the distribution over full-session shapes narrows through the day mechanically, because the part of the session already observed is part of the shape. That narrowing is description, not forecasting. Under a random walk the expected remaining path is flat at the current price no matter what has happened so far. Forecasting skill is therefore measured only on the remaining path (Section 7, Tier B), never on how confidently the full-day shape is identified.

## 7. Evaluation: three tiers

Common rules: walk-forward only; basis, prior, and noise model are fit on past data and scored on later data. Null model: a driftless random walk with the empirical intraday volatility profile, whose forecast of the remaining path is flat at the current price with bands from the volatility profile. Every input and model variant examined is logged, and reported skill is adjusted for the number of comparisons. Results are reported by bucket and by year.

Tier A: calibrated bands and descriptive position. Deliverable regardless of directional skill.
- Content: remaining-path bands, remaining-range distribution, share of expected range used, descriptive shape position, and the target table computed from the null model's bands (distance and remaining volatility only).
- Test: realized coverage of the 50 and 90 percent bands within 3 percentage points of nominal at every bucket, out of sample; band sharpness no worse than the null's.
- Refresh frequency: the target table test below is run on probabilities sampled at the 1-minute refresh as well as at bucket closes, and reported by minutes remaining in the window. Short horizons are where a mis-specified volatility profile or touch tolerance shows up first.
- Target table test: reliability of touch-by-time probabilities. Among all cases where the table said p, the level was touched close to p of the time (within 5 percentage points across deciles), out of sample, counted by session.
- Basis for expecting a pass: intraday volatility structure is robust (Section 13.1). This tier makes no directional claim.

Tier B: directional skill of the updater on the remaining path. Primary research question and the project gate.
- Test: continuous ranked probability score of the remaining-path distribution, and Brier score for "closes above current price," each as skill versus the null, at each bucket from 07:00 onward.
- Pass: skill with a confidence interval excluding zero at two or more adjacent buckets, holding in a majority of out-of-sample years.
- Benchmark for scale: the best-documented effect of this kind has an out-of-sample R-squared near 1 percent (Section 13.1). A pass is expected to be small if it occurs.
- Shape contribution to targets: Brier score of the target table's touch-by-close and touched-first probabilities when computed from the shape model, as skill versus the same probabilities from the null model. This measures what the shape adds to target odds beyond distance and time. If it adds nothing, the target table stays on the null model and is labeled as such.
- Abstention scoring: the same metrics are also reported on the subset of buckets where the abstention rule (Section 6) would show a lean, with the subset size. k is fixed on training data in each fold, never tuned on the scored span.
- If Tier B fails: the tool ships as Tier A only, labeled as a calibrated range and position display with no directional content, and the owner decides whether further directional work is worth pursuing.

Tier C: forecast at the open. Secondary, not gating.
- Test: same metrics as Tier B at bucket 0, with the conditional prior from Section 5 versus the unconditional prior and versus the null.
- Expectation: more likely to fail than pass (Section 13.4). A fail removes the conditional prior and changes nothing else.

## 8. Levels: targets and ruler

Division of roles, as stated by the owner: key levels and time provide the targets; the shape contributes to the probability and provides the expected path to the targets.

How the design implements that, and its limit: target odds always have a baseline from distance and remaining volatility (Tier A). The shape adds to those odds only to the extent Tier B shows it does. If Tier B fails, targets, timing, and conditional paths are still produced, on the baseline alone, and are labeled that way.

Target levels. A target must be fixed by 06:30 and unchanged through the session.

- Overnight high and overnight low: the extremes of the session from the prior session close (14:00) to 06:30; in practice from the 15:00 reopen. Computed from price data. The RTH open lies inside the overnight range, so one target sits above the open and one below (or at it), which makes the touched-first comparison natural.
- Prior cash session high, low, and close: the cash session is 06:30 to 13:00, as in the owner's NQ Levels Context study (ID 20 on the 5-minute chart).
- 5-day profile point of control, value area high, and value area low. Resolved in v0.16: the owner's study defines the 5-day profile as five sessions including the current one, so its levels move during the session and cannot be targets as defined. The owner chose a frozen version: the volume profile of the five completed sessions before today. A session is the full trading day (15:00 the day before to 14:00), price rows are 4 ticks as in the owner's study, and the value area holds 70 percent of volume (the 70 percent is our assumption; the study's own setting was not read).
- All of these are computed from tick data, from earlier sessions in the same contract, so prices are never mixed across a roll.
- Levels that form or move after the open (developing value area, intraday key levels from the Sierra indicator) are excluded as targets. The opening range may be added as a target once it completes, effective from the bucket after completion.
- A level already touched in the current session is marked touched with its time and dropped from the table.

Ruler (optional). The Square of 9 grid may be drawn on the shape view as a fixed coordinate grid. It is not a target set. It is usable only with an anchor fixed before the open and held for the session; a grid recalculated bar by bar is always near price and cannot be tested. Whether its lines carry information is tested in diagnostic 14.3 against the same grid shifted by a random offset.

Scheduled event times are drawn on the time axis.

## 9. Expected results and known limits (unconfirmed until tested)

- Tier A is expected to pass. Tier B is uncertain and, if it passes, small. Tier C is more likely to fail than pass. These expectations rest on the prior art in Section 13, not on any test of the owner's data.
- The shape display will look increasingly decisive through the session whether or not there is any skill (Section 6). The dashboard must show Tier B skill by bucket next to it so the two are not confused.
- Roughly 252 sessions per year. Event-specific behavior (for example FOMC days, about 8 per year) stays poorly estimated for years.
- Structural change (growth of zero-days-to-expiry options, margin and tick changes) limits how far back history remains comparable. Skill is reported by year to expose decay.
- The volatility pattern across the session is robust and will be captured well. That is band width, not direction, and should not be mistaken for directional skill.

## 10. Plan

1. Spec (this document): owner review.
2. Data layer: ingest Sierra intraday data, build session paths and the volatility scale. Blocked on a data sample and the RTH close definition.
3. Diagnostics 14.1 (scaling), 14.2 (spectrum), and 14.4 (wavelet) first: they are cheap and give an early read on whether Tier B has anything to find. Then the shape basis, null model, and the 15-minute updater with the unconditional prior. Score Tier A.
4. Score Tier B by bucket and year. Project gate: owner decides on continuing directional work.
5. Pre-open prior (Section 5), including the point-in-time event calendar and higher-timeframe phase. Score Tier C; keep the conditional prior only if it helps.
6. Event handling refinements for in-session releases. Diagnostic 14.3 (touch-map difference), if a clean level history is available.
7. Visualization: path with bands, live shapes and position, Tier B skill by bucket, reference points, calibration dashboard.
8. Live operation: read-only feed from Sierra of 1-minute bars, driving the target table each minute and the shape model at each bucket close.

The event calendar moves from step 2 to step 5: it is not needed until the pre-open prior is built.

## 11. Architecture

Python is the source of truth. Planned modules: ingest, path builder, calendar store, basis, prior, updater, null model, scorer, visualization. Any spreadsheet is an export.

## 12. Open items

1. Resolved: session is 06:30 to 14:00 Pacific (confirmed again by the owner on 2026-12-20, after the expected-move log in the Sierra folder was found to use 06:30 to 13:00).
2. Resolved: data comes from the owner's Sierra Chart tick files, read in place.
3. Normalization: realized volatility is in use; owner has not asked for an implied measure.
4. Resolved: usable history is 494 sessions, 2024-12-12 to 2026-12-17, tick data (Section 16.7).
5. Resolved in v0.16: 5-day levels are the profile of the five completed sessions before today (Section 8).
6. Resolved: the tick files include the overnight session.
7. Square of 9 settings: anchor, angle steps, scaling, touch tolerance (optional).
8. New: front-contract files for August to mid-December 2024 are not in the Sierra folder, so those months could not be used. Downloading the NQU24 and NQZ24 contracts in Sierra would add about 80 sessions.
9. Resolved in v0.15: fat-tailed baseline (Section 16.8).

10. New: for the first days after a roll into a contract with fewer than five sessions of data in the Sierra folder, the 5-day levels are unavailable. This affects 2 of 244 scored sessions, including 2026-12-16 and 2026-12-17 (the NQH27 file begins 2026-12-15). Carrying the previous contract's profile across the roll is not built.
11. New: the owner's bracket prices are not in the chart export; position size and average price are. Reading a working target and stop automatically needs an addition to the export study.

## 13. Prior art (search run 2026-12-20)

Method: web search of abstracts, repository listings, and vendor pages. Full texts were not read. Each entry states how far it was verified. Entries marked "not verified this session" come from general knowledge and should be checked before being relied on.

### 13.1 Academic work closest to this design

| Work | What it does | Reported result | Verification |
|---|---|---|---|
| Kokoszka and Reimherr, "Predictability of shapes of intraday price curves," Econometrics Journal 16(3), 2013, pp. 285-308 | Functional data framework for testing whether intraday price curve shapes are predictable | A small study of large US corporations found the shapes were not predictable | Abstract (Penn State repository) |
| Shang, "Forecasting intraday S&P 500 index returns: a functional time series approach," Journal of Forecasting 36(7), 2017, pp. 741-755 | Treats each day's intraday curve as one function; forecasts next-day curve; dynamic updating revises point and interval forecasts as the day's data arrive; 5-minute S&P 500 data | Accuracy figures not seen | Abstract and listing only; full text restricted |
| Kokoszka and Zhang, Statistical Modelling 12(4), 2012 | Functional regression on cumulative intraday return curves | Complex functional models did not beat a simple model | Search summary of abstract |
| Shang and Ji, arXiv 2305.16531 (2023) | Sieve bootstrap interval forecasts with dynamic updating, 5-minute cumulative intraday returns, S&P/ASX All Ordinaries | Not seen | Listing only |
| Gao, Han, Li and Zhou, "Market intraday momentum," Journal of Financial Economics 129(2), 2018, pp. 394-414 | First half-hour return (from prior close) predicts last half-hour return; S&P 500 ETF, 1993-2013 | Predictive R-squared 1.6 percent; out-of-sample R-squared 1.2 percent; stronger on high volatility and volume days | Abstract and listings |
| Rosa (US equities; citation details not captured) | Overnight return predicting last half-hour | Predictability disappears in the out-of-sample period | Search summary only |
| Mesfin, "A Validated Volatility-Volume-Gap Classifier for Regime Identification in MNQ Intraday Data," arXiv 2605.11423 (2026) | Classifies Micro Nasdaq-100 futures days from overnight gap, first 30-minute return, and relative volume; 947 days of 5-minute data, 2021-2025; expanding-window thresholds | Finds a small set of days with morning continuation then late reversal; best trading configuration failed year-stability criteria; author frames it as descriptive, not predictive; about 40 positive days in four years | Abstract and secondary summaries; specific figures from secondary summaries |
| Andersen and Bollerslev (1997), intraday volatility periodicity | U-shaped intraday volatility pattern | Robust | Not verified this session |

Unread leads surfaced by the search: arXiv 2610.16311 ("Measuring intraday return-shape geometry with modified Brownian motion"); arXiv 1508.04900 (intraday market states by temporal clustering, with an online detection scheme).

### 13.2 Practitioner tools with overlapping intent

| Tool or approach | Overlap | Gap versus this design | Verification |
|---|---|---|---|
| Ehlers sine wave and Hilbert transform cycle indicators (many TradingView implementations) | Reports a cycle phase in real time | No out-of-sample evidence found; vendor pages note results depend on parameter tuning | Search found only platform script pages |
| Hurst cycle analysis, Sentient Trader | Cycle phase across nested timeframes | Evidence not searched | Not verified this session |
| Market Profile day types (Dalton) | Named session shapes | Discretionary; no calibrated probabilities during the session | Not verified this session |
| Edgeful | 150-plus statistical reports for futures including NQ: gap fills, opening-range breakouts, by session and weekday | Raw historical frequencies over short lookbacks (examples cite 6 months); no path forecast, no null comparison | Vendor site and blog |
| Seasonality charting (Seasonax, platform average-day overlays) | Mean historical path | No conditioning on today's path, no updating | Not verified this session |

### 13.3 What was not found

- A product or paper that gives a probability over session shapes at the open for NQ, updates it through the session, and reports calibration against a random-walk null. Absence in a brief search is not proof of absence. Proprietary desk tools would not be visible.
- A replication of the first/last half-hour effect specifically on NQ futures.

### 13.4 Implications for this spec

1. The method in Sections 4 to 6 is established (Shang 2017 and follow-on work). Step 3 should implement the published approach, not a new one.
2. The most directly relevant academic test (Kokoszka and Reimherr 2013) found shapes not predictable in its sample. The closest NQ-family study (Mesfin 2026) found describable structure that did not survive as a stable signal. The gate in Section 7 is therefore more likely to fail than pass at 09:30. Section 9's expectation stands and is, if anything, optimistic.
3. The best-documented directional effect has an out-of-sample R-squared near 1 percent, with at least one study reporting it vanishing out of sample. First half-hour return and overnight gap should be inputs, with that size of effect as the benchmark for what "skill" looks like.
4. The 15-minute updater is the part with published method support and the weakest dependence on open-time predictability. v0.3 makes it the primary deliverable, with the open forecast secondary.
5. Qualification added in v0.3: the updater's directional content faces the same random-walk null as the open forecast. Identifying the full-day shape more confidently as the day goes on is not skill (Section 6). Only the calibrated bands and position display (Tier A) are expected to hold regardless.

## 14. Diagnostics

These are not deliverables. Each answers one question cheaply and is reported with its null comparison. None changes a tier's pass threshold.

### 14.1 Scaling test (plan step 3)

Question: do NQ moves persist or reverse more than a random walk's would?

- Variance ratios of normalized returns at 15, 30, 60, and 120 minutes, within RTH sessions only, overall and by time of day. A ratio above 1 indicates persistence, below 1 reversal.
- Hurst exponent estimate as a cross-check, with the caveat that small-sample Hurst estimates are biased upward.
- Null: sign-randomized surrogates (each return's sign flipped at random), which keep every move's size and the volatility pattern and destroy directional dependence. 1,000 surrogates; report where the observed statistic falls.

### 14.2 Spectrum check (plan step 3)

Question: is there harmonic structure in direction, or only in the size of moves? This tests the owner's "fundamental and overtones" framing directly.

- Series A (direction): 15-minute returns, normalized by V. Series B (magnitude): their absolute values.
- Spectra are computed two ways: within session (30 points, periods from 30 minutes to one session), and across sessions with RTH sessions concatenated and overnight gaps excluded (periods of one session and its harmonics, plus multi-day periods up to 20 sessions).
- Null for Series A: the sign-randomized surrogates from 14.1, giving a 99 percent band at each frequency. A peak counts only if it exceeds the band after correction for the number of frequencies examined.
- Persistence test: a spectral peak is not enough. For each shape component (Section 4), measure whether its score on one day predicts its score on the next, and whether the first half of a session's score predicts the second half's. A note has overtones that persist; noise does not.

How results will be read:

| Series A (direction) | Series B (magnitude) | Reading |
|---|---|---|
| Flat, inside the surrogate band | Sharp peaks at one session and its harmonics | Expected result. Harmonic structure exists in volatility only. Supports Tier A; no support for Tier B from this check. |
| Peaks outside the band, persistence test passes | Any | Directional harmonic structure exists. The peaks' frequencies become candidate inputs for Tier B, confirmed on held-out years before use. |
| Peaks outside the band, persistence test fails | Any | Structure in the average only. Not usable for forecasting a single session. |

Expectation (unconfirmed until run): the first row. The standard model of intraday volatility seasonality (Andersen and Bollerslev) is a sum of sine and cosine terms; that attribution is from general knowledge and was not verified in the Section 13 search.

### 14.4 Wavelet diagnostic (plan step 3)

Question: at which time scales, and at which times, is there structure beyond a random walk? The spectrum check (14.2) reports which rhythms exist on average over the whole history. This reports when each was active, and is the mathematical form of the owner's zoom-in, zoom-out view.

Inputs: the same two series as 14.2. Series A (direction): 15-minute returns normalized by V. Series B (magnitude): their absolute values. Transforms are applied to returns, not to price levels.

Part 1: wavelet variance by scale.
- Maximal-overlap discrete wavelet transform (no power-of-two length requirement), Haar filter as default with a longer filter as a robustness check.
- Within-session scales: 15, 30, 60, and 120 minutes. Across-session scales (RTH sessions concatenated): 1, 2, 4, 8, and 16 sessions.
- For Series A, a random walk gives equal variance per scale. Departures indicate persistence or reversal at that scale. This cross-checks the variance ratios in 14.1.
- Reported with the band from the sign-randomized surrogates of 14.1.

Part 2: time-by-scale map.
- Continuous wavelet transform (Morlet) of each series, time across and scale up the side, from 30 minutes to 20 sessions.
- Only features that exceed the 99th percentile of the surrogate distribution are displayed, with false-discovery control across the map. Everything else is blanked. The unfiltered map is not shown, because a random walk's map is full of apparent structure.
- Masked regions: the edge zones at the start and end of the data. As built in v0.12, coefficients that span an overnight break are not blanked, which departs from the v0.6 wording. Reason: the reference series are joined across the same breaks, so a break cannot create a false feature, and blanking would remove every scale between about two hours and one session.
- Window average (added in v0.12): beside each map, the ratio to the reference averaged over the whole window at each time scale, with the range a random series produces. A steady rhythm lifts every cell slightly and no cell enough to clear the per-cell test, so it appears here and not in the map.
- Event overlay: scheduled release times are marked, so structure that appears only around events can be separated from structure that is always present.

Part 3: cross-scale link.
- Magnitude: does slow-scale activity (1 to 16 sessions) predict fast-scale activity (15 to 120 minutes) on later days? Expected yes; this is volatility clustering across scales and feeds the Tier A bands.
- Direction: does the sign of the slow-scale component predict the sign of fast-scale moves on later days? This is the direct test of "overtones emitted from the fundamental" for direction. Scored out of sample against the surrogates.

How results will be read:

| Finding | Reading |
|---|---|
| Series A flat by scale, map blank after filtering; Series B strong at one session and linked across scales | Expected result. Multi-scale structure exists in volatility only. Improves Tier A; no support for Tier B. |
| Series A departs from flat at specific scales, confirmed on held-out years | Persistence or reversal at those scales. Those scales become candidate inputs for Tier B. |
| Series A features appear only around scheduled events | Structure is event-driven. Supports event handling (plan step 6) and the event tags in Section 5, not a standing rhythm. |
| Direction cross-scale link passes out of sample | The higher-timeframe phase input of Section 5 is supported and moves earlier in the plan. |

Expectation (unconfirmed until run): the first row.

### 14.3 Level touch-map difference (plan step 6, optional)

Question: do the target levels (Section 8) attract or repel price beyond what distance alone explains? This decides whether level identity is admitted as a model input, beyond its role as a target.

- Grid: 15-minute bucket by level. One mark per level per bucket per session if the bucket's range touched the level.
- Two views: rows by level identity (when in the day each named level is touched), and rows by normalized distance from the open (expected to show a widening cone under the null).
- Only the difference is shown: observed touch frequency minus the frequency for placebo levels at the same normalized distance. The raw map is not displayed, because a random walk produces a funnel shape in it.
- Coarse-grained views (pooling buckets and sessions) are compared against the scaling expected of a random walk; departures are the finding.
- Inference counts sessions, not marks, because marks in consecutive buckets are linked. Significance by permutation of level placement, 1,000 draws.
- Extension: record the return over the following one and four buckets after each first touch, against the same placebo comparison, to connect the map to direction.
- Level history: overnight high and low and 5-day levels are computed from price data, so no indicator export is needed. The price history must include the overnight session.
- Square of 9 variant (only if the owner supplies anchor, angle steps, scaling, and touch tolerance): same difference map, with the placebo being the same grid shifted by a random offset.

## 15. Deferred options

Considered only after Tier B is scored, and only if price alone falls short.

1. Pooling ES with NQ. Roughly doubles the sample for structure the two share. Requires ES history and, for 14.3, the indicator's levels on ES. The owner originally scoped NQ only.
2. Non-price inputs: volume, market breadth, options positioning. Evidence for any single input is mixed and was not reviewed in Section 13. Each would be admitted only on out-of-sample improvement, and each adds a data dependency.

On data granularity: finer bars improve volatility estimates but do not improve directional estimates, whose precision depends on the number of sessions. Tick data is therefore not a route to Tier B.

## 16. Build status (2026-12-20)

Built in Python in this repository and tested on simulated sessions only. No real market data has been used. Nothing below is evidence about NQ.

| Component | Spec section | Module | State |
|---|---|---|---|
| Session definition, Pacific clock | 1 | `itpe/config.py` | built |
| Simulated sessions (random walk with volatility pattern; optional injected momentum) | test fixture | `itpe/sim.py` | built |
| Volatility scale, intraday profile, normalized paths | 2 | `itpe/paths.py` | built |
| In-session volatility update | 6 | `itpe/paths.py` | built |
| Random-walk baseline; touch probabilities by formula and by simulation | 7 | `itpe/null.py` | built |
| Target table: touch by window, arrival time, first touched, path if reached | 6 | `itpe/null.py` | built, on the baseline only |
| Tier A calibration test for the target table | 7 | `itpe/calibration.py` | built |
| Descriptive shapes and predictive model | 4 | `itpe/shape.py` | built |
| 15-minute updater: expected path, 50 and 90 percent bands, close-above odds, range used, shape scores | 6 | `itpe/shape.py` | built; runs at bucket closes only |
| Tier A band coverage and Tier B skill, by update time and by year | 7 | `itpe/scoring.py` | built |
| Scaling test | 14.1 | `itpe/diagnostics.py` | built |
| Spectrum check and persistence test | 14.2 | `itpe/diagnostics.py` | built |
| Wavelet variance by scale | 14.4 part 1 | `itpe/diagnostics.py` | built |
| Target table driven by the shape model, at any minute | 6 | `itpe/shape.py` (`simulate_minutes`) | built |
| Shape contribution to target odds, scored against the baseline | 7 | `itpe/calibration.py` | built |
| Session view (visualization) | 10 | `itpe/viz.py`, `itpe/templates/session_view.html` | built on simulated data; no live feed |
| Abstention rule and its scoring | 6, 7 | `itpe/abstain.py` | built |
| Band-width fix (weakness 2 in v0.9) | 4, 6 | `itpe/shape.py` | built |
| Named archetypes (trend day, reversal day) as a presentation layer | 4 | | not built; shape scores are reported instead |
| Pre-open prior, event calendar, higher-timeframe phase, Tier C | 5 | | not built |
| Wavelet time-by-scale map, window average, and cross-scale link | 14.4 parts 2, 3 | `itpe/wavelet.py` | built |
| Structure diagnostics page | 10, 14.4 | `itpe/viz.py`, `itpe/templates/diagnostics.html` | built on simulated data |
| Sierra data reader (.scid tick files to one-minute sessions, with overnight high and low) | 2, 8 | `itpe/sierra.py` | built; run on the owner's files |
| Real-data validation run | 7, 14 | `scripts/run_real_validation.py` | built; first run recorded in 16.7 |
| Overnight range in the volatility forecast | 2, 16.3 | `itpe/paths.py` | built; small gain on real data |
| Empirical baseline (fat-tail fix): bands, target table, trade check | 6, 7, 16.8 | `itpe/empirical.py` | built; run on real data |
| Prior cash session and frozen 5-day profile levels | 8, 16.9 | `itpe/sierra.py` | built; run on real data |
| Touch-map difference, Square of 9 ruler | 14.3, 8 | | not built |
| Live mode: page kept current from Sierra's tick files during the session | 10, 16.10 | `itpe/live.py`, `scripts/live.py`, `Start ITPE Live.bat` | built; replayed on real data; not yet observed through a full live session |
| Target-odds calibration chart (stated odds against what happened) | 10 | session view | built |
| Target and stop check (user-entered levels, no-edge odds) | 6, 10 | session view | built |

Automated tests: 52, all passing (`python -m pytest`). Full report: `python scripts/run_sim_validation.py`.

### 16.1 Baseline, target table, and diagnostics (2,500 simulated sessions; 500 to fit, 2,000 scored)

- Diagnostics on a pure random walk reported no directional structure (family-wise p of 0.98 for variance ratios, 0.97 for wavelet variance, 0.10 for the direction spectrum) and found the daily rhythm in magnitude (p of 0.002).
- With momentum of 0.08 injected into 15-minute returns, the variance ratio and wavelet tests detected it (p of 0.002). The direction spectrum was weaker (p of 0.058).
- Target table calibration, overnight high and low, touch by close: largest gap between stated and realized frequency 4.9 points across deciles, against the 5-point threshold. Touch within 60 minutes: 4.6 points.
- The in-session volatility update improved the Brier score (0.1414 with, 0.1469 without).
- Formula and simulation engines agreed within 0.7 points on four test cases.

### 16.2 Shape model, updater, and abstention (3,000 simulated sessions per case; 1,000 to fit, 2,000 scored, treated as 8 years of 250)

| Case | Shrinkage weight chosen | 50% band coverage, range over 30 update times | 90% band coverage | Tier B | Path skill at 07:00 / 13:30 | Abstention: lean shown |
|---|---|---|---|---|---|---|
| Random walk | 0 (model equals the baseline) | 0.490 to 0.520 | 0.892 to 0.908 | no pass, correctly; skill exactly zero | 0 / 0 | never (0 of 60,000 cases) |
| Momentum 0.08 | 0.2 | 0.485 to 0.516 | 0.887 to 0.912 | pass; significant at 3 of 30 update times; positive in 7 of 8 years | +0.15% / +0.19% | never (0 of 60,000) |
| Momentum 0.25 | 0.75 | 0.470 to 0.507 | 0.881 to 0.899 | pass; significant at 30 of 30; positive in 8 of 8 years | +2.2% / +4.6% | 15.3% of cases; right 57.2% of the time (95% interval 55.3 to 59.1); Brier 0.2429 against 0.2500 for even odds |

What this establishes: the pipeline does not invent skill on a random walk, it finds skill when structure is planted, and the abstention rule stays silent unless the evidence is strong. What it does not establish: anything about NQ.

- On the random walk the descriptive shapes still came out with 0, 1, 2, and 3 bends, with the first explaining 80 percent of path variance. This is the Section 3 warning shown in practice.
- A planted effect of 0.08 (roughly the size of the best-documented real effect) produced path skill of 0.1 to 0.2 percent, significant at only 3 update times with 2,000 scored sessions, no significant skill on direction alone, and no lean ever shown. A real effect of that size would leave the tool as Tier A in practice: it would pass the Tier B gate on paper and still never display a direction.
- With the large planted effect, the rule showed a lean about one time in seven and was right 57 percent of the time. That is the realistic shape of a good outcome: an infrequent, modest tilt.

Band-width fix. In v0.9 the shape model's bands were too narrow when structure existed (50 percent band coverage down to 0.459 with momentum of 0.25). Cause: both the forecast's centre and its spread came from the shrunk covariance, and shrinking removes variance the data really has at longer horizons. Fix: the centre still comes from the shrunk covariance; the spread is now the spread that forecast leaves in the unshrunk history. Result: worst-case 50 percent coverage moved from 0.459 to 0.470, and 90 percent coverage from 0.869 to 0.881. The 0.470 figure is a 3.0 point gap, at the Tier A threshold and not inside it. The random-walk case is unchanged by construction.

### 16.3 Known weaknesses found so far

1. Target table calibration passes narrowly and the gap is one-sided: high stated probabilities are a few points too high (0.85 stated, 0.80 realized in the worst decile). Two causes identified: the once-per-minute touch correction understates when volatility is high, and the volatility forecast ignores the overnight range. Fix deferred to the real-data phase (1-minute highs and lows; overnight range in the volatility forecast).
2. Shape model bands when structure exists: improved in v0.10 but still marginal. With momentum of 0.25 the 50 percent band covers 0.470 at its worst update time, a 3.0 point gap that sits on the Tier A threshold. The remaining gap is not yet explained; candidates are the in-sample estimate of spread and the volatility multiplier under momentum. With momentum of 0.08 and on the random walk, coverage is within 2 points.
3. The half-to-half persistence test has low power against short-lived momentum: on one 900-session sample with momentum of 0.25 it returned p of 0.54. The scaling test is the reliable detector for that kind of structure. The persistence test remains useful for the question it was built for (do shapes carry from one day to the next, or across the whole session).
4. The abstention rule depends on estimation certainty more than on move size (Section 6). In the 0.08 case this meant no lean was ever shown even though Tier B passed. The multiple of 2 is a choice; lowering it would show more leans with a lower hit rate. It has not been tuned.
5. Simulated touches use 1-minute closes; real data will use 1-minute highs and lows.
6. The simulated process is Gaussian within a session. Real returns have fatter tails and jumps at releases, which will widen calibration gaps until the baseline accounts for them.

### 16.4 Shape-driven target table and session view (v0.11)

Shape-driven target table. Between bucket closes the model conditions on completed buckets, takes the traded part of the bucket in progress as given, and draws the remainder with independent increments (an approximation inside the current bucket only). Minute steps follow the volatility profile and are tied to each bucket's drawn total. Checks on simulated data:

- With the random-walk setting it reproduces the baseline's target odds (differences within simulation noise, under 1 point on the cases checked).
- With momentum of 0.25 planted, target odds move in the direction of the recent move, as they should.
- Shape contribution to targets, momentum 0.25, 400 scored sessions, touch by close for the overnight high and low: Brier 0.1415 for the shape model against 0.1437 for the baseline, a 1.5 percent improvement. The difference is 1.2 standard errors, so it is not significant at this sample size. On the random walk the two are identical by construction.

Session view. `python scripts/build_session_view.py` writes `reports/session_view_simulated.html`, a self-contained page with no external dependencies. It steps through one out-of-sample session at each 15-minute update and shows:

- price so far, the expected remaining path, and the 50 and 90 percent bands;
- the target levels, with the odds of a touch in the next 60 minutes, by 13:00, and by 14:00, the typical arrival time, and which is touched first;
- the route to the nearest untouched target if it is reached (drawn only when the odds are 5 percent or more);
- range used, session elapsed on the volatility clock, close-above odds, and the direction tile, which reads "No edge" unless the abstention rule allows a lean;
- position on the four descriptive shapes;
- walk-forward skill against the random walk and band coverage by update time, so the forecast is always shown next to how far it can be trusted.

Two simulated cases are included: a random walk, and momentum of 0.25 planted so a directional result can be seen. The page is labeled as simulated on every view. An option reveals what happened next in the session.

Limits of the session view as built: it reads precomputed snapshots, not a live feed; snapshots are at bucket closes, so the one-minute target refresh is not shown; the 5-day key levels are absent because their definition is still open; and the targets table scrolls sideways on a narrow phone screen.

### 16.5 Wavelet map, cross-scale link, and calibration chart (v0.12)

Wavelet map. Morlet wavelet power of two series over the most recent 120 sessions, at 40 time scales from 30 minutes to 20 sessions. Direction is tested against sign-randomized copies, magnitude against time-shuffled copies (100 copies each). A cell is shown only if it survives false-discovery control at 5 percent across all assessed cells. `python scripts/build_diagnostics.py` writes `reports/diagnostics_simulated.html`. Results on four simulated cases:

| Case | Direction map | Direction, window average | Slow-to-fast link for direction |
|---|---|---|---|
| Random walk | empty (0 percent of cells) | inside the random range | none (p of 0.38, 0.18, 0.11 at look-backs of 1, 4, 16 sessions) |
| Momentum burst (0.6 in sessions 50 to 64 only) | 2.5 percent of cells; nearly all in sessions 40 to 70 | above the random range from 1 hour up to about 10 sessions | none |
| Steady momentum (0.25 everywhere) | 0.4 percent of cells, scattered | above the random range | none |
| Slow multi-day trend (0.3) | empty | inside the random range | found (p of 0.019, 0.007, 0.001) |

- The magnitude map lights up at multi-day scales in every case (volatility clustering), and the slow-to-fast link for magnitude is strong in every case (correlation 0.6 to 0.7, p of 0.001). This is the expected result: structure in the size of moves.
- Each detector has a blind spot that another covers. The map finds bursts and misses steady effects. The window average finds steady effects. Neither sees a slow trend, which only the slow-to-fast link finds. All three are needed.
- The daily rhythm in the size of moves does not show as a filled band at the one-session scale in the map. It is steady, so it shows in the window average and in the spectrum check (Section 14.2), not cell by cell.
- A burst appears mainly at scales of several sessions, wider than the burst itself. The map shows that something happened and roughly when, not its exact extent.
- Even with a planted trend, the share of 15-minute moves going the slow direction stayed between 50 and 51 percent. A slow tilt that is statistically real is still nearly invisible bar by bar.

Calibration chart. The session view's trust panel now shows stated target odds against realized frequency, with a table view. For the random-walk case it uses the baseline formula on all 2,000 unseen sessions (11,246 cases); the largest gap is 2.7 points. This is better than the 4.9 points in Section 16.1 because this run fits on 1,000 sessions, not 500; the one-sided pattern noted there is smaller but not re-examined. For the planted-momentum case the chart assesses the shape-driven odds by simulation on 500 unseen sessions.

### 16.6 Target and stop check (v0.13)

The session view has a panel where the user enters a target price and a stop price on opposite sides of the current price, and a time limit (next 60 minutes, by 13:00, or by 14:00). It reports:

- the odds the target is touched first, the stop is touched first, or neither by the time limit;
- the typical arrival time at the target when it comes first;
- reward, risk, and their ratio in points;
- the average result when neither is touched.

The target and stop are drawn on the price chart. The panel updates as the time slider moves, so the decay of the odds through the session can be seen.

What the odds are. They come from the random-walk baseline only: distance, time left, the intraday volatility profile, and the in-session volatility update. They deliberately ignore the shape model and any lean. Under that baseline the expected result of any target-and-stop trade is zero before costs, so the target-first figure is the break-even bar: a trade pays only if the user's own read makes the target come first more often than that.

How it is computed. The page runs the baseline itself in the browser (8,000 simulated one-minute paths, fixed seed), from the session's volatility scale, the profile, and the volatility multiplier stored with each snapshot. It is the one calculation not done in Python, because it has to respond to typed input.

Cross-check against the Python engine: four cases (long and short, three time limits, 40,000 paths each side) agreed within 0.6 points on every probability.

Limits: it uses snapshots at 15-minute updates, not the current minute; touches are checked on one-minute closes, as elsewhere in the simulated build; costs and slippage are not included; and it has only been run on simulated sessions.

### 16.7 First run on real NQ data (v0.14, 2026-12-20)

Source. The owner's Sierra Chart tick files (`D:\SierraChart\Data`, 18 usable NQ futures files, read-only). Confirmed from the files: 494 sessions from 2024-12-12 to 2026-12-17, each 06:30 to 14:00 Pacific with its overnight segment. For each date the contract file with the most session volume was used. 103 dates were skipped and are listed in the run report: sparse data from August to mid-December 2024 (the front contracts for that period are not in the folder), exchange holidays and half days, two dates with no overnight trades, and 2026-12-18 (incomplete).

Design of the run. One split: fitted on the first 250 sessions (to 2025-12-16), scored on the remaining 244 (from 2025-12-17). This is a single split, not a rolling walk-forward. Diagnostics use all 474 sessions that have a volatility forecast, so they are not out-of-sample tests.

These are our calculations on the owner's data. They have not been checked against any other source.

Findings.

1. No usable directional structure. The shape model chose a shrinkage weight of zero, so it is the random-walk baseline. Tier B is not passed and no lean was shown in any of 7,320 cases. The scaling test and the wavelet variance test are inside the random range at every scale (family-wise p of 0.71 and 0.43). The direction wavelet map is effectively empty (0.03 percent of cells). The descriptive shapes came out with 0, 1, 2, and 3 bends and the first explains 84 percent of path variation, as on simulated noise.

2. Bands are miscalibrated in the middle: Tier A is not met for the 50 percent band. Coverage of the 50 percent band is 0.44 at the open and then 0.51 to 0.73 through the session (mean 0.60), against a 3-point tolerance. The 90 percent band covers 0.89 to 0.95 (mean 0.93). Cause: real 15-minute returns are fat-tailed (kurtosis of 9.2 after standardizing, against 3 for the Gaussian the baseline assumes). With the right variance but the wrong shape, the central band is too wide and the far tails too thin. This was the limitation predicted in 16.3 item 6. Fix: draw the baseline's innovations from the empirical standardized returns, or a Student-t fitted to them, in place of the Gaussian. Not built.

3. Target odds are usable and their calibration is inconclusive at this sample size. Overnight high and low, touches read from one-minute highs and lows, 1,457 cases from 244 sessions:

| Test | Brier | Largest gap across deciles (bins of 30 or more) |
|---|---|---|
| Touch by close, trailing volatility forecast | 0.1142 | 10.5 points |
| Touch by close, overnight range added to the volatility forecast | 0.1132 | 10.4 points |
| Touch within 60 minutes, overnight range added | 0.0779 | 4.5 points |
| Reference: one fixed guess for every case | 0.1951 | |

The by-close gap exceeds the 5-point Tier A threshold. Bins hold 50 to 130 cases, where sampling error alone is about 4 to 6 points, so the threshold cannot be judged at this size. The pattern is the one seen in simulation: stated odds between 0.6 and 0.9 are a few points too high (0.85 stated, 0.74 to 0.79 realized), while odds below 0.6 track well. The fat-tail fix in finding 2 is expected to bear on this. The overnight range adjustment has a real relationship (slope 0.42; forecast error sd falls from 0.395 to 0.345) and a small effect on the odds.

4. Structure in the size of moves is strong, as expected. The magnitude spectrum has 11.5 times the reference power at the daily rhythm. The first hour carries 33 percent of session volatility and the last 30 minutes about 1 percent. Activity over the previous 1, 4, and 16 sessions correlates 0.65, 0.63, and 0.54 with the next session's (p of 0.001 each).

5. Three directional signals appeared in the all-sample diagnostics and none is established.
   - First half of the session against the second half: correlation +0.11 (p of 0.009). Split by period it is +0.17 in the first 230 sessions and 0.00 in the last 244.
   - One session's direction against the next: correlation -0.12 (p of 0.006 to 0.013 depending on the test). Split by period it is -0.25 and then +0.04.
   - The direction spectrum flagged the 30-minute alternation frequency at 3.8 times the reference (family-wise p of 0.001). The scaling test at 30 minutes does not confirm it, and it is unexplained.
   The first two do not hold in the more recent half of the data. About ten tests were run, so one or two results at the 1 percent level are not surprising. None is used by the model.

6. The post-cash segment (13:00 to 14:00) is very quiet: the last 30 minutes hold about 1 percent of session volatility. Forecasts made after 13:00 have almost nothing left to forecast.

Reading against the expectations in Section 9. Tier A was expected to pass: it does not yet, for a known and fixable reason. Tier B was expected to be uncertain and small: it is absent in this sample. Tier C was not run.

Limits of this run. 244 scored sessions give little power: Section 16.2 showed an effect the size of the best-documented one is barely detectable with 2,000. The Tier B rule about holding across periods could not be applied meaningfully (one block of 125). Results are for one split.

Outputs on the owner's computer, in `D:\SierraChart\ITPE`: `data/nq_sessions.npz` (the built sessions), `reports/real_validation.txt`, `reports/session_view_nq.html` (session of 2026-12-17), `reports/diagnostics_nq.html`. None of these is committed to the repository.

### 16.8 Fat-tail fix: the empirical baseline (v0.15, 2026-12-21)

What changed. The Gaussian baseline had the right spread and the wrong shape (16.7, finding 2). The new baseline uses history in place of the bell curve. To forecast the rest of today from a given minute, it takes what each session in a pool of past sessions did from that minute to its close, rescales each to today's volatility, and uses each in both directions. Using each path in both directions keeps the baseline free of any directional view: its expected remaining path is exactly flat and its odds of closing above the current price are exactly one half.

Rescaling. The slow part is the ratio of the two sessions' volatility forecasts. The fast part compares how active each session had been so far, relative to its own forecast, and carries a fitted share of that gap forward: on NQ about 0.80 at 07:00 rising to 0.92 at 13:30. Before the first update the overnight range is used the same way, with a share of 0.42. A hot morning therefore widens the rest of the day by less than in proportion.

For live use the pool is the most recent 200 sessions. This is the "historical trajectory matching" named in the original brief, applied to volatility and not to direction.

Where it is used. Bands, the target table, the route to a target, the trade check in the session view, and the calibration chart, whenever the shape model reduces to the baseline. If a shape model with real structure is ever fitted, its own simulation is still Gaussian; combining it with the empirical baseline is not built.

Results on real NQ data. Same data and split as 16.7: 244 scored sessions from 2025-12-17. These are our calculations on the owner's data, not checked against any other source.

| Baseline | 50% band, mean coverage | 50% band, by update time | 90% band, mean | 90% band, by update time |
|---|---|---|---|---|
| Gaussian (16.7) | 0.605 | 0.441 to 0.730 | 0.926 | 0.888 to 0.946 |
| Empirical, pool fixed at the first 250 sessions | 0.540 | 0.488 to 0.607 | 0.920 | 0.857 to 0.952 |
| Empirical, pool growing with time | 0.525 | worst gap 8.3 points | 0.913 | worst gap 4.3 points |
| Empirical, most recent 200 sessions (adopted) | 0.506 | 0.455 to 0.543 | 0.902 | 0.869 to 0.924 |

- With the rolling pool, mean coverage is 0.506 (95 percent interval 0.483 to 0.528) for the 50 percent band and 0.902 (0.886 to 0.917) for the 90 percent band. At no update time is 0.50 outside its 95 percent interval.
- The path forecast scores 1.1 percent better than the Gaussian baseline.
- Why the fixed pool was not enough: the fitting year (December 2024 to December 2025) had more varied volatility than the scoring year (spread of the volatility surprise 0.39 against 0.33), so a pool frozen in the first year drew bands that were too wide for the second. Recent history fits better.

Tier A band test. Section 7 asks for coverage within 3 points at every update time. The worst gaps are 4.5 points (50 percent band) and 3.1 points (90 percent band), so the test as written is not met. With 244 sessions the sampling error at a single update time is about 2.2 points, so 30 update times cannot all be held within 3 points even by a perfectly calibrated forecast. The test cannot be decided at this sample size. What can be said: no update time differs from target by more than chance allows, where under the Gaussian baseline most did.

Target odds (overnight high and low, 1,457 cases).

| Baseline | Touch by close: Brier | Stated 60% or more: stated against realized | Touch within 60 minutes: Brier |
|---|---|---|---|
| Gaussian with overnight range | 0.1132 | 0.776 against 0.738 | 0.0779 |
| Empirical, rolling pool | 0.1125 | 0.766 against 0.747 | 0.0790 |

- Overall the stated and realized rates match (0.264 against 0.266).
- The overstatement of high odds is about halved, from 3.8 points to 1.9.
- The fix did not materially change the accuracy of the target odds: by-close is slightly better and 60-minute slightly worse, both within noise. The largest gaps by decile remain 7 to 9 points on bins of 30 to 140 cases, which is the size sampling error alone produces. Target-odds calibration is still inconclusive at this sample size.

Method caution. Three pool designs were compared on the same 244 scored sessions and the best was adopted. That is a choice made on the scored data. The rolling pool also has a reason independent of the result (recent volatility conditions are more relevant), but its reported coverage is somewhat flattering until it is confirmed on sessions not used for the choice. New sessions accrue daily and will provide that check.

On simulated data. Where the Gaussian baseline was already correct, the empirical baseline is equally well calibrated (mean coverage 0.499 and 0.904) and scores the same. One weakness: at the last one or two update times of the simulated session, coverage of the 50 percent band dipped to about 0.41 to 0.44. This did not appear on real data (0.49 to 0.50 there) and is not explained.

The in-page trade check now runs the empirical baseline: the pool is embedded in the page and each session is replayed in both directions. It is exact, with no random draws, and matched the Python engine to four decimal places on four cases.

Outputs on the owner's computer were rebuilt: `reports/session_view_nq.html`, `reports/diagnostics_nq.html`, `reports/real_validation.txt` in `D:\SierraChart\ITPE`.

### 16.9 Extended target set on real NQ data (v0.16, 2026-12-21)

What was read on the owner's computer (read-only). The 5-minute chart's export from the IndicatorStackExport study (ID 15): 176 daily files from 2026-09-01, 407 columns, 34 studies. Confirmed from its description file: the session is 06:30:00 to 13:59:59 Pacific with the evening session from 15:00; the NQ Levels Context study (ID 20) draws the owner's key levels but exports no level values; four studies are excluded from the export by the owner's settings (Initial Balance, Square of 9, High/Low for Time Period, Horizontal Lines); position size, average price, and open profit are exported, working order prices are not.

Levels added, all fixed by 06:30: prior cash session high, low, and close; 5-day point of control, value area high, and value area low (definitions in Section 8).

Cross-check against the owner's chart. On two dates with both sources, the computed 5-day point of control matches the chart's 5-day volume profile study to within half a point (28,350.38 against 28,350; 29,780.37 against 29,780). The value area bounds differ by 25 to 225 points, as expected: the chart's profile includes the current session and uses wider price rows. The computed prior cash high matches the chart's previous-day high on the dates where that high fell in cash hours.

Calibration with all eight levels. Same data, split, and rolling pool as 16.8. Our calculations on the owner's data, not checked against any other source.

| Test | Cases | Brier | Largest gap across deciles |
|---|---|---|---|
| Touch by close | 6,880 | 0.0800 | 5.3 points |
| Touch within 60 minutes | 6,880 | 0.0489 | 5.7 points |

By level, touch by close:

| Level | Cases | Mean stated odds | Came true |
|---|---|---|---|
| Overnight high | 720 | 0.285 | 0.285 |
| Overnight low | 737 | 0.244 | 0.247 |
| Prior cash high | 798 | 0.219 | 0.217 |
| Prior cash low | 904 | 0.171 | 0.170 |
| Prior cash close | 760 | 0.245 | 0.243 |
| 5-day point of control | 951 | 0.130 | 0.117 |
| 5-day value area high | 998 | 0.132 | 0.108 |
| 5-day value area low | 1,012 | 0.116 | 0.091 |

Findings.

1. With about five times the cases, calibration is tighter: the largest gap falls from 8.9 points to 5.3, against the 5-point threshold. The cases are not independent (eight levels on the same session share one outcome path), so the improvement is real but smaller than the case count suggests.

2. The overnight and prior cash session levels are touched exactly as often as distance, time, and volatility predict: stated and realized rates agree to within 0.3 points for all five. On this measure these levels neither attract nor repel price. A level's odds are what any price at that distance would have.

3. The 5-day profile levels are touched somewhat less often than predicted: 1.3 to 2.5 points below the stated odds. This could be a mild tendency of price to stall before them, or the baseline overstating the reach of distant levels (these are the farthest levels on average). It is not established which. It accounts for most of the remaining gap in the middle deciles.

4. Finding 2 bears on the original premise that price finds its way to key levels. It does reach them at a predictable rate, and the rate is the one the no-edge baseline gives. This is a touch-by-close measure only. It is not the full placebo comparison of Section 14.3, and it says nothing about what price does after touching a level, which is not built.

The session view lists all known levels in its targets table and draws those near the current price.

### 16.10 Live mode (v0.17, 2026-12-21)

What it does. A program on the owner's computer keeps `reports/live_nq.html` current. At start it reads the whole tick history once (about a minute) to build past sessions, the volatility forecast for today, the pool of the most recent 200 sessions, the session shapes, and the levels fixed before today. After that, every 30 seconds, it reads only the part of the front contract's file since the 15:00 evening open and rewrites the page. The page reloads itself.

What the page shows live. The same session view, with the latest moment at the current minute: price so far, bands to the close, every fixed level with its odds for the next 60 minutes, by 13:00, and by 14:00, the route to the nearest level, range used, and the target and stop check. The slider steps back through today's 15-minute marks. While the slider is at the latest moment the page follows time; moved back, it stays where it was put. A typed target and stop survive the reloads.

Boundaries.
- Read-only toward Sierra Chart. It opens tick files read-only, writes only inside the project folder, and has no code path that reads, sends, or changes orders.
- Direction is not forecast. The tile reads "No edge" at all times, because no usable directional structure was found on NQ (16.7). Bands and odds come from the empirical baseline (16.8).
- The front contract is chosen each cycle as the file with the most volume since the evening open.
- If no trade has arrived for three minutes during the session, the page says so and marks itself stale.
- Before 06:30 it shows a waiting page with the overnight high and low so far. After 14:00 it shows the finished session.
- The trust panel shows the figures from the most recent validation run, not a live recalculation.

Checks made.
- Automated tests on files written for the purpose: the live reader agrees with the full reader; a replayed moment sees no data from after that moment; today is never part of its own history; before-open and after-close states.
- Replay on the owner's real data at 2026-12-17 09:42 Pacific: page built from 493 sessions to 2026-12-16, volatility forecast 1.36 percent, last price 27,560.75.
- Run once at the actual time, 2026-12-20 16:53 Pacific: history of 494 sessions to 2026-12-17, volatility forecast 1.32 percent, state "before the open" for the session of 2026-12-21, last price 28,106.00.

Not yet verified. It has not been watched through a live session. Open risks: how promptly Sierra Chart flushes trades to the tick file (the page can lag by that much), behaviour on a contract roll day, and behaviour on half days. The session of 2026-12-18 is not in the history because its data on file is incomplete (367 of 450 minutes), so the volatility forecast does not reflect that day.

Known gap for the week of 2026-12-21: the 5-day profile levels need five completed sessions of the NQH27 contract on file. Its file begins 2026-12-15, so those levels first appear on the session of 2026-12-22.

