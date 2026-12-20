"""Diagnostics from spec Section 14: scaling test, spectrum check, wavelet variance.

All three work on 15-minute returns arranged as (sessions, buckets), already
divided by each session's volatility scale. Each compares the observed
statistic with sign-randomized surrogates: every return keeps its size and its
place, and gets a random sign. That preserves the volatility pattern and
removes any dependence in direction.

Not yet implemented from Section 14: the persistence test on shape components
(needs the shape basis), the time-by-scale map, and the cross-scale link.
"""

from dataclasses import dataclass

import numpy as np


def _surrogates(x: np.ndarray, n: int, rng: np.random.Generator):
    for _ in range(n):
        yield x * rng.choice([-1.0, 1.0], size=x.shape)


@dataclass
class BandResult:
    """Observed statistic against the surrogate distribution, per scale or frequency."""

    labels: list
    observed: np.ndarray
    lo: np.ndarray        # surrogate 0.5th percentile
    hi: np.ndarray        # surrogate 99.5th percentile
    p_family: float       # family-wise p-value across all labels (max-deviation test)

    @property
    def outside(self) -> np.ndarray:
        return (self.observed < self.lo) | (self.observed > self.hi)


def _band(obs: np.ndarray, sur: np.ndarray, labels) -> BandResult:
    mu, sd = sur.mean(axis=0), sur.std(axis=0, ddof=1)
    z_obs = np.abs((obs - mu) / sd).max()
    z_sur = np.abs((sur - mu) / sd).max(axis=1)
    p = float((1 + (z_sur >= z_obs).sum()) / (1 + len(z_sur)))
    return BandResult(list(labels), obs, np.percentile(sur, 0.5, axis=0), np.percentile(sur, 99.5, axis=0), p)


# --- 14.1 scaling test -------------------------------------------------------

def _variance_ratios(x: np.ndarray, qs) -> np.ndarray:
    v1 = (x**2).mean()
    out = []
    for q in qs:
        c = np.cumsum(np.pad(x, ((0, 0), (1, 0))), axis=1)
        agg = c[:, q:] - c[:, :-q]  # overlapping q-bucket returns, within session
        out.append((agg**2).mean() / (q * v1))
    return np.array(out)


def variance_ratio_test(x: np.ndarray, qs=(2, 4, 8), n_sur: int = 500, seed: int = 0) -> BandResult:
    """Variance ratios at 30, 60, 120 minutes.

    Read against the surrogate band, not against 1: above the band means
    persistence, below it reversal. Changing volatility within a session pulls
    the ratio below 1 even for a random walk, and the surrogates share that pull.
    """
    rng = np.random.default_rng(seed)
    obs = _variance_ratios(x, qs)
    sur = np.array([_variance_ratios(s, qs) for s in _surrogates(x, n_sur, rng)])
    return _band(obs, sur, [f"{15 * q}min" for q in qs])


# --- 14.2 spectrum check -----------------------------------------------------

def _spectrum(x: np.ndarray, seg_sessions: int) -> np.ndarray:
    """Average periodogram over segments of `seg_sessions` concatenated sessions."""
    n, b = x.shape
    k = n // seg_sessions
    seg = x[: k * seg_sessions].reshape(k, seg_sessions * b)
    seg = seg - seg.mean(axis=1, keepdims=True)
    p = (np.abs(np.fft.rfft(seg, axis=1)) ** 2).mean(axis=0)[1:]
    return p / p.mean()


def spectrum_test(x: np.ndarray, seg_sessions: int = 20, n_sur: int = 500, seed: int = 0):
    """Spectra of direction (returns) and magnitude (absolute returns).

    Returns (direction, magnitude). Frequencies are labeled in cycles per
    session; 1.0 is the daily rhythm, 2.0 its first harmonic, and values below
    1 are multi-day periods. Direction is tested against sign-randomized
    surrogates. Magnitude is tested against surrogates with the sizes shuffled
    across time, which removes any rhythm in magnitude.
    """
    rng = np.random.default_rng(seed)
    b = x.shape[1]
    freqs = np.arange(1, seg_sessions * b // 2 + 1) / seg_sessions
    obs_a = _spectrum(x, seg_sessions)
    sur_a = np.array([_spectrum(s, seg_sessions) for s in _surrogates(x, n_sur, rng)])
    mag = np.abs(x)
    obs_b = _spectrum(mag, seg_sessions)
    flat = mag.reshape(-1)
    sur_b = np.array([_spectrum(rng.permutation(flat).reshape(mag.shape), seg_sessions) for _ in range(n_sur)])
    return _band(obs_a, sur_a, freqs), _band(obs_b, sur_b, freqs)


# --- 14.4 wavelet variance (part 1) -----------------------------------------

def _haar_variance(x: np.ndarray, levels) -> np.ndarray:
    """Haar wavelet variance per level, within session, scaled so a random walk gives a flat line."""
    c = np.cumsum(np.pad(x, ((0, 0), (1, 0))), axis=1)
    out = []
    for j in levels:
        tau = 2 ** (j - 1)
        recent = c[:, 2 * tau:] - c[:, tau:-tau]
        older = c[:, tau:-tau] - c[:, : -2 * tau]
        d = (recent - older) / (2 * tau)
        out.append((d**2).mean() * 2**j)
    out = np.array(out)
    return out / (x**2).mean()


def wavelet_variance_test(x: np.ndarray, levels=(1, 2, 3, 4), n_sur: int = 500, seed: int = 0) -> BandResult:
    """Wavelet variance at 15, 30, 60, 120 minute scales. A random walk gives 1.0 at every scale."""
    rng = np.random.default_rng(seed)
    obs = _haar_variance(x, levels)
    sur = np.array([_haar_variance(s, levels) for s in _surrogates(x, n_sur, rng)])
    return _band(obs, sur, [f"{15 * 2 ** (j - 1)}min" for j in levels])


# --- 14.2 persistence test ---------------------------------------------------

@dataclass
class Persistence:
    day_to_day: np.ndarray      # per shape: correlation of a day's score with the next day's
    day_to_day_p: np.ndarray
    half_to_half: float         # correlation of first-half return with second-half return
    half_to_half_p: float


def persistence_test(x: np.ndarray, basis: np.ndarray, n_perm: int = 1000, seed: int = 0) -> Persistence:
    """Do shapes persist? A spectral peak or a clean-looking shape is not enough.

    Day to day: each shape's end-of-session score against the next session's,
    with the session order permuted as the reference. Within the day: the
    first half's return against the second half's, with the second halves
    permuted across sessions as the reference.
    """
    rng = np.random.default_rng(seed)
    scores = np.cumsum(x, axis=1) @ basis.T

    def corr(a, b):
        a, b = a - a.mean(axis=0), b - b.mean(axis=0)
        return (a * b).sum(axis=0) / np.sqrt((a**2).sum(axis=0) * (b**2).sum(axis=0))

    obs = corr(scores[:-1], scores[1:])
    perm = np.array([corr(scores[:-1], scores[rng.permutation(len(scores))][1:]) for _ in range(n_perm)])
    p_dd = (1 + (np.abs(perm) >= np.abs(obs)).sum(axis=0)) / (1 + n_perm)

    h = x.shape[1] // 2
    first, second = x[:, :h].sum(axis=1), x[:, h:].sum(axis=1)
    o = float(corr(first, second))
    pr = np.array([corr(first, rng.permutation(second)) for _ in range(n_perm)])
    p_hh = float((1 + (np.abs(pr) >= abs(o)).sum()) / (1 + n_perm))
    return Persistence(obs, p_dd, o, p_hh)
