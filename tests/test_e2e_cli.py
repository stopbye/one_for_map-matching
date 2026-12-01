import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("method", ["hmm","nn"])
def test_cli_sample_subprocess(tmp_path, method):
    sample = ROOT/"data"/"sample"
    out = tmp_path/"result.json"
    env = {**os.environ, "PYTHONPATH":str(ROOT/"src")}
    subprocess.run([sys.executable,"-m","hmm_mm.cli",str(sample/"network.geojson"),
                    str(sample/"track.csv"),"--method",method,"--output",str(out),"--report",str(tmp_path/"trip.html")],
                   check=True, env=env, cwd=tmp_path, timeout=5)
    assert "Trajectory inspection" in (tmp_path/"trip.html").read_text(encoding="utf-8")
    rows = json.loads(out.read_text())
    assert [r["time"] for r in rows] == list(range(0,121,10))
    assert all(r["edge"] and len(r["wgs84"]) == 2 for r in rows)
    assert any(r["route"] for r in rows)


def test_public_api_exports():
    import hmm_mm

    graph = hmm_mm.RoadGraph.load(ROOT / "data" / "sample" / "network.geojson")
    fixes = [
        hmm_mm.Fix(0.0, *graph.plane.project(-99.999793, 40.000985)),
        hmm_mm.Fix(10.0, *graph.plane.project(-99.998536, 40.000906)),
    ]
    result = hmm_mm.match(graph, fixes, hmm_mm.Config(sigma=15.0))
    assert len(result.states) == 2
    assert all(state is not None for state in result.states)
    assert result.route
    assert all(hasattr(hmm_mm, name) for name in hmm_mm.__all__)
