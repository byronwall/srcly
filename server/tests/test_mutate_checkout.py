"""What srcly mutate leaves alone in the checkout it reads."""

import os
import subprocess

from app.services.mutate import command


def test_reading_the_checkouts_state_does_not_write_its_index(tmp_path):
    def git(*args):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args], cwd=tmp_path, check=True, capture_output=True)

    f = tmp_path / "shop.py"
    f.write_text("PRICE = 1\n")
    git("init", "-q")
    git("add", ".")
    git("commit", "-qm", "shop")
    os.utime(f, (1, 1))  # same bytes, another time: a plain `git status` refreshes the entry and writes the index
    index = tmp_path / ".git" / "index"
    before = index.read_bytes()
    assert command._checkout(tmp_path)["dirty"] is False
    assert index.read_bytes() == before
    subprocess.run(["git", "status", "--porcelain"], cwd=tmp_path, check=True, capture_output=True)
    assert index.read_bytes() != before  # so the check above would have seen a write
