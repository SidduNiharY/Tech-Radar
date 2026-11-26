"""Jarvis, the voice assistant (Phase 12).

Nothing is imported here on purpose: `techradar.jarvis.router` has an import contract (it may not
reach content code), and a package `__init__` that pulled in the skills would blur it. Import the
submodules directly: `skills`, `router`, `tools`, `actions`, `turn`, `memory`, `greeting`.
"""
