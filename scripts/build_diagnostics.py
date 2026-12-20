"""Build the structure diagnostics page (wavelet maps, cross-scale link) from simulated data.

Usage: python scripts/build_diagnostics.py [output.html]
"""

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from itpe import viz  # noqa: E402

N = 3000
burst = np.zeros(N)
burst[N - 70 : N - 55] = 0.6  # sessions 50 to 64 of the 120-session window

out = sys.argv[1] if len(sys.argv) > 1 else "reports/diagnostics_simulated.html"
cases = [
    viz.build_diagnostic_case("Random walk", "No structure in direction. The direction map should be empty.", n=N, seed=11),
    viz.build_diagnostic_case("Momentum burst", "Strong momentum (0.6) was planted in sessions 50 to 64 only. The direction map should light up around those sessions. Up to 5% of filled cells anywhere can be false alarms.", n=N, seed=11, momentum=burst),
    viz.build_diagnostic_case("Steady momentum", "Moderate momentum (0.25) was planted in every session. It is too even to light up single cells, and shows in the window average.", n=N, seed=13, momentum=0.25),
    viz.build_diagnostic_case("Slow trend", "A hidden multi-day trend was planted. It is far too weak to see in any cell, and shows only in the slow-to-fast link at the bottom.", n=N, seed=11, trend=0.3),
]
print(viz.write_diagnostics_html(cases, out))
