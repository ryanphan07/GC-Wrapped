"""Serve mode (D154): the Activity and Wrapped pages for one member behind a private link.

The served app imports `access` and `session` only. `commands` and what it uses (`links`, `role`,
`tunnel`, `usage`) run on the host as the pipeline user. Nothing here imports a model client.
"""
