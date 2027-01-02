---
name: debugging
description: Find the root cause of a reported bug before changing code, and prove the fix with a test that fails without it. Use in a round that fixes what QA, a reviewer or a failed check found.
---

# Debugging

No fix without a cause: a change that only hides the symptom comes back.

1. Read the whole report: the steps, what was expected, what happened, messages and line numbers.
2. Reproduce it: run the test or the steps that show it. If you cannot, say what you tried; do
   not guess.
3. Look at what changed: `git diff` and `git log -p` for the files involved.
4. Trace backwards, from where it shows to where the wrong value or the missing step starts: what
   called this, and with what? Fix there, not where the error appears.
5. Compare with similar code of the repository that works, and name the difference.
6. State one hypothesis, "X causes it because Y", and check it with the smallest experiment: one
   test, one print, one changed value. One thing at a time.
7. Write a test that fails for this cause and see it fail. Fix the cause, see it pass, then run
   the whole test command.
8. Give each finding its `causes` entry: the problem, the line that causes it, quoted, why, and
   the test that fails without the fix.
9. If a second fix fails too, stop: the design may be wrong. Say so instead of piling up patches.

Remove the temporary output you added.
