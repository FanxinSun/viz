# HOWTO, for agents: working with a project's `viz/` folder

An operating manual for after the adoption, two pages. Setting a project up, the standing rules and the decisions are `ADOPTING.md`. Commands take
`--project DIR`, else walk up to the first directory with `viz/watch.yaml`; `viz --help` lists them.

## Read, in this order

0. **The blind eye sheet**, when the iteration has one (`viz blind`): look and record what you see before any computed verdict (below, "Eye verdicts").
1. **`viz/out/INDEX.md`**: what needs attention: the build in words, the Attention and Checks blocks, one table per layer, the commands.
2. **`viz/out/SCORECARD.md`**: each parameter's verdict, its reason, the expectation, the figures, and the action.
3. **`viz/out/STATUS.md`** (written for the user): the project's state: where the investigation stands, what still disagrees, what
   progressed, what is blocked. `INDEX.md` lists the files in this order, and the user's pages after them.

**Quote cards, not images.** A figure's numbers are in its card (`viz show <figure>`: caption, numbers, verdicts, inputs).
**Then look at the image** as the double check: it is the eye's chance to catch what the computation misses.
`viz why <param>` gives a parameter's definition, expectation with source, history and figures; `viz compare <A> <B>` any two iterations.

## Changing the declarations

Parameters, products, seals and views are declared as `ADOPTING.md`, item 4, says. Never invent a significance rule or an `on_unexpected`: propose it in
the decisions of `viz/brief.yaml`; write it into `watch.yaml` after the answer (item 9).

## Iterations

```bash
viz iter open "<what changed and why>" [--id <id>] [--step <step id>] [--question Q2] [--targets a,b] [--predict a:higher,b:lower] [--config <file> [<file> ...]] [--executor "<who>"]
viz build               # exit 0; 2 = a value is unknown; 3 = a check failed
viz iter close --reason "<why the verdicts came out so>"
```

Name the **step of the steps ledger** the iteration serves (`viz ledger list`), the
**targets** the change should move and, where you can, the **direction** of each. A change in a non-target is a side effect and is flagged. A build that failed a check closes only with `--with-failing-checks`, and says so.

## When to build

The viz session builds when the project has new products: it reads the project's steps ledger and progress log, which
it never writes, to see that a step closed, and opens an iteration for it. Nothing of viz goes into the project's
records.

## Eye verdicts: blind first

1. `viz build`, then `viz blind`: the iteration's figures without any computed verdict.
2. Look, and record what you see **before** you open the scorecard:
   `viz eye <param> <verdict> --by "agent (<model>)" --note "<what you saw>"`. The verdict is one of `as_expected`, `improved`,
   `worse`, `unexpected`, `unchanged`, `watch`, `unknown` (also `as expected`, and `cannot tell` for `unknown`); `--figure`,
   `--iteration` and `--seen-computed` are optional.
3. Only then open `SCORECARD.md` and run `viz eye report`, which compares the eye with the computation. A disagreement is an
   attention item; when the eye caught what the computation missed, add a computed check for it.

## Probes, ledgers, the plan, staleness

- **Probes** (`viz probe list`, `viz probe run <id>`) vary one knob and cost compute: without `--yes` the command only says what it
  would run (exit 1); `--yes` needs the project's compute approval.
- **Pin** a cited figure so that it outlives the next build and is committed: `viz pin <figure id>`.
- **Ledgers** (`viz ledger`, `viz question`, `viz block`, `viz eye`) hold states and **never an order**. Use the commands, not the files.
  `viz block add` for what stops you; the build raises the automatic blockers itself. When one takes over the cause of a blocker you
  declared, resolve yours as superseded and name the automatic one (`viz block resolve B1 "superseded by auto-…"`): the build does not link the two.
- **Analysis and reporting** follow `DESIGN.md` sections 1–2 and 9–10. Run `viz set-check` for sets.
- **The standing rules** (the plan, another session's checkout, pushing) are the rules block of `ADOPTING.md`.
- **Stale** means the status page differs from the snapshot, ledger entry or product it was built from (a hash, not a time). Ledger commands refresh the
  pages; after a change made outside viz run `viz status` (`viz build` if products moved). `viz check` says `status_stale`; `viz pdf` snapshots the page on disk.

## What each verdict asks of you

| verdict or Attention class | do this |
|---|---|
| `unexpected` | it may be a discovery or a fault. First check the extraction and the inputs (`viz why`, `viz check`, the card); then follow the parameter's `on_unexpected`; with none approved the build raises the automatic blocker for the user: ask the user and record the answer with `viz decisions answer` as a new decision, apply it as `ADOPTING.md`, item 9, says, and resolve the blocker (`viz block resolve <id> "<decision>"`) |
| eye and computation disagree | look again and find which is right; if the eye was right, add a computed check |
| `worse` | find the cause before the next change (`viz why`, `viz compare`) |
| `unknown` | fix the extraction: read its detail, run `viz check` |
| still outside (unchanged, but outside its expectation) | known since the iteration shown; check which question it bears on; do not raise it again |
| `improved` | confirm it was a target; if not, explain the side effect |
| `as_expected`, `unchanged` | nothing to do |
| `watch` | no expectation or no rule yet: propose one with a source in the decisions of `viz/brief.yaml`; the user decides |
| outside, not judged (`watch`, no significance rule) | the value is outside its expectation but nothing judges it: propose the rule in the decisions of `viz/brief.yaml` |
| `watch / sealed` | sealed until its step closes: leave it; removing the seal early raises a blocker |
| blocker `auto-product-<id>-missing` | a product cannot be read (missing, dead mount, no permission): restore it or tell the user; it clears itself |
