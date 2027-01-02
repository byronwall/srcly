# Faster `srcly mutate` runs

A design note, written before anything was measured or built. It says where a run's time goes, which shortcuts keep every verdict, which do not, and what to build first. What the command does today is in [`../mutation.md`](../mutation.md).

**Status:** written before any of it was built. What has been built since is in [`docs/mutation.md`](../mutation.md).

## The answer

- **Keep the copy of the checkout and make it cheap.** A run with no copy is not safe: it can turn a survivor into a kill, and srcly could not tell.
- **The copy is not where a long run spends its time.** It is a fixed cost, so cloning helps a run of 10 to 40 mutants and hardly changes a run of a thousand. Long runs spend their time in cold runs: a new process that runs every listed test, for each survivor and each mutant the warm session refuses.
- **Some of the largest gains are not new techniques.** `node --test`, `bun test` and every refused Vitest or pytest setup run one mutant at a time, though srcly can already run cold mutants side by side. srcly's own `client/` is one of them: a Tailwind plugin hook that does nothing keeps it out of the warm worker.
- **For pytest, the one new mechanism worth trying is a paused cold run**: start the real test command, stop it before it loads any project code, and fork it once per mutant. It pays only when starting up is a large part of a cold run, so it is measured first.

## Two rules

1. **The same verdict as today.** A shortcut that can give another verdict is not built, or is an option the user turns on and the report names.
2. **The user's files are never written.** This rules out hardlinks and mutating in place, which other tools offer.

## Where the time goes

| Part | What it does | Grows with | Floor |
| --- | --- | --- | --- |
| Copy | Two Git listings, about a dozen system calls per file, a link per package | files in the checkout; again for each extra copy, one after another | one clone per file |
| Checkout check (`Integrity`) | Reads dependency links and `git status`, three times | packages | about 0.1 s for 3,050 links, as documented |
| Start and baselines | Loads the runner, collects, runs every test warm with coverage and once cold | the listed tests | one full test run |
| Warm mutant, pytest | Fork, parse the file twice, compile it, run the covering tests to the first failure | mutants | the time to the first failure |
| Check of a warm kill, pytest | The same tests with no mutant, once per kill | kills | once per distinct list of tests |
| Warm mutant, Vitest | Transforms every module again, runs every listed file, one mutant at a time | mutants | transform one file, run the files that reach it |
| Cold run | New process, imports, collection, every listed test | survivors, refused mutants, timeouts; every mutant when there is no warm runner | the tests themselves |

For pytest, with S survivors, R refused mutants, T timeouts, J jobs and a cold timeout of L:

`cold part = (J − 1) · copy + ((S + R) · cold run + T · L) / J`

With no warm runner, for N mutants and K controls: `copy + cold run + (N + K) · cold run`. Nothing is divided by J, which is the waste layer 2 removes.

## What to build, in order

### 1. Clone the files, plan the copy once, make the extra copies side by side

Today each copy repeats the Git listings and copies file by file with `shutil.copy`, and the copies for parallel cold runs are made one after another before the first of them starts. Python's `shutil` never makes a copy-on-write clone on macOS.

- Split `copy_checkout` into a plan (the Git listings and the folder scans, once per run) and a step that applies the plan to a folder.
- Make each file with `clonefile` on macOS and `FICLONE` on Linux. When the file system cannot clone (ext4, a temporary folder on another volume), use `shutil.copy` as today. An error on one file falls back for that file.
- Give each clone the current time. A clone keeps the original's old time, and macOS removes old files from its temporary folder: cargo-mutants lost files in the middle of a run this way ([#611](https://github.com/sourcefrog/cargo-mutants/issues/611)).
- Clone from the checkout, never from the first copy: by then the tests have written caches and leftovers into it.
- Each cold worker makes its own copy, so the first cold run starts at once.
- Pass `--no-optional-locks` to `git status`. Without it Git may rewrite the user's `.git/index`, which breaks rule 2 today.

**What could go wrong.** The clone could change the original's metadata: srcly compares the first file before and after, and copies bytes from then on if anything but the access time moved. The tree could differ from today's: a test builds one checkout with every kind of entry and compares the trees that each method makes, by name, type, mode, link target and bytes. Extended attributes come along with a clone and do not with `shutil.copy`; no runner we know of reads them, and the note in `mutation.md` will say so.

### 2. Run cold mutants side by side when there is no warm runner

Send these mutants through `cold_runs`, which already gives each worker its own copy and first proves that the tests do not collide when they run at once. Controls still run first. It covers `node --test`, `bun test`, `--cold`, pytest under xdist, and any Vitest or pytest setup the warm runner refuses. Go wide only when it saves more than the extra copies and the probe cost, so small runs stay as they are.

This is the same machinery that confirms survivors today, so it adds no new way to be wrong. Load can push a slow mutant past its timeout, as it can in today's confirmations, so a timeout in a parallel run is run again alone before it counts.

### 3. Let `@tailwindcss/vite` run warm

srcly refuses a Vitest plugin with a hook that runs once per server, because such a hook may build something from a source file and keep it. In `@tailwindcss/vite` 4.1.17 that hook adds the server to a list that nothing reads ([source](https://github.com/tailwindlabs/tailwindcss/blob/v4.1.17/packages/%40tailwindcss-vite/src/index.ts)).

srcly cannot judge a hook from outside, so it keeps a short list of plugins that someone has read. An entry names the plugin, the versions read, the hooks it may have and a condition the worker checks on every run. Tailwind's real state is its set of class names, which only grows and only affects CSS. The condition is therefore that no CSS module that Tailwind processes is loaded. Another version, another hook or a loaded CSS module runs cold, as today.

### 4. Remove repeated work from the warm pytest session

Each of these leaves the verdict as it is:

- **One check per distinct list of tests.** The check of a kill runs tests with no mutant, so it depends on the list alone. Kills that share a list share the check, within one batch.
- **Work every child repeats.** Build the map of tests once, before the forks. Parse the mutated file once, not twice. Send the edit and a hash, not the whole file, so the parent process stays small and forks stay cheap.
- **Notice a finished child at once**, not at the next 20 ms poll.
- **Start the longest jobs first**, so the last ones to finish are short.
- **Count the cores the process may use**, which in a container can be fewer than the machine has. This one can move a mutant near its timeout, as `--jobs` does.

With a flaky test, one shared check now decides for a group of kills. If it fails, they all run cold.

### 5. Confirm Vitest survivors while the warm worker runs

Today the cold confirmations wait until the last warm mutant is done. They can start as survivors appear, in the other copies, so the run takes the longer of the two parts and not their sum. The collision probe must then include the warm worker. If it fails, the order stays as today.

### 6. A paused cold run for pytest, if the measurement supports it

Start exactly the cold command in one of the copies. srcly's pytest plugin, which every cold run already loads, stops it just before the first `conftest.py`. For each mutant srcly writes the file into that copy and the paused process forks. The child carries on as the real start would have: it imports the project with the mutant on disk, collects and runs every listed test.

Because the project is imported after the fork, this also covers what the in-memory swap refuses: module constants, default arguments, decorators and class bodies.

- **Nothing is loaded early or out of order.** Loading the project's libraries ahead of time would save more, but a library can behave differently depending on what `conftest.py` did first, and srcly could not prove otherwise.
- **A later pause** may follow: at the first event that could make the start depend on the mutant or the outside world (the target file is opened, a file is written, a process or a thread starts, a connection opens). Python's audit hooks report these. Python 3.13 reports `threading` under `_thread.start_joinable_thread`, so both thread events are needed. C code that opens files itself is not seen.
- **It has to agree before it counts.** Its first unmutated child must run the same tests with the same results as the cold baseline, and an unmutated child after each batch must do so again. Only a clean pass or a named failing test is final. Everything else runs cold, as today. A process with a second thread at the pause is not used.
- **It ships with a check mode** that runs each mutant both ways and fails on any difference.

**Gate.** It can save at most the share of a cold run spent before the pause. Build it only if that share is at least 30% on `server/` or on a small project whose `conftest.py` imports a lot. Below that, the gain does not pay for the code.

## What we expect to gain

Estimates. The first two Vitest figures rest on times already documented for another project (0.04 to 0.09 s warm, 0.8 to 1.8 s cold).

| Layer | Helps | Expected gain | How sure |
| --- | --- | --- | --- |
| 1. Clone and plan once | every run, short ones most | the copying 3 to 6 times faster on macOS; little on ext4 beyond the parallel copies | High that it is safe, medium on the size (from call counts) |
| 2. Cold mutants side by side | `node --test`, `bun test`, every refused setup | 3 to 5 times faster with 7 jobs on a long run | High |
| 3. Tailwind runs warm | `client/` and projects like it | about 2 times more, on top of layer 2 | High on the cause, medium on the size |
| 4. Repeated work in the warm session | pytest, large files and many kills | a quarter to a half of the warm part | High that it is exact, low on the size |
| 5. Confirm while warm runs | Vitest with many survivors | up to 1.5 times | High that it is safe, medium on the size |
| 6. Paused cold run | pytest modules with many survivors or constants | at most the start-up share of each cold run | Medium that it is safe, unknown size |

An example with made-up but plausible numbers: 100 mutants, 30 survivors, 1.5 s per cold run, 0.08 s per warm one, 7 jobs, and cold runs half as slow again when run together. Today, refused: 150 s. After layer 2: 32 s. After layer 3: 18 s. After layer 5: about 11 s.

**What stays slow.** A survivor still costs one run of every listed test. When the tests themselves take most of a cold run, nothing here makes that much cheaper. Naming fewer tests with `--tests` does.

## What we will not build

**No copy at all, with the operating system refusing writes to the checkout.** A mutant can itself cause a write, such as a changed path or a dropped guard. In a copy the write works and the mutant may survive. Refused, the test fails and the mutant reads as killed. The unmutated check passes, since without the mutant nothing writes, so srcly would back the false kill. No unprivileged and exact count of refused writes exists that would reveal it. The checkout is also live: an edit in the middle of a long run would void all of it. Refusing writes *with* a copy would be a real safety gain, because tests can still write through the links into `node_modules` and venvs. That is worth an issue of its own, not a speed layer.

**A copy of only the changed file, served through an import hook or a Vite plugin.** Only the loader sees it. Subprocesses, tests that read source files and tools that open files by path see the original, so a test that compares the two fails for no reason of the mutant's.

**Fewer tests to confirm a survivor.** Coverage shows which tests *run* a line, not which are *affected* by it. A test can read a value that an earlier test cached. Receipts can count how often the cold run finds a kill from a test outside the covering set. Until that count exists, and probably after it, this stays out of the default.

**Several survivors in one cold run.** A pass proves nothing: one mutant can hide another.

**All mutants compiled into one file with a switch**, as StrykerJS does. The code that runs is then not the mutant's code, which is what a cold run is there to rule out. It also cannot hold module-level changes or the user's own patches.

**Other ways to copy.** A Git worktree writes into the user's `.git` and leaves out uncommitted work. A hardlink or a link to a checkout file is the user's own file. A copy kept between runs must be read in full to prove it is clean, which costs more than a fresh clone. Cloning whole folders brings ignored files and `.git` along, and Apple's manual advises against it.

**Running the likeliest killer first.** It would change which failure comes first, and with it the kill's strength and the named test. It could be an option later.

**Invalidating only the mutated module in Vitest.** It may save a lot with a slow transform, but a stale module can give a false kill, and no cold run checks kills. It needs the plugin list from layer 3 to cover every plugin in use, and a measurement first.

## Reusing a finished result

This belongs with `--resume`, not in a layer here. The rule it needs:

- **"Unchanged" must mean everything the tests can read**, not only the function, its tests and the command. A changed helper, fixture, `conftest.py`, data file, lockfile, installed package, interpreter, environment variable or srcly version can each change a verdict. Hash every file the copy holds, and the rest beside it. Store keyed hashes of environment values, never the values.
- **With the same key, every finished row can be reused.** That is as sound as running again, and it covers a run that was stopped.
- **When only test files changed**, a kill can be reused if the tests that ran before it, and the one that failed, are the same and in the same order. This rests on an assumption srcly cannot prove: that loading a new test file changes nothing for the old tests. So reused rows say that they are reused, a sample of them runs again, and one disagreement drops all reuse for that run.
- **A survivor is reused only if no new or changed test runs its lines.** Otherwise it runs in full. Running only the new test files would be wrong for the same reason as confirming with fewer tests.

PIT calls the dependency assumption behind its incremental mode [unproven](https://pitest.org/quickstart/incremental_analysis/), and StrykerJS lists [changes its mode does not see](https://stryker-mutator.io/docs/stryker-js/incremental/). Neither should be on by default here.

## What other tools learned

- **Shared processes and reused results are where wrong verdicts come from.** A proposed Stryker.NET fix describes state left in a reused test process causing both false kills and false survivors ([#3897](https://github.com/stryker-mutator/stryker-net/pull/3897)). mutmut's guide warns that forked workers inherit what the setup left behind and offers a cleaner fork server ([README](https://github.com/boxed/mutmut/blob/main/README.rst)).
- **mutmut came to the same conclusion about survivors.** Its `confirm_survivors` option reruns the whole suite because a chosen set of tests can miss a killer. srcly does this by default.
- **"Nothing ran" must never read as "survived".** StrykerJS reported every covered mutant as survived after a Vitest release changed how test names match ([#6210](https://github.com/stryker-mutator/stryker-js/issues/6210)).
- **Nobody has found a good number of jobs.** cargo-mutants advises starting at 2 or 3 and warns above 8 ([guide](https://github.com/sourcefrog/cargo-mutants/blob/main/book/src/parallelism.md)).

## Measure first

Each on srcly's own `server/` and `client/`, the same functions each time, the median of at least three runs, with the other load on the machine written down.

| Measurement | Decides |
| --- | --- |
| Copy time split into Git, files and links; `shutil.copy` against a clone; 1, 2, 4 and 8 copies at once | Layer 1, and whether links cost more than files |
| A file's metadata before and after a clone, on APFS, Btrfs and XFS | Whether cloning is allowed |
| 1, 2, 4 and 7 cold runs at once against one alone | Layer 2's gain, and how many jobs |
| A warm Vitest mutant split into transforming and testing | Layer 3's gain, and targeted invalidation later |
| Kills per distinct list of tests; time in a child before its first test; time to fork with many jobs waiting | Layer 4 |
| A cold pytest run split at the pause, the first later trigger, the end of collection and the end | Layer 6's gate |
| Warm survivors that the cold run killed, by whether the failing test was a covering one | Whether confirming with fewer tests deserves another look |

**Holding the verdicts.** A fixed set of mutants on small example projects, and one on `server/` and `client/`, runs through the old path and the new one. The test compares every row: outcome, first failing test, and whether it ran. Each layer keeps a switch to the old path so that the test can run both.

## Not verified

- The times and ratios above. Nothing was run.
- How many projects have a single thread when pytest pauses. Numerical libraries on Linux start threads at import.
- What `FICLONE` returns inside a container. The fallback covers it either way.
- Whether `--ff` or `--nf` in a project's pytest options makes one cold run's test order depend on the previous mutant, since cold runs in one copy share `.pytest_cache`. If so, it affects today's verdicts and needs its own fix.

pytest's start order, pytest-cov's hook, Python's audit events, Tailwind's plugin and Apple's `clonefile` manual were read in their sources for this note.
