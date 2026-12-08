"""
UI-independent application core.

Nothing in this package may import a UI toolkit (Qt): the UI talks to
it through plain callbacks and the :mod:`~breeze.core.notifier` protocol, so
the core can be tested without a GUI.
"""
