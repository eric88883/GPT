# Intraday Trajectory Probability Engine: Specification v0.1 (draft)

Status: draft for review. Nothing in this document is validated against data.
Items marked OPEN block the step named beside them.

## 1. Scope

| Item | Value | Status |
|---|---|---|
| Instrument | NQ futures (CME E-mini Nasdaq-100) | stated by owner, unconfirmed against data |
| Session | RTH only, 09:30 to 16:00 ET | OPEN: confirm close (16:00 vs Sierra's 16:15 default) |
| Level source | Owner's Sierra Chart indicator | OPEN: see Section 4 |
| Price and level history | Sierra Chart, multiple years | unconfirmed: exact span and bar/tick granularity |
| Expected move source | Owner answered "comprehensive" | OPEN: see Section 3 |
| Update cadence | 15 minutes, may go finer | stated by owner |
| Use | Personal research and decision support | stated by owner |

Out of scope: price targets, directional forecasts, order execution, any output distributed to third parties.

## 2. Coordinates

All history is pooled in normalized coordinates so that sessions are comparable.

- Price: z = (P - A) / EM, where A is the session anchor and EM is that session's expected move, both fixed before 09:30 ET.
- Anchor A: RTH open by default. Prior RTH close is the alternative. One is chosen in step 3 by out-of-sample score, not by preference.
- Session clock: 26 buckets of 15 minutes (b = 0..25). Touch detection runs on 1-minute bars (high/low) regardless of update cadence, so a touch inside a bucket is never missed.
- Event clock: minutes since the most recent scheduled release, and minutes until the next one (Section 6).
- Contract handling: each session is evaluated on the front contract actually traded that day. No back-adjusted continuous series is used for level prices, because adjustment shifts levels away from where they were quoted.

## 3. Expected move (OPEN, blocks step 2)

"Comprehensive" needs a definition before any normalization is built. Candidates:

1. Option-implied: front-expiry at-the-money straddle on NQ or NDX options, fixed at a set pre-open time.
2. Index-implied: VXN close converted to a one-day move.
3. Realized: rolling ATR or realized-volatility forecast.
4. A value already produced by the Sierra indicator.

Requirement regardless of choice: the value must be knowable before 09:30 ET on the session it is used for, and a historical series must exist for the full backtest span.

## 4. Levels (OPEN, blocks step 2)

Each level record must carry: session date, level id (stable name across days), price, and the timestamp at which it became knowable.

Open items on the indicator:

- Which levels it outputs, and how many per session.
- Whether levels are fixed before the open or move intraday. Moving levels are usable, but only with their intraday timestamp history.
- Whether historical values recompute identically (no repainting). Test: compare values recorded live against values recalculated later for the same dates.
- Whether inputs or settings changed over the history. A settings change is a regime break in the level definition.
- Export route: Sierra's "Write Bar and Study Data to File" study, or direct read of .scid intraday files plus a study export.

## 5. Events

- Touch of level L: the 1-minute bar range trades at or through L (high >= L for a level above, low <= L for a level below). A tolerance band in ticks is a parameter, default zero, tuned only on the training span.
- First touch time T(L): the first RTH minute at which a touch occurs. Levels inside the opening bar's range are flagged as touched at the open and reported separately.
- Windowed touch: T(L) falls inside bucket range [b1, b2].
- Ordered sequence S = (L1, w1), (L2, w2), ...: T(L1) in w1, T(L2) in w2, and T(L1) < T(L2) < ...
- Joint sequence probability: P(S | information at 09:30).
- Conditional completion probability: P(remaining elements of S | prefix observed, current bucket, current z, conditioning state).

## 6. Conditioning layers

Intraday structure is the target. Slower layers only adjust it, and each is shrunk toward the pooled estimate.

- Scheduled-event calendar: each session is tagged with the releases scheduled for it (CPI, NFP, FOMC statement and press conference, PCE, GDP, ISM, Treasury auctions, large-cap earnings clusters) and their release times. Pre-open releases (08:30 ET) and in-session releases (10:00, 14:00, 14:30 ET) are different session types.
- Options calendar: monthly and quarterly expiration, zero-days-to-expiry density.
- Calendar position: day of week, month, turn of month. Treated as weak priors. Much apparent seasonality is expected to be explained by which events cluster in which months, and the model tests that directly by comparing fit with and without the event tags.
- Regime: expected-move tercile, overnight gap in EM units.

The event calendar must be point-in-time: scheduled times as known before the session, not revised afterward.

## 7. Models

- Null 0 (diffusion): driftless Brownian motion in z with empirical intraday volatility profile. Touch and ordered-touch probabilities by simulation, with closed-form reflection results as a check.
- Null 1 (bootstrap): resampled historical sessions in z, levels replaced by placebo levels at matched distance and time.
- Atlas: empirical first-touch probabilities by level id, distance bin, and bucket.
- Sequence engine: time-inhomogeneous semi-Markov process over (level zone, bucket) states, with hierarchical partial pooling so cells refine only as data supports it. A path-dependence test compares it against the Markov version: this is the direct test of whether ordering carries information.

## 8. Evaluation and the go/no-go gate

- Walk-forward only. No parameter is tuned on a span it is scored on.
- Metrics: Brier score, log loss, and reliability curves, each reported as skill versus Null 0 and Null 1.
- Gate after the atlas (plan step 3): the owner's levels must show touch or reaction behavior that placebo levels at the same normalized distance and time do not, out of sample, with a confidence interval that excludes zero skill. If they do not, the sequence engine is not built on them.
- Multiple-comparison control: the number of level types, windows, and conditioning cuts examined is logged, and reported skill is adjusted for it.

## 9. Known limits

- Roughly 252 RTH sessions per year. Event-specific cells (for example FOMC days) hold about 8 sessions per year, so estimates there stay wide for years.
- Touch probability is dominated by distance and volatility. Expected incremental skill from level identity is small if it exists at all.
- 1-minute bars cannot order two touches inside the same minute. Tick data resolves this if it matters.
- Structural change (zero-days-to-expiry growth, tick-size and margin changes) limits how far back history stays comparable.

## 10. Architecture

Python is the source of truth. Planned modules: data ingest (Sierra files), level store, calendar store, normalizer, null models, atlas, sequence engine, scorer, live updater, visualization. Any spreadsheet is an export.
