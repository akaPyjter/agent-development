---
name: test-first
description: Write each planned test before the code it tests, see it fail, then write the least code that passes. Use when building the slices of an accepted plan.
---

# Test first

For each slice of the plan:

1. **Red.** Write the planned test, run it and see it fail for the reason you expect: the
   behaviour is missing, not a typo or a failed import.
2. **Green.** Write the least code that passes, as the design says. No option or abstraction that
   nothing uses.
3. **Tidy.** Remove duplication and improve names while the tests stay green.

Then run the whole test command of the project, not only your file, and name every failure you
cannot fix in your report.

## Tests that mean something

- Each test names the break it catches: a wrong branch, a missing side effect, a boundary, a bad
  input. A test that only a deliberate change could make fail tests nothing.
- Write expected values by hand, never with the code under test.
- Test behaviour where it shows: the response of a route, the stored data, what a user sees. Not
  the framework, not private structure.
- Use the real thing. Replace only what is slow or outside (network, clock), with its real shape.
- Unit tests for the logic; an integration test where parts meet, such as a request through the
  application to its storage, when the project can run one.
- Before you finish, imagine the code broken (a wrong constant, a missed branch, an empty
  result): a test must fail for each.

Where the code came first, see its test fail once: break the code, run the test, restore it.
