# Contributing

Please keep examples fictional and small. A useful bug report contains the
seed, command, expected diagnostic, and actual diagnostic, never real bank data.
Add a regression test before changing identity or refund rules. Do not silently
coerce money to float, deduplicate unidentified rows, or change a fixture's
expected closing to make a failure pass.

Run `python -m unittest discover -s tests -v` and the README CLI example.
Keep the default runtime standard-library-only. Changes to the fixture schema
need an explicit versioning decision. By contributing, you agree your
contribution is provided under the repository's Apache-2.0 license.
