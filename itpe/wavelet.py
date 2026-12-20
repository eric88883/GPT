"""Wavelet time-by-scale map and cross-scale link (spec Section 14.4, parts 2 and 3).

The map is the zoom view: time runs across, time scale runs up the side, and a
cell is shown only if the activity there is more than a random series would
produce. Two series are mapped. Direction is the 15-minute returns; its
reference is the same returns with random signs, which keeps every move's size
and timing and removes any pattern in direction. Magnitude is the size of the
returns; its reference is the same sizes shuffled in time, which removes any
rhythm.

Deviation from the v0.6 wording: coefficients that span an overnight break are
not blanked. The reference series are joined across the same breaks, so a break
cannot create a false feature, and blanking them would remove every scale
between about two hours and one session.
"""

from dataclasses import dataclass

import numpy as np

from . import config as C

OMEGA0 = 6.0
FOURIER = 4 * np.pi / (OMEGA0 + np.sqrt(2 + OMEGA0**2))  # period = FOURIER * scale


def periods(min_buckets: float = 2.0, max_buckets: float = 20 * C.BUCKETS, n: int = 40) -> np.ndarray:
    """Periods in 15-minute buckets, log-spaced from 30 minutes to 20 sessions."""
    return np.geomspace(min_buckets, max_buckets, n)


def cwt_power(x: np.ndarray, per: np.ndarray) -> np.ndarray:
    """Morlet wavelet power. x is (..., T); returns (..., scales, T)."""
    t = x.shape[-1]
    n = 1 << int(np.ceil(np.log2(2 * t)))
    xf = np.fft.fft(x - x.mean(axis=-1, keepdims=True), n=n, axis=-1)
    omega = 2 * np.pi * np.fft.fftfreq(n)
    out = np.empty(x.shape[:-1] + (len(per), t), dtype=np.float32)
    for i, s in enumerate(per / FOURIER):
        psi = np.where(omega > 0, np.pi**-0.25 * np.sqrt(2 * np.pi * s) * np.exp(-0.5 * (s * omega - OMEGA0) ** 2), 0.0)
        out[..., i, :] = np.abs(np.fft.ifft(xf * psi, axis=-1)[..., :t]) ** 2
    return out


def edge_mask(per: np.ndarray, t: int) -> np.ndarray:
    """True where a cell is too close to either end of the data to be read."""
    reach = np.sqrt(2) * per / FOURIER
    pos = np.arange(t)
    return np.minimum(pos, t - 1 - pos)[None, :] < reach[:, None]


@dataclass
class WaveletMap:
    periods: np.ndarray       # in 15-minute buckets
    ratio: np.ndarray         # (scales, T): power over the reference mean
    p: np.ndarray             # per-cell p-value against the reference
    shown: np.ndarray         # cells that survive false-discovery control
    masked: np.ndarray        # edge cells, not assessed
    share_shown: float        # of assessed cells
    share_by_scale: np.ndarray
    average: np.ndarray       # per scale: ratio averaged over the whole window
    average_lo: np.ndarray    # reference band for that average (0.5th to 99.5th percentile)
    average_hi: np.ndarray


def _fdr(p: np.ndarray, ok: np.ndarray, q: float) -> np.ndarray:
    """Benjamini-Hochberg across the cells where `ok` is true."""
    out = np.zeros(p.shape, bool)
    pv = p[ok]
    if pv.size == 0:
        return out
    order = np.argsort(pv)
    passed = pv[order] <= q * np.arange(1, pv.size + 1) / pv.size
    if passed.any():
        cut = pv[order][np.flatnonzero(passed).max()]
        out[ok] = pv <= cut
    return out


def wavelet_map(x: np.ndarray, kind: str, n_sur: int = 100, q: float = 0.05, seed: int = 0, per=None) -> WaveletMap:
    """Map one series. `x` is (sessions, buckets) of returns divided by V.

    kind="direction" maps the returns against sign-randomized copies.
    kind="magnitude" maps their absolute values against time-shuffled copies.
    """
    rng = np.random.default_rng(seed)
    per = periods() if per is None else per
    flat = x.reshape(-1)
    if kind == "direction":
        series = flat
        sur = flat[None, :] * rng.choice([-1.0, 1.0], size=(n_sur, flat.size))
    elif kind == "magnitude":
        series = np.abs(flat)
        sur = np.array([rng.permutation(series) for _ in range(n_sur)])
    else:
        raise ValueError(kind)
    power = cwt_power(series, per)
    sp = cwt_power(sur, per)                       # (n_sur, scales, T)
    ref = sp.mean(axis=0)                          # cell-by-cell reference level
    ratio = power / ref
    masked = edge_mask(per, flat.size)
    p = np.ones(ratio.shape)
    avg, avg_lo, avg_hi = (np.full(len(per), np.nan) for _ in range(3))
    for i in range(len(per)):
        ok = ~masked[i]
        if not ok.any():
            continue
        # A steady rhythm lifts every cell a little and no single cell a lot, so it
        # shows in the window average even when no cell clears the per-cell test.
        sur_avg = (sp[:, i, :] / ref[i])[:, ok].mean(axis=1)
        avg[i] = ratio[i, ok].mean()
        avg_lo[i], avg_hi[i] = np.percentile(sur_avg, [0.5, 99.5])
        null = np.sort((sp[:, i, :] / ref[i])[:, ok].ravel())
        above = null.size - np.searchsorted(null, ratio[i, ok], side="left")
        p[i, ok] = (1 + above) / (1 + null.size)
    shown = _fdr(p, ~masked, q)
    assessed = (~masked).sum(axis=1)
    by_scale = np.divide(shown.sum(axis=1), assessed, out=np.zeros(len(per)), where=assessed > 0)
    return WaveletMap(per, ratio, p, shown, masked, float(shown.sum() / max(1, (~masked).sum())), by_scale,
                      avg, avg_lo, avg_hi)


def period_label(buckets: float) -> str:
    minutes = buckets * C.BUCKET_MINUTES
    if buckets >= C.BUCKETS:
        s = buckets / C.BUCKETS
        return f"{s:.0f} sessions" if s >= 1.5 else "1 session"
    return f"{minutes / 60:.0f} h" if minutes >= 60 else f"{minutes:.0f} min"


# --- Part 3: cross-scale link ------------------------------------------------

@dataclass
class CrossScale:
    windows: list[int]          # slow window lengths, in sessions
    magnitude: np.ndarray       # correlation of slow activity with the next session's activity
    magnitude_p: np.ndarray
    direction: np.ndarray       # correlation of slow direction with the next session's return
    direction_p: np.ndarray
    sign_agreement: np.ndarray  # share of next-session 15-minute moves that go the slow direction


def _shift_p(a: np.ndarray, b: np.ndarray, n_shift: int, rng) -> tuple[float, float]:
    """Correlation of a with b, and a p-value from sliding one series against the other.

    Sliding keeps each series' own persistence intact, which a plain shuffle would not.
    """
    def corr(u, v):
        u, v = u - u.mean(), v - v.mean()
        return float((u * v).sum() / np.sqrt((u * u).sum() * (v * v).sum()))
    obs = corr(a, b)
    lo, hi = max(20, len(a) // 10), len(a) - max(20, len(a) // 10)
    null = np.array([corr(np.roll(a, int(k)), b) for k in rng.integers(lo, hi, n_shift)])
    return obs, float((1 + (np.abs(null) >= abs(obs)).sum()) / (1 + n_shift))


def cross_scale(raw: np.ndarray, x: np.ndarray, windows=(1, 4, 16), n_shift: int = 1000, seed: int = 0) -> CrossScale:
    """Does the slow component predict the fast one on later days?

    `raw` is (sessions, buckets) of plain 15-minute log returns, used for
    magnitude so that the volatility forecast has not already removed the
    link. `x` is the same divided by V, used for direction.
    """
    rng = np.random.default_rng(seed)
    act = np.log(np.abs(raw).mean(axis=1))
    day = x.sum(axis=1)
    mag, mag_p, dr, dr_p, agree = [], [], [], [], []
    for win in windows:
        k = np.ones(win) / win
        slow_act = np.convolve(act, k, mode="valid")[:-1]      # windows ending the day before
        slow_dir = np.convolve(day, k, mode="valid")[:-1]
        c, p = _shift_p(slow_act, act[win:], n_shift, rng)
        mag.append(c); mag_p.append(p)
        c, p = _shift_p(slow_dir, day[win:], n_shift, rng)
        dr.append(c); dr_p.append(p)
        agree.append(float((np.sign(slow_dir)[:, None] == np.sign(x[win:])).mean()))
    return CrossScale(list(windows), np.array(mag), np.array(mag_p), np.array(dr), np.array(dr_p), np.array(agree))
