"""The generator layer: what the loop uses to decide what to change next.

Editable in the wider arm and only there, which is the experiment's manipulation. The module
holds the proposal mechanism and the conditioning it reads, kept separate from the runner
because the runner is the judge and a treatment that can edit its own judge is not under test.
"""
