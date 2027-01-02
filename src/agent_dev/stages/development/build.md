# Now: build your plan

Your plan passed the checks. Build it slice by slice, and let the application work after each one.

1. For each slice: look at what it reuses, write its tests and see them fail for the right reason,
   then write the code until they pass.
2. When all slices are done, read your whole diff once more and simplify it: no duplicate, no dead
   code, nothing that nothing needs, names that say what they mean, comments that are still true.
3. Run the lint, build and test commands of the project and fix what fails. Read what they print: a
   command that ran is not a command that passed.

Where the plan turns out wrong, do the right thing and say so in `deviations`. Return `blocked` only
for a decision that only the user can take.
