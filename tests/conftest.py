import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "data"))
os.environ["MOCK_LLM"] = "true"


@pytest.fixture(scope="session", autouse=True)
def fixtures(tmp_path_factory):
    import generate_fixtures
    from backend import tools
    d = tmp_path_factory.mktemp("fixtures")
    generate_fixtures.generate(d, hz=50)
    os.environ["PITWALL_DATA_DIR"] = str(d)
    tools.clear_cache()
    return d
