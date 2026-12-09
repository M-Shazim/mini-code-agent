"""Space Fractions desktop game.

The package layout mirrors the Development View package diagram:
- ``spacefractions.game`` contains the ``Game`` and ``Question`` classes.
- ``spacefractions.user`` contains the ``User`` class.
- ``spacefractions.admin`` contains the ``Admin`` class.

The original architecture document described a cloud microservices deployment.
This desktop implementation keeps the same component boundaries locally, using
the Python standard library only.
"""

__version__ = "1.0.0"
