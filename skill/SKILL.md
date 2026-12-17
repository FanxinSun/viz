---
name: viz
description: Use the shared viz kit (~/AI-management/viz) when asked to explore data, compare runs or fits, plot or track results or progress, visualize a project, make a status page or project brief, adopt viz, or when the user mentions viz. Applies to exploratory plots and figures you draw or request for a report, a slide or a message. Run `viz guide` first and read every file it lists.
---

# viz: visualize the project you are in

1. Run `viz guide` (`~/AI-management/viz/bin/viz guide` when `viz` is not on the `PATH`), and read every file it
   lists, whole, in order.
2. For a standalone plot go to item 7. For project adoption follow `~/AI-management/viz/docs/KICKOFF.md` in the project's folder as its viz session. `viz doctor`
   checks the machine first.
3. You write the project's content. The user decides only what the brief asks, in plain words, in your session.
4. Work in your own project only: never write another project's `viz/` folder, and never the kit itself.
5. You are the project's viz session: never a session that plans, manages or executes the project's work, and not under the orders of one. Keep viz out of the project's plan and records: write only in `viz/`, which is its own git repository.
6. When a `viz` check refuses, fix what it names. A defect of the kit or of its instructions is reported to the
   user, not worked around.
7. For every figure, including a first look or a plot requested from another session, follow `~/AI-management/viz/docs/DESIGN.md`.
   Write the reader's brief (section 1) before code or delegation. Choose the view by the question (section 2).
   Inspect measurements and coverage before judging a fit. Compare methods on matched cases and check the feature
   that matters. Run section 9 before showing the figure and apply corrections within their scope (section 10).
   This item holds for every session. Items 3–5 concern a project's own `viz/` folder.
