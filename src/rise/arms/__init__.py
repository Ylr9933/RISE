"""Controlled arms that separate what an evolving agent could have known.

``literature``  the agent may read published work. Its gain upper-bounds how much
                of the result is *transport of existing knowledge*.
``bare``        trajectories and feedback only, no literature. The difference
                between this arm and ``literature`` is the transport effect.
``random``      the same compute budget spent on random edits. Without this arm
                neither of the others shows that the *search rule* contributed
                anything -- both could be explained by a large space plus
                compute.
"""

__all__: list[str] = []
