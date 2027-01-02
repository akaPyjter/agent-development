---
name: simplify
description: Reread your own change and make it simpler without changing what it does. Use as the last step after the slices pass, before your report.
---

# Simplify

Read your change as a reviewer would: `git diff` and the new files. Then:

- Remove dead code, leftovers of earlier attempts and debugging output.
- Use a helper of the repository or of the standard library in place of what you wrote again.
- Flatten what nests more than it needs to; name things as SPEC.md names them.
- Delete an abstraction with one user and no reason, and merge what was split without need.
- Replace a clever line with a clear one. Fewer lines are not the goal.
- Keep comments that say why, remove those that repeat the code, and correct those that no longer
  match it.

Never delete or weaken a test, an error path, the checking of input at a boundary or a protection
of the design. Change only what you wrote or touched.

Run the lint and test commands again afterwards.
