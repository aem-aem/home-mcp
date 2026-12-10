"""Commands that run the MCP servers installed in this environment (found at run time).

`home-mcp` serves them over HTTP, `home-chat` opens the agent with them. This package does not know
which servers exist: `mcp_kit.discovery` finds them, `mcp_kit.ports` gives each one its port.
"""
