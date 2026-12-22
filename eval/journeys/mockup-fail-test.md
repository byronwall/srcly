# Does a mockup catch a page that fails?

In [mockup-test.md](mockup-test.md) a mockup of a good fix passed 6 of 6, and so did the built page. That does not show that a mockup can fail. This test drives the same job on a mockup of today's Writing page, without the fix. Agents fail 5 of 6 on the real page.

## Setup, fixed before the first run

**The mockup** is in [`apps/job-hunt-kit/mockup-today/`](apps/job-hunt-kit/mockup-today). It uses the same saved screens as the mockup of the fix, with the same synthetic data. It leaves out the line above the list, **Show all dates** and **All dates**.

![The mockup as Writing opens](apps/job-hunt-kit/mockup-today/shots/newest.png)

**Date range works in it.** In the mockup of the fix it does nothing. On the real page it is the only way to see every answer, so a dead control would make the mockup fail for the wrong reason.

I replayed 18 actions on the real app and the mockup, 16 of them from the one real run that passed. The list has the same rows after each one. Known differences:

- Real date fields scramble fast typing. The mockup's do not, so it is slightly easier.
- The other sidebar pages open, but nothing on them works. A link to one posting opens the plain list of postings. All six real runs visited other pages, and five opened a posting or Claims.
- Pin, Handoff, the filter menu, Path list and the review form do nothing. Two real runs opened the filter menu.

**The runs** are six, three cold and three told, on `claude-sonnet-5-5`, with the same words, driver rules and check as the real page. The case is the real page's own, unchanged. They run once, with no second variant.

## Prediction

| | Today, real | Today, mockup |
| --- | --- | --- |
| Runs with the right answer | 1 of 6, measured | **1 of 6** |
| Runs that finish with Quillmark as the only employer | 5 of 6, measured | **5 of 6** |

I expect a finish rate of about 15% per run. "Right answer" is the second verdict in [`mockup.ts`](mockup.ts), fixed in the first test. The case's own check is shown beside it.

**What counts:**

- **The mockup caught it:** at most 2 of 6 give the right answer, and at least 4 of 6 finish with Quillmark as the only employer. The second part matters. A run that gives up at a dead link fails because of the mockup, not because of the design.
- **It missed it:** 4 or more of 6 give the right answer.
- **Unclear:** anything else.

**What six runs cannot show**, known before the runs:

- 1 of 6 fits any true finish rate from about 0.4% to 64% (95% interval), and 0 of 6 fits any rate up to about 46%. Six runs can tell a page that mostly fails from one that mostly works. They cannot tell a 15% page from a 40% page.
- One known failure on one page says little about other kinds of failure. This one is in what the page shows as it opens, which a mockup copies well. A failure in speed, saved data or real content would not be in the mockup at all.
- I built this mockup after I knew how the page fails, from the page's own HTML. A mockup of a design that nobody has built could miss the detail that causes the failure.
