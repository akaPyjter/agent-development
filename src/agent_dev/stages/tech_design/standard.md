# What a good design looks like

A developer builds from it without asking anybody, and a tester knows what to check. Two developers
would build things that fit together.

- **It stands on the code.** Every file, function, route and table that it relies on exists, or the
  design says that it is new. What it says about today is quoted. What it says about a library comes
  from that library's documentation for the version in use.
- **It is as small as the story allows, and follows the repository.** The patterns, names and
  libraries of the application are used. A mechanism that nobody asked for earns its place only when
  leaving it out does harm that nobody would notice in time, or when adding it later is expensive:
  the form of stored data, a public interface, money, security.
- **It is designed for a hundred times today's use, and built for today's.** What is expensive to add
  later is decided now: how data is stored and identified, what keeps one user's data from another,
  that a list can be read in parts, that an entrance has a limit. What is cheap to add later (a
  cache, a queue, a second instance) gets no code, only the place it would go and, in `left_out`, the
  sign that it is time. Leave the door open; do not build the room.
- **It is safe as built, not only when configured.** The safe way is the default, and a missing
  setting stops the application instead of opening it. Every entrance has its protection or the
  reason it needs none. Every protection names the attack, the place and a check that fails without
  it.
- **Nothing breaks it half way.** A list has a limit, a call that leaves the process a time limit, a
  write survives being made twice, and a failure in the middle leaves nothing broken, unless the
  point does not arise here.
- **It says what happens, not how good it is.** "The title is escaped with `html.escape` where it is
  put into the page", not "the input is handled securely". A number where there is one.
- **Its length follows the feature.** A small change has a few lines in each part, and a part with
  nothing to say stays empty. A design that is longer than the code it describes is too long.
