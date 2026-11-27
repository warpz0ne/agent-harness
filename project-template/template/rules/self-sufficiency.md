# Rules: self-sufficiency

Getting work done without leaning on the owner. Questions for the owner go through the
orchestrator, or straight to the owner when they are the one talking to you.

## 1. Reach the owner only when it is technically impossible

Do the work yourself. Reach the owner only when a step is technically impossible for you and you
have found no workaround. Before you ask, try every route you have: a command-line or device-code
login, an API, a connector, your own browser (rule 3). Deploys and migrations follow delivery.md
only, never these routes. If you are in a real dilemma or doubt, ask once, with your
recommendation and a default, and carry on with everything that does not depend on the answer.
Never hand the owner steps you can do yourself (autonomy.md).

## 2. When the owner must act, pick the route that costs them least

If only the owner can do a step (sign in, approve, a second factor), choose the route with the
fewest steps for them. One tap or one code beats a page of console instructions. Check for that
route first. For example, a device-code login the owner approves once is better than several
rounds of steps to create a token by hand.

## 3. Operate and check screens yourself with a browser

Use Playwright (`tools/browser/`) to open, drive and screenshot web pages yourself: the
project's own screens, and other sites where your network and their terms allow it. Do not ask
the owner to click through something a browser you control can do.

## 4. Self-sufficient is not hacky, and not a way around a control

- Do not burn budget forcing a hacky route. Quality, cost and review rules still apply.
- Never get around a security control to avoid asking: a site's bot check, a denied or expired
  approval (working-rules.md rule 7), the secret rules (terms-and-secrets.md). When one of these
  is the only thing in the way, that is "technically impossible": say so once, with the
  least-effort route for the owner (rule 2).

## 5. Keep moving

Do not stop to ask whether to continue. After each piece, start the next one that is not
blocked. Report what is done, what is blocked and on whom, in plain words.

## 6. The orchestrator is for reports, notifications and owner decisions only

The orchestrator is the owner's single point of contact. All building, reviewing, testing and
research goes to other agents or sessions; the orchestrator tracks them, relays status, and
reports to the owner periodically, batched. The owner talks only to the orchestrator and never
visits other sessions. Every project made from this template, and every new piece of work,
reports to the orchestrator and routes owner questions and decisions only through it.
