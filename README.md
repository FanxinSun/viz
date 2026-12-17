# viz — plots as the instrument of a project

A kit that lets any agent visualize the project it works in: what the project is, what it measures or builds, how
each quantity stands against its expectation, what changed between two runs, what is blocked, and what the user has
to decide. It is a git submodule of `~/AI-management` (`~/AI-management/viz`). A clone elsewhere works the same: in these pages, read `~/AI-management/viz` as the folder of your clone (`viz guide --paths` prints the real paths).

## For an agent: start here

For an exploratory plot or a figure for a reader, start with [the question and the evidence](docs/DESIGN.md).
Check what each run actually measured before comparing methods. Section 9 includes a check for missing,
changed or clipped traces. A standalone plot needs no project setup.

Your user asked you to visualize a project, or to adopt viz in it:

1. Run `viz guide` (`~/AI-management/viz/bin/viz guide` when `viz` is not on the `PATH`). It lists the instruction
   files, in order.
2. Read every file it lists, whole.
3. Follow the order of work in `docs/KICKOFF.md`, in the project's folder, as its viz session.

You work as the project's viz session: apart from the project's other sessions and plan, in `viz/` only (`docs/ADOPTING.md`, the standing rules).

You write the project's content, because you know the project. The user decides only what the brief asks, in plain
words, in your session. The tool checks what the instructions require: when a check refuses, fix what it names.

## What the kit holds

| Path | What it is |
|---|---|
| `bin/viz`, `vizkit/` | the `viz` command (`viz --help` lists every command) |
| `docs/KICKOFF.md` | the order of work: eleven steps, one page |
| `docs/ADOPTING.md` | one item per step: how each is done, with the standing rules |
| `docs/HOWTO-agents.md` | the manual for after the adoption |
| `docs/DESIGN.md` | choosing a view by its question, checking measurements and comparisons, visual craft and the reader test |
| `docs/samples/` | sample briefs, for toy projects |
| `examples/` | toy projects to try a command on (copy one to `/tmp` first) |
| `schema/`, `templates/` | the formats of a project's `viz/` files, and the scaffold's templates |
| `install-viz.sh`, `skill/` | puts `viz` on the `PATH` and installs the `viz` skill for agy, Codex and Claude Code |
| `tests/` | the test suite: `python3 -B -m unittest discover -s tests` |
| `plan/` | the kit's own plan; it is not an instruction |

Tags such as `(C37)`, `D13` or `step 5-3` in comments and test names point to the kit's development records from before its publication. They need no reading.

## What a project gets

- **A `viz/` folder of its own,** a git repository of its own: its data products, the quantities it follows with their
  expectations, its iterations, and its ledgers of steps, questions and blockers.
- **A brief** (`viz brief build`): one PDF that says what the project is, shows its target, purpose and goal in
  pictures, shows the key quantities, and puts the decisions to the user in plain words.
- **At every run of the work** (`viz build`): each quantity's value and verdict, the figures, a scorecard for agents
  and a status page for the user.
- **Across projects** (`viz all`): one page over every registered project of the machine.

## Try it

```bash
cp -r ~/AI-management/viz/examples/synthetic /tmp/viz-try && cd /tmp/viz-try
python3 generate.py --config configs/it1.yaml --out work
viz iter open "first measurement" --id it1 --step s2 --config configs/it1.yaml
viz build && viz status
```

## On a new machine

`viz doctor` says what the machine has and what is missing: the Python modules, xelatex and the PDF tools.
`~/AI-management/viz/install-viz.sh` puts `viz` on the `PATH` and installs the skill.
