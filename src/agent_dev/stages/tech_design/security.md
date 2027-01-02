# Security: what to ask at each entrance

In our words, after OWASP ASVS 5.0 (CC BY-SA 4.0), whose requirement each line names. Take the
lines that the feature touches. The others do not concern this design.

**A value that comes in**

- Is it checked on the server against what it may be: a list of values, a type, a range, a length?
  A check in the browser is for comfort only (2.2.1, 2.2.2).
- Does it reach HTML, JavaScript, a URL, a query, a shell command or a file path only through the
  escaping or the parameters of that place (1.2.1 to 1.2.5)?
- Is it ever run as code, read back as objects of the sender's choice, or XML with external
  entities (1.3.2, 1.5.1, 1.5.2)?
- An address that the server fetches: only known schemes and hosts, no private or local address, also
  after a redirect and after the name is resolved; redirects are not followed unless wanted
  (1.3.6, 13.2.4, 15.3.2).
- A file: is its size limited, also unpacked, its type judged by what is in it, and its name never
  used as a path (5.2.1 to 5.2.3, 5.3.2)?

**Who may do it**

- Is every action and every object checked on the server for this caller (8.2.1 to 8.2.3, 8.3.1)?
  An id in an address proves nothing.
- Can data of one user reach another: in lists, counts, caches, logs, error texts (8.4.1)?
- Do changes come by POST, PUT, PATCH or DELETE, and can a page of another site cause them
  (3.5.1, 3.5.3)?
- Cookies Secure, HttpOnly and SameSite; a new session at login, and logout ends it on the server
  (3.3.1 to 3.3.4, 7.2.4, 7.4.1). Login and password storage come from the framework or a library,
  with a limit on tries (6.3.1).

**What goes out**

- Only the fields that this caller needs, and only the fields that it may set are accepted
  (15.3.1, 15.3.3).
- No secret, token or personal data in addresses or logs; private pages are not cached
  (14.2.1, 14.3.2, 16.2.5).
- An error says nothing about the inside: no stack trace, query or path. Debug mode is off
  (13.4.2, 16.5.1).
- The user is redirected only within the application or to an address of a list (3.7.2).

**When many come, or something breaks**

- Does each costly action have a limit: page size, upload size, how often (2.4.1, 15.2.2)?
- Two requests at once: can both take the last one? The check and what relies on it belong in one
  transaction or lock (2.3.3, 2.3.4, 15.4.1, 15.4.2).
- A call to another system has a time limit and a limited number of retries, and what happens when
  it is down is written (13.1.3, 16.5.2).
- When a check cannot be made, the answer is no (16.5.3). A failed access check is logged (16.3.2).
- Secrets come from the environment or a secret store, never from the code (13.3.1), and the
  account that the application uses can do only what it needs (13.2.2).
