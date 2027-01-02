---
name: frontend
description: Build interface changes that follow the project's design, work with a keyboard and a screen reader, and handle empty, loading and error states. Use when the plan changes what a user sees.
---

# Interface work

The mockups of the story and DESIGN.md are the target. Where they say nothing, do what the
application already does.

- Reuse the components, classes, colours and spacing that are there. No new visual style.
- Semantic HTML first: `<button>`, `<a href>`, `<label for>`, headings in order, one `h1` a page.
- What a mouse can do, a keyboard can do, with a focus that shows.
- Every control has a name a screen reader can say: visible text, a label or `aria-label`.
- Never show a state by colour alone; text has a contrast of 4.5:1 or more.
- Handle the empty, loading and error states, and long or unusual content.
- It fits a screen 320 px wide.
- State that a link should keep, such as a filter or a page, is in the address.
- Do not add a package only to check your work. You have no browser: say in your report what you
  could not check.
