"""MCP (Model Context Protocol) layer for EDITH."""

from edith.mcp.client import MCPClient
from edith.mcp.protocol import MCPError, MCPNotification, MCPRequest, MCPResponse
from edith.mcp.server import MCPServer
from edith.mcp.transport import (
    InProcessTransport,
    MCPTransport,
    SSETransport,
    StdioTransport,
    StreamableHTTPTransport,
)

__all__ = [
    "MCPClient",
    "MCPError",
    "MCPNotification",
    "MCPRequest",
    "MCPResponse",
    "MCPServer",
    "MCPTransport",
    "InProcessTransport",
    "SSETransport",
    "StdioTransport",
    "StreamableHTTPTransport",
]
