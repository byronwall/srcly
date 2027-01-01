"""Programs that the tests start and that ``--resume`` need not fear."""

import os

import pytest
from test_mutate_sound import EDGE, TESTS, _resumed, _rows
from test_mutate_sound import mutate as mutate
from test_mutate_sound import shop as shop


@pytest.mark.skipif(not any(os.access(p, os.X_OK) for p in ("/usr/bin/uname", "/bin/uname")), reason="no system uname")
@pytest.mark.parametrize("launch", ["system", "shop", "shell", "sh -c"])
def test_resume_only_keeps_results_for_system_uname(shop, mutate, launch):
    args = {"shell": "'uname', shell=True", "sh -c": "['/bin/sh', '-c', 'uname']"}.get(launch, "['uname']")
    path = "str(Path.cwd()) + ':/usr/bin:/bin'" if launch == "shop" else "'/usr/bin:/bin'"
    root = shop("import os\nimport subprocess\nfrom pathlib import Path\n" + TESTS +
                f"    subprocess.run({args}, env={{**os.environ, 'PATH': {path}}}, check=True)\n")
    if launch == "shop":
        script = root / "uname"
        script.write_text("#!/bin/sh\nexit 0\n")
        script.chmod(0o755)
    first = mutate(replaces=EDGE)
    assert _rows(first)[0]["outcome"] == "survived", first["notes"]
    res = _resumed(mutate)["resumed"]
    if launch == "system":
        assert res["reused"] == 1 and res["again"] == 0, res
    else:
        program = "uname" if launch == "shop" else "sh"
        assert res["reused"] == 0 and f"the tests start a program ({program})" in res["changed"][0], res


@pytest.mark.skipif(not any(os.access(p, os.X_OK) for p in ("/usr/bin/uname", "/bin/uname")), reason="no system uname")
def test_the_program_that_runs_counts_not_the_name_it_gets(shop, mutate):
    shop("import subprocess\n" + TESTS + "    subprocess.run(['uname', '-c', ':'], executable='/bin/sh', check=True)\n")
    mutate(replaces=EDGE)
    assert "the tests start a program (sh)" in _resumed(mutate)["resumed"]["changed"][0]
