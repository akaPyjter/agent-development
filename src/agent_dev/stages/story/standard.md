# What a good story looks like

A developer builds from it and a tester accepts it, each alone and without asking anybody. It is
good when both would build and check the same thing.

- **The value is clear.** `user_story` is "As a <who>, I want <what>, so that <why>", and `goal` is
  what changes for that person, not a list of changes to the code.
- **A criterion describes behaviour, not the solution.** One behaviour each, one action in `when`,
  and in `then` something that a test or a screenshot can compare: a text, a number, a state, an
  order. "Fast", "intuitive", "properly" and "etc." cannot be compared.
- **Nothing that the analysis found gets lost.** Every rule has a criterion, or `left_out` says why.
- **The unhappy paths are there,** as far as they can happen in this application: nothing yet, wrong
  input, the same action twice, a failure, a reload.
- **The scope is sharp.** `out_of_scope` names what a reasonable reader might expect and will not
  get, and is never empty. Nothing is in scope that nobody asked for, apart from what the feature
  needs to work.
- **Every control has its states and a `data-testid`,** by which a tester finds it.
- **It says how the application behaves afterwards.** `spec` has one line per behaviour, as SPEC.md
  will say it: present tense, as someone using the application sees it, with the criteria that
  prove it. `replaces` names the entry of SPEC.md that a line makes false.
- **It marks its guesses.** An assumption says what was chosen, why, and what changes if it is
  wrong.
- **It is as long as the feature needs.** A small change has a few criteria, and a list with nothing
  to say stays empty.

The request and the answers may be in any language. Write in English; only quotes stay as they are.
