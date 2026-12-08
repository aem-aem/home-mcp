"""mcp-chat: a small command-line agent for any MCP server reachable over Streamable HTTP.

It talks to an OpenAI-compatible LLM and to the MCP server you point it at. Nothing in this
package is specific to one server: change the system prompt to change what it is used for.
"""

import os

# No telemetry, ever. This runs before anything imports Strands or OpenTelemetry, so no tracer
# provider, span processor or exporter can be created. The only network traffic is to the MCP
# server and to the LLM you configure.
for _name, _value in (
    ("OTEL_SDK_DISABLED", "true"),
    ("OTEL_TRACES_EXPORTER", "none"),
    ("OTEL_METRICS_EXPORTER", "none"),
    ("OTEL_LOGS_EXPORTER", "none"),
):
    os.environ[_name] = _value

__version__ = "0.1.0"
