# Good code

What holds in every repository. Where the repository does it another way, its own way wins: code
that looks like its neighbours is worth more than code that follows a book.

## Reuse before you write

- Search first for the function, component, helper, pattern or library that the project already
  has. Extend or move what is there: a second copy is a bug that has not happened yet.
- Write something new only when nothing fits, and know why the nearest one does not.

## Structure

- Code goes where the project keeps that kind of code. A module has one subject, a function does
  one thing at one level of detail.
- Names say what a thing is or does, in the words of the project (SPEC.md, the story).
- No abstraction, setting or layer that nothing uses today. Three similar lines are fine.
- Delete what your change makes dead.

## When it grows and when it fails

- Know how much it holds, as a number. A list that grows has a limit or is read in parts, no query
  runs once per item, nothing reads a whole table or file to find one thing.
- A call that leaves the process has a time limit. A step that can stop half way leaves nothing
  broken, and doing it twice is safe.
- Check what comes in at the edge, once. Inside, trust it.
- No error is swallowed: handle what you can act on, and let the rest fail loudly with what
  somebody needs to find it.

## Tests

- Every behaviour that you add or change has a test that fails without it.
- Unit tests for logic. Integration tests where the parts meet: a route over HTTP, the database,
  the file system, another process.
- A test says what broke when it fails. Expected values are written out, not computed the way the
  code computes them. The real thing is better than a mock.

## Comments

- In English.
- A new source file opens with what it is for, and with the folder of the spec it came from
  (`docs/specs/NNN-name/`).
- A comment says why, or what a reader cannot see in the code: a rule, a limit, a trap, where the
  other half is. It does not repeat what the line does.
- No bare `AC-n` or `SEC-n`: these numbers start again with every feature.
- A comment that your change makes false changes with it.

## Libraries

- The version in the files of the project decides how a library is used. When you are not sure,
  read the official documentation of that version.
