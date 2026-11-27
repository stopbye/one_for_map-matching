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
                    str(sample/"track.csv"),"--method",method,"--output",str(out)],
                   check=True, env=env, cwd=tmp_path, timeout=5)
    rows = json.loads(out.read_text())
    assert [r["time"] for r in rows] == list(range(0,121,10))
    assert all(r["edge"] and len(r["wgs84"]) == 2 for r in rows)
    assert any(r["route"] for r in rows)
