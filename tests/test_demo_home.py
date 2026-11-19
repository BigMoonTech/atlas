"""The fictional demo factory builds, and its case covers every confidence level the UI must show."""

from __future__ import annotations

import importlib.util
from pathlib import Path

from datafactory import cases, localai
from datafactory.config import Config

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "demo_home.py"


def test_demo_factory_builds_with_no_model(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(localai, "chat_json", localai.chat_json)    # the script swaps these in; restore after
    monkeypatch.setattr(localai, "model_name", localai.model_name)
    spec = importlib.util.spec_from_file_location("demo_home", SCRIPT)
    demo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(demo)
    demo.build(tmp_path / "demo")
    capsys.readouterr()
    result = cases.load(Config.load(tmp_path / "demo"), "office-it")
    by_category = {e["category"]: e for e in result["episodes"]}
    assert set(by_category) == {"computer setup", "website incident", "network or router", "other IT work",
                                "computer repair"}
    assert by_category["computer setup"]["confidence"]["likelihood"] == "Almost certain"
    assert by_category["computer setup"]["owner"]["verdict"] == "yes"
    assert by_category["other IT work"]["confidence"]["likelihood"] == "Unlikely"       # only ever asked about
    assert by_category["computer repair"]["confidence"]["gaps"]                         # no location history that day
    assert [job["fit"] for job in result["remembered"]] == ["strong", "strong", "none"]
    assert result["introduced"] == [{"name": "+12025550188", "passed_along_by": "Dana Client"}]
