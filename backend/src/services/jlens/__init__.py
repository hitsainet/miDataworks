"""Feature 026, J-Lens Sets (FTDD §6.1). No logic here; each module owns one part:

- ``declaration``: the recipe's ``jlens`` declaration and ``check_request`` (request_build);
- ``fit_corpus``: the 100-row floor (R7), seed instantiation, plan, the band read (R6);
- ``sensitive``: ``refuse_sensitive_fit_corpus``, called at its five points (FR-026.13);
- ``finalize``, ``marks``, ``caveats``, ``contracts``, ``overlap``, ``token_check``, ``pairs``,
  ``calibration``, ``annotation``, ``independence``: added by their phases.

No module imports a sibling app's code; miWorkbench is reached only through
``clients/miworkbench_client.py``.
"""
