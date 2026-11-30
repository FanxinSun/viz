# KICKOFF: starting viz in a project (one page)

For an agent whose user asked it to visualize the project it works in, or to adopt viz there, and for a user who wants that. Read the three
files that `viz guide` lists, whole, before the first command. The session is the project's viz session, never a session that plans, manages or executes the project's work (ADOPTING's standing rules). This page is **the order of work**: each step is one line, and the item of
`~/AI-management/viz/docs/ADOPTING.md` with the same number says how it is done. `HOWTO-agents.md` is the manual afterwards.

## The words to give the session

> Read the files that `~/AI-management/viz/bin/viz guide` lists and adopt viz in this project, in the order of `KICKOFF.md`, as this project's viz session: work only in `viz/`, which is its own git repository. Write the
> brief yourself, from this project's own references and documents. Ask me only the decisions, in plain words, in this session.
> Commit and push as this project's own rules say.

These words are also the user's request for the scaffold.

## The order of work

1. **Set up** (item 1): `viz doctor`; when `viz` is not found, `~/AI-management/viz/install-viz.sh` first.
2. **The folder** (item 2): `viz scaffold --project <root>`, or `--missing-only` when `viz/` exists; review what is there.
3. **The steps ledger** (item 3): `viz ledger seed --doc <the plan> [--progress <its progress log>] --out <proposal>`, check it against the plan, `viz ledger accept <proposal>`.
4. **Declare** (item 4): `viz question add`; the stages, `products_root` and `plan_doc` in `viz/project.yaml`; the products with their seals, the parameters and the
   views by hand; `viz block add`; then `viz watch list` and `viz products list`.
5. **Inventory** (item 5): `viz brief inventory --refs <references folder> [--hepdata <folder>]`.
6. **The first build** (item 6): `viz iter open "data as found" [--id it1] [--step <step id>] [--question Q1] [--config <file>]`, `viz build`, `viz iter close --reason "<why>"`; nothing is shown yet.
7. **The brief** (item 7): `viz brief draft`, replace every `TODO`, `viz brief check`, `viz brief build`; the reader test.
8. **The parts the project's documents set** (item 8): each with its file and quote, checked by the tool.
9. **The user's answers** (item 9): the user reads the brief; `viz decisions answer "D1: yes"`; then edit `viz/watch.yaml`.
10. **The first verdicts** (item 10): `viz iter open "<what it measures>" [--id it2] [--step <step id>] [--question Q1] [--config <file>]`, `viz build`, `viz status`, `viz pdf`, show the pages, `viz iter close --reason "<why>"`.
11. **Records, registration, git** (item 11): `viz register`; commit in `viz/`'s own repository.

## What is asked of the user

**During the adoption, only the decisions, in plain words, in the project's viz session**: a brief: its pictures first, then a few decisions, each saying what it is, what is proposed
and why, every word and id defined, answered `D1: yes`, `D2: no` or `D3: <what they want instead>`. Nothing is applied before that. **Commits and pushes follow the project's own rules**; a project whose rules ask for the user's yes gets that question outside the decisions.
