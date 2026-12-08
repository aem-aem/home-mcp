"""Building blocks shared by the MCP servers of this repository.

Nothing in here knows about a particular portal: secret masking, audit log, write gate
(preview, confirm, read-back), bearer-token HTTP serving, request pacing, call counting and
the API call trace. Each server passes its own names (logger, environment prefix, headers).
"""
