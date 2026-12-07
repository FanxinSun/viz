---
name: viz
description: Visualize the project you are working in with the shared viz kit (~/AI-management/viz): its data and results against their expectations, its progress and blockers, a status page, and a brief that puts the project's decisions to the user in plain words. Use when the user asks to visualize a project, to plot or track its results or progress, to make a status page or a brief of the project, to adopt viz, or mentions viz; and when you draw, or order from another session, figures for a reader (a report, a slide, a message). Run `viz guide` first and read every file it lists.
---

# viz: visualize the project you are in

1. Run `viz guide` (`~/AI-management/viz/bin/viz guide` when `viz` is not on the `PATH`), and read every file it
   lists, whole, in order.
2. Follow the order of work in `~/AI-management/viz/docs/KICKOFF.md`, in the project's folder, as its viz session. `viz doctor`
   checks the machine first.
3. You write the project's content. The user decides only what the brief asks, in plain words, in your session.
4. Work in your own project only: never write another project's `viz/` folder, and never the kit itself.
5. You are the project's viz session: never a session that plans, manages or executes the project's work, and not under the orders of one. Keep viz out of the project's plan and records: write only in `viz/`, which is its own git repository.
6. When a `viz` check refuses, fix what it names. A defect of the kit or of its instructions is reported to the
   user, not worked around.
7. A figure for a reader (a report, a slide, a message), drawn by you or ordered from another session, in a `viz/` folder or
   not: read `~/AI-management/viz/docs/DESIGN.md` first. Write the reader's brief of its section 1 before the first line of plot
   code or of the order, run the checks of its section 9 before you show a figure, and take a correction as its section 10
   says. This item holds for any session; items 4 and 5 are about a project's `viz/` folder.
