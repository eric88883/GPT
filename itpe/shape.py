"""Shape model and 15-minute updater (spec Sections 4 to 6).

Two pieces with different jobs:

1. A descriptive shape basis: principal components of normalized session
   paths. These are the "fundamental and overtones" used to describe where a
   session sits. For a random walk they come out as sine-like curves, so their
   appearance is not evidence of anything.

2. A predictive model on 15-minute returns: a Gaussian whose covariance
   matrix is the sample covariance shrunk toward the random walk's (no
   correlation, variances from the 1-minute volatility profile), with the
   amount of shrinkage chosen by cross-validation. With zero shrinkage weight
   the model is exactly the random-walk baseline, so the baseline is nested
   inside it and any forecast it makes away from flat has been paid for by
   held-out data.

The updater conditions the predictive model on the buckets already completed
and simulates the rest of the session.
"""

from dataclasses import dataclass

import numpy as np
from scipy.stats import norm

from . import config as C

LAMBDAS = (0.0, 0.05, 0.1, 0.2, 0.35, 0.5, 0.75, 1.0)
KAPPAS = (0.0, 0.5, 1.0)


def bucket_weights(w: np.ndarray) -> np.ndarray:
    return w.reshape(C.BUCKETS, C.BUCKET_MINUTES).sum(axis=1)


def standardized_returns(sessions, v: np.ndarray, w: np.ndarray) -> np.ndarray:
    """15-minute returns divided by V and by the bucket's share of volatility."""
    return sessions.bucket_returns() / (v[:, None] * np.sqrt(bucket_weights(w))[None, :])


def _gauss_ll(u: np.ndarray, m: np.ndarray, cov: np.ndarray) -> float:
    d = u - m
    _, logdet = np.linalg.slogdet(cov)
    q = np.einsum("ij,ij->i", d @ np.linalg.inv(cov), d)
    return float(-0.5 * (q + logdet + u.shape[1] * np.log(2 * np.pi)).mean())


def _cov(u: np.ndarray, k2: float) -> np.ndarray:
    """Sample covariance in units where the random walk's is the identity."""
    return np.cov(u, rowvar=False) / k2


@dataclass
class ShapeModel:
    lam: float              # shrinkage weight on the sample covariance; 0 means random walk
    kappa: float            # shrinkage weight on the sample mean; 0 means no drift
    mean: np.ndarray        # (BUCKETS,) standardized mean return per bucket
    corr: np.ndarray        # (BUCKETS, BUCKETS) covariance, identity under the random walk
    basis: np.ndarray       # (K, BUCKETS) descriptive path components
    basis_share: np.ndarray # (K,) share of path variance each explains
    cv_table: dict          # (lam, kappa) -> cross-validated log score
    sample_cov: np.ndarray | None = None  # unshrunk sample covariance, for band widths

    @property
    def is_null(self) -> bool:
        return self.lam == 0.0 and self.kappa == 0.0

    def conditional(self, b: int):
        """Regression of remaining buckets on the first `b`, and the remaining Cholesky factor.

        The regression (which sets the forecast's centre) uses the shrunk
        covariance, so the centre moves off flat only cautiously. The spread
        around it is the spread that cautious forecast actually leaves in the
        unshrunk history. Taking the spread from the shrunk covariance as well
        made the bands too narrow whenever real structure was present, because
        shrinking removes variance that the data really has at longer horizons.
        For the random-walk setting nothing is rescaled and the model is the
        baseline exactly.
        """
        r = self.corr
        a = r[b:, :b] @ np.linalg.inv(r[:b, :b]) if b else np.zeros((C.BUCKETS, 0))
        if self.is_null or self.sample_cov is None:
            cond = r[b:, b:] - a @ r[:b, b:]
        else:
            c = self.sample_cov
            cond = c[b:, b:] - a @ c[:b, b:] - c[b:, :b] @ a.T + a @ c[:b, :b] @ a.T
        return a, np.linalg.cholesky(cond)


def null_model() -> ShapeModel:
    z = np.zeros(C.BUCKETS)
    return ShapeModel(0.0, 0.0, z, np.eye(C.BUCKETS), np.zeros((0, C.BUCKETS)), np.zeros(0), {})


def descriptive_basis(u: np.ndarray, n_components: int = 4) -> tuple[np.ndarray, np.ndarray]:
    """The descriptive session shapes and the share of path variation each explains."""
    u = u[~np.isnan(u).any(axis=1)]
    paths = np.cumsum(u, axis=1)
    _, s, vt = np.linalg.svd(paths - paths.mean(axis=0), full_matrices=False)
    basis = vt[:n_components]
    return basis * np.sign(basis[:, -1])[:, None], (s**2 / (s**2).sum())[:n_components]


def fit(u: np.ndarray, k2: float, n_components: int = 4, folds: int = 5) -> ShapeModel:
    """Fit on standardized returns from the training span (rows with NaN dropped).

    `k2` is the training mean of (realized volatility / forecast V) squared. It
    separates day-level volatility surprise, which the volatility multiplier
    already carries, from 15-minute structure, which this model is for.
    """
    u = u[~np.isnan(u).any(axis=1)]
    n, nb = u.shape
    eye = np.eye(nb)
    edges = np.linspace(0, n, folds + 1).astype(int)
    scores = {(l, k): [] for l in LAMBDAS for k in KAPPAS}
    for f in range(folds):
        test = np.arange(edges[f], edges[f + 1])
        train = np.setdiff1d(np.arange(n), test)
        m_hat, r_hat = u[train].mean(axis=0), _cov(u[train], k2)
        for l in LAMBDAS:
            r = (1 - l) * eye + l * r_hat
            for k in KAPPAS:
                m = k * m_hat
                scores[(l, k)].append(_gauss_ll(u[test], m, k2 * r))
    mean_score = {key: float(np.mean(val)) for key, val in scores.items()}
    best = max(mean_score, key=mean_score.get)
    # One-standard-error rule: prefer the simplest setting that is not clearly worse
    # than the best, judged on fold-by-fold differences.
    chosen = best
    for key in sorted(scores):  # ordered by lam, then kappa: simplest first
        diff = np.array(scores[best]) - np.array(scores[key])
        if diff.mean() <= diff.std(ddof=1) / np.sqrt(folds) or key == best:
            chosen = key
            break
    lam, kappa = chosen
    corr = (1 - lam) * eye + lam * _cov(u, k2)
    mean = kappa * u.mean(axis=0)

    # Descriptive basis on cumulative standardized paths.
    paths = np.cumsum(u, axis=1)
    centered = paths - paths.mean(axis=0)
    _, s, vt = np.linalg.svd(centered, full_matrices=False)
    share = s**2 / (s**2).sum()
    basis = vt[:n_components]
    basis = basis * np.sign(basis[:, -1])[:, None]  # orient: positive at the close
    return ShapeModel(lam, kappa, mean, corr, basis, share[:n_components], mean_score, _cov(u, k2))


def bootstrap_models(u: np.ndarray, k2: float, model: ShapeModel, n: int = 50, seed: int = 0) -> list[ShapeModel]:
    """Refits of the predictive model on resampled training sessions, shrinkage held fixed.

    The spread of a forecast across these refits is its standard error from
    having a finite history.
    """
    u = u[~np.isnan(u).any(axis=1)]
    rng = np.random.default_rng(seed)
    eye = np.eye(u.shape[1])
    out = []
    for _ in range(n):
        ub = u[rng.integers(0, len(u), len(u))]
        cov = _cov(ub, k2)
        out.append(ShapeModel(model.lam, model.kappa, model.kappa * ub.mean(axis=0),
                              (1 - model.lam) * eye + model.lam * cov,
                              model.basis, model.basis_share, {}, cov))
    return out


_GH_X, _GH_W = np.polynomial.hermite_e.hermegauss(21)
_GH_W = _GH_W / _GH_W.sum()


def p_close_above_now(model: ShapeModel, observed: np.ndarray, v, w: np.ndarray, mult) -> np.ndarray:
    """P(session closes above the current price), by formula. `observed` is (n, b) or (b,)."""
    observed = np.atleast_2d(observed)
    n, b = observed.shape
    wb = np.sqrt(bucket_weights(w))
    v = np.broadcast_to(np.asarray(v, float), (n,))
    mu = np.broadcast_to(np.asarray(mult[0], float), (n,))
    sd = np.broadcast_to(np.asarray(mult[1], float), (n,))
    a, chol = model.conditional(b)
    q = wb[b:]
    carry = (observed / (v[:, None] * wb[None, :b])) @ (a.T @ q) if b else np.zeros(n)
    drift = float(q @ (model.mean[b:] - (a @ model.mean[:b] if b else 0.0)))
    sigma = float(np.linalg.norm(chol.T @ q))
    k = np.exp(mu[:, None] + sd[:, None] * _GH_X[None, :])
    return (norm.cdf((carry[:, None] / k + drift) / sigma) * _GH_W).sum(axis=1)


@dataclass
class Update:
    """What the updater reports at the close of bucket `b`."""

    bucket: int
    expected_path: np.ndarray      # mean cumulative return from now, at each remaining bucket end
    band50: np.ndarray             # (2, remaining)
    band90: np.ndarray             # (2, remaining)
    p_close_above_now: float
    p_close_above_open: float
    range_used: float              # range so far over the expected full-session range
    clock_used: float              # share of the session's volatility clock elapsed
    score_mean: np.ndarray         # expected end-of-session score on each basis shape
    score_sd: np.ndarray
    score_so_far: np.ndarray       # contribution of the completed part to each score


def simulate_buckets(
    model: ShapeModel,
    observed: np.ndarray,
    v,
    w: np.ndarray,
    mult,
    n_sims: int,
    rng: np.random.Generator,
    z: np.ndarray | None = None,
    k: np.ndarray | None = None,
) -> np.ndarray:
    """Remaining 15-minute log returns, shape (..., n_sims, remaining).

    `observed` holds completed bucket log returns, shape (b,) or (n, b); `v`
    and `mult` (mean, sd of the log volatility multiplier) are scalars or
    arrays of length n to match. `z` and `k` may be passed in so two models can
    be compared on the same random draws.
    """
    observed = np.atleast_2d(observed)
    n, b = observed.shape
    rem = C.BUCKETS - b
    wb = np.sqrt(bucket_weights(w))
    v = np.broadcast_to(np.asarray(v, float), (n,))
    mu = np.broadcast_to(np.asarray(mult[0], float), (n,))
    sd = np.broadcast_to(np.asarray(mult[1], float), (n,))
    if k is None:
        k = np.exp(mu[:, None] + sd[:, None] * rng.normal(size=(n, n_sims)))
    if z is None:
        z = rng.normal(size=(n, n_sims, rem))
    a, chol = model.conditional(b)
    u1 = observed / (v[:, None] * wb[None, :b])
    carry = u1 @ a.T if b else np.zeros((n, rem))
    drift = model.mean[b:] - (a @ model.mean[:b] if b else 0.0)
    std = carry[:, None, :] + k[:, :, None] * (drift[None, None, :] + z @ chol.T)
    return std * (v[:, None, None] * wb[None, None, b:])


def update(
    model: ShapeModel,
    logp_so_far: np.ndarray,
    v: float,
    w: np.ndarray,
    mult: tuple[float, float],
    n_sims: int = 5000,
    seed: int = 0,
) -> Update:
    """Run the updater at a bucket close. `logp_so_far` is the 1-minute path from the open."""
    minute = len(logp_so_far) - 1
    if minute % C.BUCKET_MINUTES:
        raise ValueError("the shape updater runs at bucket closes; use the baseline between them")
    b = minute // C.BUCKET_MINUTES
    rng = np.random.default_rng(seed)
    observed = np.diff(logp_so_far[:: C.BUCKET_MINUTES])
    sims = simulate_buckets(model, observed, v, w, mult, n_sims, rng)[0]
    cum = np.cumsum(sims, axis=1)
    done = logp_so_far[-1] - logp_so_far[0]
    k_mean = float(np.exp(mult[0] + 0.5 * mult[1] ** 2))
    wb = np.sqrt(bucket_weights(w))
    if len(model.basis):
        std_obs = observed / (v * wb[:b])
        full = np.concatenate([np.broadcast_to(std_obs, (n_sims, b)), sims / (v * wb[b:])], axis=1)
        scores = np.cumsum(full, axis=1) @ model.basis.T
        so_far = np.concatenate([np.cumsum(std_obs), np.full(C.BUCKETS - b, std_obs.sum())]) @ model.basis.T
        s_mean, s_sd = scores.mean(axis=0), scores.std(axis=0)
    else:
        s_mean = s_sd = so_far = np.zeros(0)
    return Update(
        bucket=b,
        expected_path=cum.mean(axis=0),
        band50=np.percentile(cum, [25, 75], axis=0),
        band90=np.percentile(cum, [5, 95], axis=0),
        p_close_above_now=float((cum[:, -1] > 0).mean()) if cum.shape[1] else float("nan"),
        p_close_above_open=float((cum[:, -1] + done > 0).mean()) if cum.shape[1] else float(done > 0),
        range_used=float((logp_so_far.max() - logp_so_far.min()) / (1.596 * v * k_mean)),
        clock_used=float(w[:minute].sum()),
        score_mean=s_mean,
        score_sd=s_sd,
        score_so_far=so_far,
    )



def simulate_minutes(
    model: ShapeModel,
    logp_so_far: np.ndarray,
    v: float,
    w: np.ndarray,
    mult: tuple[float, float],
    n_sims: int,
    rng: np.random.Generator,
) -> np.ndarray:
    """Remaining 1-minute paths under the shape model, shape (n_sims, remaining minutes).

    Values are cumulative log returns from the current price. Works at any
    minute, so the target table can refresh every minute with the shape model
    behind it. Completed buckets condition the model. Within the bucket in
    progress, the part already traded is taken as given and the remainder is
    drawn with independent increments. Minute steps inside each bucket follow
    the volatility profile and are tied to the bucket's drawn total.

    With the random-walk setting this reproduces the baseline's simulation.
    """
    minute = len(logp_so_far) - 1
    b_done, j = divmod(minute, C.BUCKET_MINUTES)
    wb = np.sqrt(bucket_weights(w))
    completed = np.diff(logp_so_far[: b_done * C.BUCKET_MINUTES + 1 : C.BUCKET_MINUTES])
    k = np.exp(rng.normal(mult[0], mult[1], n_sims))
    totals = []  # one array of per-sim totals for each remaining bucket piece
    observed = np.broadcast_to(completed, (n_sims, b_done))
    if j:
        lo = b_done * C.BUCKET_MINUTES
        f = w[lo : lo + j].sum() / w[lo : lo + C.BUCKET_MINUTES].sum()
        a, chol = model.conditional(b_done)
        u1 = completed / (v * wb[:b_done])
        carry0 = float(a[0] @ u1) if b_done else 0.0
        drift0 = float(model.mean[b_done] - (a[0] @ model.mean[:b_done] if b_done else 0.0))
        rem_std = (1 - f) * (carry0 + k * drift0) + np.sqrt(1 - f) * k * chol[0, 0] * rng.normal(size=n_sims)
        rem = rem_std * v * wb[b_done]
        totals.append(rem)
        current_total = (logp_so_far[-1] - logp_so_far[lo]) + rem
        observed = np.concatenate([observed, current_total[:, None]], axis=1)
    if observed.shape[1] < C.BUCKETS:
        later = simulate_buckets(model, observed, v, w, mult, 1, rng, k=k[:, None])[:, 0, :]
        totals.extend(later.T)
    # Fill minutes inside each piece: profile-weighted steps tied to the piece total.
    out = np.empty((n_sims, C.MINUTES - minute))
    pos = minute
    for total in totals:
        end = (pos // C.BUCKET_MINUTES + 1) * C.BUCKET_MINUTES
        ww = w[pos:end]
        e = rng.normal(size=(n_sims, end - pos)) * np.sqrt(ww) * (v * k)[:, None]
        e += (ww / ww.sum())[None, :] * (total - e.sum(axis=1))[:, None]
        out[:, pos - minute : end - minute] = e
        pos = end
    return np.cumsum(out, axis=1)
