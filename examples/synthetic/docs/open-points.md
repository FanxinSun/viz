# Open points of the synthetic project

This is the synthetic project's own list of open points, the document that `viz/project.yaml` names as its plan document
(`plan_doc`): `viz build` reads it, never writes it, and raises one blocker for every item `- **U<n>** …` that does not say
*Closed* or *Retired*. U2, U4 and U5 are open here (U4 is dated, which dates its blocker; U2 is tracked by the declared blocker B2). (The file is called `open-points.md`, not after a plan: the repository's
machine rules allow exactly one plan, and this is a fixture of the test bed.)

- **U1** which iteration is the baseline of the toy pipeline? *Closed:* it1, the first measurement, fixed by the test bed author.
- **U2** approve the compute for step s5: on the user's yes.
- **U3** a fourth knob for the selection scan. *Retired* in favour of the single knob `cut`, the probe `cut_scan` (`viz/probes.yaml`).
- **U4** choose the binning of the spectrum (2026-11-04): the user's choice.
- **U5** decide whether run 107 enters the baseline: on the user's word.
