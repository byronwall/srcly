"""Programs that the tests start and that ``--resume`` need not fear."""

import os
import sys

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


def test_resume_keeps_results_when_python_itself_starts_programs(shop, mutate):
    """``platform.platform()`` starts ``uname`` and, on a Mac, ``file``; the others ``ifconfig`` or ``ip``, and ``ldconfig`` on Linux."""
    shop("import ctypes.util\nimport platform\nimport uuid\n" + TESTS +
         "    assert platform.platform() and platform.processor() is not None\n    assert uuid.getnode() and ctypes.util.find_library('c')\n")
    mutate(replaces=EDGE)
    res = _resumed(mutate)["resumed"]
    assert res["reused"] == 1 and res["again"] == 0, res


@pytest.mark.skipif(not os.access("/usr/bin/file", os.X_OK), reason="no system file")
@pytest.mark.parametrize("line", [
    "subprocess.run(['file', '-b', 'prices.csv'], check=True)",
    "subprocess.run(['file', '-b', sys.executable, 'prices.csv'], check=True)",
    "subprocess.run(['file', '-b', sys.executable], env={**os.environ, 'MAGIC': 'prices.csv'})",
    "sys.executable = os.path.abspath('prices.csv'); subprocess.run(['file', '-b', sys.executable], check=True)",
])
def test_file_on_anything_but_this_python_is_unknown(shop, mutate, line):
    root = shop("import os\nimport subprocess\nimport sys\n" + TESTS + f"    {line}\n")
    (root / "prices.csv").write_text("bulk,7\n")
    mutate(replaces=EDGE)
    res = _resumed(mutate)["resumed"]
    assert res["reused"] == 0 and "the tests start a program (file), and srcly cannot tell what it reads" in res["changed"][0], res


def test_every_program_is_named(shop, mutate):
    shop("import os\nimport subprocess\n" + TESTS + "    subprocess.run(['true'])\n    subprocess.run(['uname'])\n    subprocess.run(['true'])\n"
         "    os.system('exit 0')\n    subprocess.run(['sh', '-c', ':'])\n")
    mutate(replaces=EDGE)
    assert "the tests start programs (true, exit, sh), and srcly cannot tell what they read" in _resumed(mutate)["resumed"]["changed"][0]


def test_platform_names_this_python_by_one_of_its_known_paths(tmp_path, monkeypatch):
    """A venv's Python is often a link into a folder that is a link itself: ``platform`` follows only the first."""
    import platform

    from app.services.mutate.pytest_plugin import srcly_ran

    (tmp_path / "3.13.1").mkdir()
    (tmp_path / "3.13.1" / "python").write_text("")
    (tmp_path / "3.13").symlink_to("3.13.1")
    (tmp_path / "python").symlink_to("3.13/python")
    monkeypatch.setattr(sys, "executable", str(tmp_path / "python"))
    assert platform._follow_symlinks(sys.executable) == str(tmp_path / "3.13" / "python")
    assert srcly_ran._python() == [str(tmp_path / "python"), str(tmp_path / "3.13" / "python"), os.path.realpath(tmp_path / "python")]


@pytest.mark.parametrize("exe, words, harmless", [
    ("/usr/bin/file", ["-b", sys.executable], True), ("/usr/bin/file", ["-b", os.path.realpath(sys.executable)], True),
    ("/usr/bin/file", [sys.executable], False), ("/usr/bin/file", ["-b", "-m", "magic", sys.executable], False),
    ("/usr/local/bin/file", ["-b", sys.executable], False),
    ("/sbin/ifconfig", [], True), ("/sbin/ifconfig", ["-a"], True), ("/sbin/ifconfig", ["en0", "down"], False),
    ("/usr/sbin/ip", ["link"], True), ("/usr/sbin/ip", ["-batch", "links.txt"], False),
    ("/sbin/ldconfig", ["-p"], True), ("/sbin/ldconfig", ["-p", "-C", "cache"], False), ("/sbin/ldconfig", [], False),
])
def test_only_these_arguments(exe, words, harmless):
    """What the standard library starts on either system, so that each is checked on both."""
    from app.services.mutate.pytest_plugin.srcly_ran import _harmless

    assert _harmless(exe, [exe, *words], {}) is harmless
    assert not _harmless(exe, ["sh", *words], {})  # a file that holds many tools would run its ``sh``
