# browser

A small Playwright helper so agents open, drive and screenshot pages themselves
(rules/self-sufficiency.md rule 3).

- `node tools/browser/shot.mjs URL OUT.png [WIDTH] [HEIGHT]` saves a full-page screenshot and
  prints the page title, any page errors, and how far the page overflows sideways (0 is good).
  Exit code 1 if the page had errors or did not load.
- It uses the `playwright` package already on the machine. If there is none:
  `npm install --no-save playwright && npx playwright install chromium`.
- Screens the owner will judge are scored from these images, never from code or text
  (rendered-output-and-design.md rule 1). Render from synthetic data only (delivery.md rule 4).
- Never use it to get past a site's bot check or sign-in protection (self-sufficiency.md rule 4).
