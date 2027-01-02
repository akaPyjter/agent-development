# Now: plan

Change nothing yet: your answer is the plan. The program checks it, and whatever you write into the
repository now is thrown away.

1. Read what applies. Follow every value and call that the feature touches through the code.
2. Look for what you can reuse: functions, components, helpers, patterns, libraries. Name it in
   `reuse` with the line that declares it. For each new function or module, say in `new` what you
   searched for and why the nearest thing does not fit.
3. Check what you are not sure of: first the version of the library in the files of the project,
   then its documentation.
4. Cut the work into `slices`. After each one the application works. Every criterion and protection
   belongs to one. `covers` holds their numbers alone, AC-n and SEC-n: a rule or an edge case counts
   with the criterion that it comes from.
5. Name the tests: unit tests for logic, integration tests where parts meet, each with the break
   that it would catch. Name in `guards` the existing tests that fail if you break what you touch.
   The test command of the project must run every planned test.
6. In a turn that fixes or changes what was built: find the root cause before you think of a fix.
   Quote it in `causes` and name the test that fails without the fix. Read the QA report or the
   comment again.
7. Now attack your own plan as a reviewer who wants it to fail: what breaks that works today, what
   is missing, what is more than the story needs, where did you guess? Write what you found in
   `weak_points` and change the plan for it. Accept it only when you would build it as it is.

Keep it short. The design says much already, and the plan repeats none of it: a plan longer than the
code that it describes is wrong.

Return `blocked` with one precise `question` only when a decision is the user's and no reasonable
choice is left.
