"""The single source of truth for the model every campaign is frozen on.

This constant used to be defined twice -- once for the AdaMem campaign and once
for the base-memory campaign -- so the two could drift apart silently, and any
change had to be remembered in both places.  One definition, imported by both.
"""

from __future__ import annotations

#: The model all campaign runs are configured with.  Run manifests record it, and
#: the launchers refuse a manifest that declares any other value, so that results
#: from different models are never pooled by accident.
CAMPAIGN_MODEL_ID = "gpt-5.6-terra"

#: Historical spelling, kept so existing importers and manifest readers do not
#: have to change at the same time.  Prefer :data:`CAMPAIGN_MODEL_ID` in new code.
FROZEN_MODEL_ID = CAMPAIGN_MODEL_ID

__all__ = ["CAMPAIGN_MODEL_ID", "FROZEN_MODEL_ID"]
