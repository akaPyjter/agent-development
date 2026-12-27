# What a good analysis looks like

A Product Owner, an architect, a developer and a tester work from it, each alone. It is good when
all four would build and test the same thing.

- **It describes behaviour, not the solution.** Someone could replace the whole implementation
  without making a rule false. Files, classes, addresses and libraries belong only in `today`, as
  proof.
- **Every rule can be checked.** One sentence, one behaviour. A tester can answer it with yes or
  no. "Fast" and "clear" cannot be checked; a number or something visible can.
- **Examples carry the meaning.** They use the names, numbers and texts a user would really see.
  Each rule has the usual case, and more where it could be misread: at its limit, and where it says
  no.
- **It covers what users will meet:** nothing there yet, one, very many, wrong input, the same
  action twice, data from before the feature, somebody else at the same time. Only what can happen
  in this application and has no obvious answer.
- **It proves what it says about the application** with a quote from the code, or says what was
  searched for in vain.
- **Nothing is in it that nobody asked for,** apart from what the feature needs to work. Good ideas
  beyond that go to `out_of_scope`, so that everyone sees they were considered.
- **It marks its guesses.** An assumption says what was chosen, why, and what changes if it is
  wrong.
- **It uses one word for one thing,** the word that the application or KNOWLEDGE_BASE.md uses for
  it. Short, plain sentences, no jargon that a user of the application would not know.
- **It is as long as the feature needs.** A small change has two or three rules, and a list without
  anything to say stays empty.

The request and the answers may be in any language. Write in English; only quotes stay as they are.
