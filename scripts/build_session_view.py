"""Build the session view page from simulated data.

Usage: python scripts/build_session_view.py [output.html]
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from itpe import viz  # noqa: E402

out = sys.argv[1] if len(sys.argv) > 1 else "reports/session_view_simulated.html"
cases = [
    viz.build_case("Random walk", "No structure in direction. This is what the tool shows when there is nothing to find.", 11, 0.0),
    viz.build_case("Planted momentum", "A large momentum effect (0.25) was planted so a directional result can be seen. Real markets are not expected to look like this.", 13, 0.25),
]
print(viz.write_html(cases, out))
