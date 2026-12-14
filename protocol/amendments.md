# Protocol amendments (PRD-02 FR-14)

Any change to the protocol, schema, queries or screening prompt after tag `protocol-v1` is
recorded here, dated, with its reason and the tag or commit it applies from, and reported in the
paper's Method section.

## A1 (Dec 13, 2026): screening prompt after the 50-abstract pilot; tag `screen-v1`

Approved by the review team in chat after the pilot (PRD-03 FR-4, edit P2). The pilot screened 50
candidates (fixed seed, 5 design papers) with the `protocol-v1` prompt.

- **Design papers and the year rule.** Section 3 keeps each in-scope cipher's design paper as a
  candidate whatever its year, but the frozen prompt applied the 2012–2026 rule to every paper: the
  pilot excluded the LED design paper (2011) as `out-of-years`. The User part now carries a `Source`
  line (`database search`, `design paper` or `snowballing`), and the System part says a design paper
  is not excluded for its year.
- **Length of the reason.** 7 of 50 reasons ran over the 25-word limit, and one answer was cut off at
  the output-token cap, so it could not be parsed. The prompt now repeats the limit, and the harness
  cap on output tokens is raised from 400 to 600 (`paperc.screen.MAX_TOKENS`).
- Nothing else changes: the inclusion and exclusion rules, reason codes and model are as frozen in
  `protocol-v1`. The 50 pilot candidates are screened again with the `screen-v1` prompt, and only
  `screen-v1` answers count.
