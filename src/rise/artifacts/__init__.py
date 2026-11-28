"""Read the subject system's output artifacts -- RISE's only input surface.

Everything RISE knows about a run arrives here, as files. This module is where
that contract is kept or broken, so the rules are explicit:

* Artifacts are **read**, never written. RISE must not perturb the run it
  measures: a harness whose score changed because it was being observed would
  invalidate every measurement downstream.
* Understanding the subject's *record format* (field names, JSONL layout) is
  necessary and allowed. Understanding its *decision logic* is not: if RISE
  re-implemented the subject's acceptance rule it would be grading the subject
  by the subject's own standard, which is the mistake RISE exists to name.
  Disclose this boundary in the paper; see ``docs/rise/rise_architecture.md``.
"""

__all__: list[str] = []
