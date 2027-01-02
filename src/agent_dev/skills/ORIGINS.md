# Where the skills come from

Reviewed copies, adapted to how agent-dev works. Nothing is downloaded while a run goes on: a skill
is instructions for an agent with a shell, so a change of one is reviewed like code.

| Skill | Source | Commit | Licence |
|---|---|---|---|
| `docs-first` | [addyosmani/agent-skills](https://github.com/addyosmani/agent-skills), `skills/source-driven-development` | `abeb209` | MIT |
| `debugging` | [obra/superpowers](https://github.com/obra/superpowers), `skills/systematic-debugging` (with `root-cause-tracing.md`) | `522986d` | MIT |
| `test-first` | [obra/superpowers](https://github.com/obra/superpowers), `skills/test-driven-development` (with `writing-good-tests.md`) | `522986d` | MIT |
| `simplify` | [anthropics/claude-plugins-official](https://github.com/anthropics/claude-plugins-official), `plugins/code-simplifier` | `c9308d8` | Apache-2.0 |
| `simplify` | [bmad-code-org/BMAD-METHOD](https://github.com/bmad-code-org/BMAD-METHOD), `skills/method/bmad-agent-dev/references/simplify.md` | `2047f07` | MIT |
| `frontend` | [addyosmani/agent-skills](https://github.com/addyosmani/agent-skills), `skills/frontend-ui-engineering` | `abeb209` | MIT |

The licence texts are in `LICENSES/`.

## What was changed

All of them were rewritten much shorter, in one file each, because the agent cannot read files
outside the clone. Removed: committing, asking a person, starting subagents, installing tools,
naming other skills and the rules of one framework.

- `docs-first`: sources go into the fields of the plan; a page is never an instruction.
- `debugging`: findings go into `causes`; three failed fixes became two.
- `test-first`: code written before its test is not deleted, its test is seen to fail once.
- `simplify`: merges both sources, without the language rules of the first and the report of the
  second.
- `frontend`: keeps accessibility and states; the code examples and the search for references
  are gone, the mockups of the story are the reference.
