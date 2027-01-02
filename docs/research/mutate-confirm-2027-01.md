# Cheaper confirmation of survivors

A design note for `srcly mutate`. A survivor is confirmed by a cold run: a new process that runs every listed test with the mutant on disk. On pytest the mutants themselves run in memory in milliseconds, so the cold runs are the largest part of a long run that grows with the number of mutants. What the command does is in [`../mutation.md`](../mutation.md).

## What we build

1. **Put the cold runs off** (`--no-confirm`), and **confirm some or all of them later** (`--confirm`). This is the one change that also helps where the tests themselves are slow.
2. **An empty pytest cache for each cold run.** With `--lf` in a project's `addopts`, a cold run ran only the tests that the mutant before it had failed, so a mutant that another test kills read as a survivor.
3. **Cold mutants side by side** when there is no warm runner.

The default keeps its verdicts. `survived` keeps its one meaning.

## What it gains

Whole runs on srcly's own server, before and after in turn, two passes each, seven cold runs at once. Other work was running on the Mac. Every mutant got the same verdict in every mode.

| One file, 6 functions, 121 mutants | First pass | Second pass |
| --- | --- | --- |
| Default, before | 20.0 s | 18.7 s |
| Default, after | 19.0 s | 18.7 s |
| `--no-confirm` | 8.4 s | 8.4 s |
| `--confirm` of all 43 left over | 17.9 s | 17.3 s |

- **The default gains nothing to speak of.** With a warm pytest session its cold runs already went side by side.
- **The two steps together cost more than the default:** about 26 s against 19 s. `--confirm` starts again with a copy, a baseline, a control for each function and the check beside each other. The gain is the early answer, and confirming only some.
- **`--cold` gains the most,** above all when mutants hang, because they wait together. A small project with three hanging mutants and a 4.5 s suite took 242.8 s before and 80.7 s after (one pass).
- **The check after each part runs every test.** Running only the tests that caught a mutant took 0.7 s against 0.8 s on a 0.1 s suite, where nearly all of the check is pytest starting, and it missed a collision between two tests that caught nothing.

## Two outcomes for a mutant with no cold run

- `unconfirmed`: its tests passed in memory. Not a survivor yet.
- `needs-cold`: nothing in memory counts. The session refused the mutant, or it timed out, crashed, or had a kill that did not hold up.

One outcome for both would make a refused mutant or a timeout read as a likely survivor. A field beside `survived` would fail open: every reader that counts survivors would count these too. An outcome that a list lacks used to vanish from the counts without an error, so the counts must now add up to the mutants.

## What we do not build

**A paused cold run.** The idea: start the cold command once, stop it before any `conftest.py`, and fork it once per mutant. It can save only what runs before the pause. We set a gate of 30% of a cold run, and measured it on three test files of srcly's own server (Apple silicon, nothing else running, median of 7):

| Test file | Cold run | Before the pause | With bytecode kept: cold run | Before the pause |
| --- | --- | --- | --- | --- |
| `test_file_classes.py` | 0.38 s | 28% | 0.35 s | 30% |
| `test_comment_noise.py` | 0.39 s | 27% | 0.30 s | 35% |
| `test_import_cycles.py` | 0.76 s | 14% | 0.75 s | 15% |

That is about 0.1 s for each cold run. It does not pay for a second way to start the tests, whose children would share one hash seed and whose refusals (a project plugin, a second thread, a tracer) need checks of their own. A project that loads heavy plugins may be different: measure it there first.

**A later pause.** Do not add one without reading this. A pause "when the changed file is opened" comes too late or never. Python takes the source file's time and size (`SourceLoader.get_code` calls `path_stats`) before it opens anything, and no audit event reports that. When a matching `.pyc` exists it returns that code and never opens the source. pytest's own loader does the same. Every mutant would then run the original code and survive. `importlib.import_module`, which pytest uses for `conftest.py` and the test files, raises no `import` event either. And code in `conftest.py` can compute a value from the clock or the process ID that every child would share.

**Kept bytecode.** Cold runs write no bytecode and a fresh copy has none, so each run compiles the project's files again. The table gives what keeping it would save: 0.01 to 0.09 s a run. Python would have to write it during an unmutated run, which also writes into the checkout's own linked virtual environment, and bytecode of a mutated file that stays behind would make every later mutant of it survive. Not worth it at that size.

**A shorter limit for a timeout's cold run.** A mutant that hangs in memory hangs cold too, until ten times the time of all the listed tests is over. Running only the test it hung in, for ten times that test's own time, is much shorter. But it changes what `timeout` means. A mutant can make a test much slower without hanging it. When the slow test takes longer than the short limit and less than the full one, the full cold run sees it pass or fail, and the short one stops it. A survivor would then read as a timeout, which counts as detected, and the lead would be gone. We saw it in a run: two mutants that make a test take 14 s, one that it still passes and one that it then fails. The full cold run (limit 36 s) called them survived and killed. The short limit (9 s) called both timeouts. Mutants that take 7 s stayed under it and kept their verdicts. With the old limit the one test waits as long as the full run does, so nothing is saved.

**Every listed test in a fork of the warm session**, as a cheaper confirmation. It cannot see a value computed at import, a test that reads the file or starts a process, or damage from the fork, which are the reasons for the cold run. It costs more than `--no-confirm` and its name would promise more.
