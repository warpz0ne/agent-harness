# Rules: rendered output and design

Anything the owner will look at (pages, PDFs, screens, maps): how it is scored, checked and
shown. Questions for the owner go through the orchestrator. Graders that read only text can
pass an artifact that looks poor when rendered, so these rules score what the owner sees.

## 1. Graders score the rendered output

Any visual deliverable is scored from images of the actual rendered pages and screens, not from
its text or code. A text-only score never counts as a pass for something the owner will look at.

## 2. A map is a real map

A map has a real basemap, legible place labels, and routes you can tell apart, on screen and in
print. Never schematic dots, lines and boxes. Never write a brief constraint (such as "no new
dependencies" or "no external assets") that rules out the core of a deliverable without a card
to the owner first.

## 3. Check data completeness on the final artifact

Data-completeness checks run on the final artifact, not only on intermediate data: count what
is missing, sample or unverified on the finished pages. Sample data must not make an incomplete
artifact look complete. When much of it is sample, say so in the card's first line.

## 4. Design gate before the owner sees it

Use a written design rubric with anchors for each score: type and readability, layout and
hierarchy, map legibility, print, tone of replies. Score it from rendered images, by a reviewer
from a different company than the builder. Nothing visual reaches the owner until it passes.

## 5. Calibrate every rubric against a known-bad example

Before trusting a rubric, score a known-bad example with it; it must score 2 of 5 or lower.
A 4 of 5 must mean the owner would actually like it. Show the owner one rendered sample page
before building the full set.

## 6. Cards link something the owner can open

Cards that ask the owner to judge an artifact link something the owner can open on a phone or
laptop (a web page or a shared file), never a path on an agent's computer.

## 7. A fix counts only when the rendered result is checked again

Code checks (for example "labels don't overlap") and text fixes are not proof that it reads
well. A review that ran 0 tests is not a pass.

## 8. "Finished" means the owner's check passed

"Finished" means the owner's check passed, not that the agents' own bar was met.

## 9. Diagrams are text-based and rendered reproducibly

Every diagram a reader sees is a committed text source (for example D2 in sketch mode),
rendered with a renderer pinned at an exact version in a committed lockfile, never a CDN or a
global install. The rendered output loads no external resources (no web fonts, scripts or
remote images). No hand-drawn image files. Labels stay inside their shapes and the frame;
check the rendered result (rule 7).
