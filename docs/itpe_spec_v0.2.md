# Intraday Trajectory Probability Engine: Specification v0.2 (draft)

Status: draft for review. Supersedes v0.1 in intent; v0.1 is retained unchanged for reference.
Nothing in this document is validated against data. Items marked OPEN block the step named beside them.

## 0. What changed from v0.1

v0.1 modeled ordered touches of externally supplied price levels. v0.2 models the shape of the session path itself and the session's current position on that shape. Levels and temporal markers are reference points drawn on the output and optional model inputs. Nothing depends on them.

Consequence: this is a directional forecast of the remaining session path, and it is scored as one. The original brief excluded directional forecasting; the owner's restated intent (shape and position on the shape) requires it.

## 1. Scope

| Item | Value | Status |
|---|---|---|
| Instrument | NQ futures (CME E-mini Nasdaq-100) | stated by owner, unconfirmed against data |
| Session | RTH only, 09:30 to 16:00 ET | OPEN: confirm close (16:00 vs Sierra's 16:15 default), blocks step 2 |
| Price history | Sierra Chart intraday data, multiple years | unconfirmed: exact span and granularity |
| Resolution | 15-minute buckets, 26 per session; may go finer | stated by owner |
| Normalization | Realized volatility (default) | proposed, owner has not confirmed |
| Reference points | Owner's Sierra indicator levels; scheduled event times | optional, not on the critical path |
| Use | Personal research and decision support | stated by owner |

Out of scope: order execution, position sizing, any output distributed to third parties.

## 2. The object

Each RTH session is one path: 27 points (the open plus the end of each of 26 buckets).

- x(b) = (P(b) - P_open) / V, for b = 0..26, with x(0) = 0.
- V is the session's volatility scale, fixed before 09:30 ET: a forecast of RTH realized volatility from trailing sessions (default: exponentially weighted RTH range or realized volatility over the prior 20 sessions). An option-implied scale can be substituted later and compared on out-of-sample score.
- Bucket closes are taken from 1-minute bars. Bucket high and low are retained so the path's envelope can be drawn, but the shape model works on bucket closes.
- Each session uses the front contract actually traded that day. No back-adjusted series is used.

A higher-timeframe path is built the same way: daily closes over a rolling multi-day window (default 20 sessions), normalized by the same volatility scale.

## 3. The sine-wave idea, and why it is not used literally

The owner's framing is that the session can be read as a wave, with the open at some phase of it. The design keeps the intent and replaces the literal sine for one reason: the dominant shapes of a pure random walk are exactly sine functions (a half-wave drift, then a one-bend, then a two-bend, and so on). Fitting a sine to any price path therefore always succeeds and always returns a phase, on noise as readily as on structure. Wave shapes appearing in the history are not evidence of anything.

What would be evidence: the blend of shapes that a session ends up with is predictable, before the session completes, better than a random walk with the same volatility profile allows. Section 7 tests exactly that.

## 4. Shape basis

- Decompose the history of session paths into a small set of component shapes by functional principal components (default: the first 4 to 6 components, chosen by out-of-sample reconstruction error, not by variance explained in sample).
- Each session is then a vector of scores, one per shape. Expected appearance: component 1 a session-long drift, component 2 a single reversal, component 3 a double bend. These are the "sine components" of the owner's framing.
- A discrete alternative (clustering sessions into named archetypes such as trend, reversal, range) is built alongside for display. The continuous scores are the model's working representation; archetype labels are a presentation layer.
- The basis is fit on the training span only and frozen for each walk-forward fold.

## 5. Prior at the open

At 09:30 ET the model produces a probability distribution over shape scores from information fixed before the open:

- Overnight gap and overnight range, in units of V.
- Prior session's shape scores and close location within its range.
- Higher-timeframe phase: shape scores of the trailing multi-day path (Section 2). This is the slower cycle the intraday path sits inside.
- Scheduled events for the session and their release times (CPI, NFP, FOMC, PCE, GDP, ISM, Treasury auctions, large-cap earnings clusters), from a point-in-time calendar.
- Options calendar (monthly and quarterly expiration).
- Volatility level (V relative to its own history).
- Day of week and month, as weak priors. The fit is run with and without event tags to measure how much apparent seasonality is event clustering.

Default model: regularized linear regression of each score on these inputs, with a residual covariance. Every input is shrunk toward zero effect; an input that does not improve out-of-sample score is dropped.

## 6. Update every 15 minutes

At the end of each bucket b, the observed path x(0..b) updates the distribution over shape scores (conditional Gaussian update given the basis, the prior from Section 5, and the residual noise model). Outputs at each update:

- Expected remaining path x(b+1..26) with 50 percent and 90 percent bands.
- Probability the session closes above the open, and above the current price.
- Archetype probabilities (presentation layer).
- Position: fraction of each live shape already traversed. This is the answer to "where in the wave are we."

Event handling: on sessions with an in-session release, the noise model widens at the release bucket, and the bands are expected to reset there.

## 7. Evaluation and the go/no-go gate

- Walk-forward only. Basis, prior, and noise model are fit on past data and scored on later data.
- Null model: a driftless random walk with the empirical intraday volatility profile. Its forecast of the remaining path is flat at the current price, with bands from the volatility profile.
- Metrics, each reported as skill versus the null, by bucket:
  - Path forecast: continuous ranked probability score of the remaining-path distribution.
  - Direction: Brier score and reliability curve for "closes above current price."
  - Band calibration: realized coverage of the 50 and 90 percent bands.
- Gate (end of step 3): skill versus the null with a confidence interval excluding zero, in at least the 09:30 forecast or the forecasts through 11:00 ET. If skill appears only late in the session, the tool is reported as a shape-elimination aid, not an open forecast, and the owner decides whether to continue.
- Every input and model variant examined is logged, and reported skill is adjusted for the number of comparisons.

## 8. Reference points

- The owner's indicator levels and scheduled event times are drawn on the path chart in normalized coordinates.
- They may be tested as model inputs (for example, distance from the open to the nearest level above and below). They are admitted only if they improve out-of-sample score.
- If levels are used as inputs, the v0.1 requirements apply: timestamped, non-repainting, settings history known.

## 9. Expected results and known limits (unconfirmed until tested)

- Bands at the open are expected to be close to the null's. Directional structure in intraday index futures is weak; the best-documented effect (first half hour predicting the last half hour) is small.
- The tool is more likely to be useful for ruling shapes out as the session progresses than for calling the session at 09:30.
- Roughly 252 sessions per year. Event-specific behavior (for example FOMC days, about 8 per year) stays poorly estimated for years.
- Structural change (growth of zero-days-to-expiry options, margin and tick changes) limits how far back history remains comparable. Skill is reported by year to expose decay.
- The volatility pattern across the session is robust and will be captured well. That is band width, not direction, and should not be mistaken for directional skill.

## 10. Plan

1. Spec (this document): owner review.
2. Data layer: ingest Sierra intraday data, build session paths and the volatility scale, build the point-in-time event calendar. Blocked on a data sample and the RTH close definition.
3. Basis, null model, and prior at the open; walk-forward scoring. Go/no-go gate.
4. 15-minute updater and its scoring by bucket.
5. Higher-timeframe phase input and event handling refinements.
6. Visualization: path with bands, live shapes and position, reference points, calibration dashboard.
7. Live operation: read-only feed from Sierra at each bucket close.

## 11. Architecture

Python is the source of truth. Planned modules: ingest, path builder, calendar store, basis, prior, updater, null model, scorer, visualization. Any spreadsheet is an export.

## 12. Open items

1. RTH close: 16:00 or 16:15 ET (blocks step 2).
2. Data sample from Sierra: a few weeks of 1-minute NQ bars to confirm format, then the full history (blocks step 2).
3. Normalization: realized volatility is the default; owner to confirm or name an implied measure.
4. History span actually available, and whether it is tick or 1-minute.
