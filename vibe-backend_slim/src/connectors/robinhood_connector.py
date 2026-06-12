"""
Robinhood MCP Connector
Implements an MCP client connecting to agent.robinhood.com/mcp/trading
Uses JSON-RPC 2.0 over Streamable HTTP transport as defined by the MCP spec.
"""

import os
import json
import logging
import requests
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

MCP_ENDPOINT = "https://agent.robinhood.com/mcp/trading"

_INITIALIZE_PARAMS = {
    "protocolVersion": "2024-11-05",
    "capabilities": {
        "roots": {"listChanged": False},
        "sampling": {},
    },
    "clientInfo": {
        "name": "sabhacommerce-mcp-client",
        "version": "1.0.0",
    },
}


class RobinhoodConnector:
    """MCP client connector for the Robinhood trading agent."""

    def __init__(self, api_token: Optional[str] = None):
        self.api_token = api_token or os.getenv("ROBINHOOD_API_TOKEN", "")
        self._request_id = 0
        self._initialized = False
        self._server_capabilities: Dict[str, Any] = {}
        self._cached_tools: List[Dict[str, Any]] = []

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _next_id(self) -> int:
        self._request_id += 1
        return self._request_id

    def _headers(self) -> Dict[str, str]:
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        }
        if self.api_token:
            headers["Authorization"] = f"Bearer {self.api_token}"
        return headers

    def _build_request(self, method: str, params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "jsonrpc": "2.0",
            "id": self._next_id(),
            "method": method,
        }
        if params is not None:
            payload["params"] = params
        return payload

    def _post(self, payload: Dict[str, Any], timeout: int = 30) -> Dict[str, Any]:
        try:
            response = requests.post(
                MCP_ENDPOINT,
                json=payload,
                headers=self._headers(),
                timeout=timeout,
            )
            response.raise_for_status()

            # Handle SSE-wrapped responses
            content_type = response.headers.get("Content-Type", "")
            if "text/event-stream" in content_type:
                return self._parse_sse(response.text)

            return response.json()
        except requests.exceptions.HTTPError as e:
            logger.error("Robinhood MCP HTTP error: %s", e)
            raise
        except requests.exceptions.RequestException as e:
            logger.error("Robinhood MCP request failed: %s", e)
            raise
        except json.JSONDecodeError as e:
            logger.error("Robinhood MCP invalid JSON response: %s", e)
            raise

    @staticmethod
    def _parse_sse(raw: str) -> Dict[str, Any]:
        """Extract the first JSON-RPC result from an SSE stream body."""
        for line in raw.splitlines():
            if line.startswith("data:"):
                data = line[len("data:"):].strip()
                if data and data != "[DONE]":
                    try:
                        return json.loads(data)
                    except json.JSONDecodeError:
                        continue
        return {"error": "No parseable data in SSE stream"}

    def _extract_result(self, response: Dict[str, Any]) -> Any:
        if "error" in response:
            code = response["error"].get("code", -1)
            msg = response["error"].get("message", "Unknown error")
            raise RuntimeError(f"MCP error {code}: {msg}")
        return response.get("result")

    # ------------------------------------------------------------------
    # MCP lifecycle
    # ------------------------------------------------------------------

    def initialize(self) -> Dict[str, Any]:
        """Perform the MCP initialize handshake and cache server capabilities."""
        if self._initialized:
            return self._server_capabilities

        payload = self._build_request("initialize", _INITIALIZE_PARAMS)
        response = self._post(payload)
        result = self._extract_result(response)

        self._server_capabilities = result or {}
        self._initialized = True
        logger.info("Robinhood MCP initialized. Server: %s", self._server_capabilities.get("serverInfo", {}))

        # Send initialized notification (no id — it's a notification)
        notif = {"jsonrpc": "2.0", "method": "notifications/initialized"}
        try:
            requests.post(MCP_ENDPOINT, json=notif, headers=self._headers(), timeout=10)
        except Exception:
            pass  # Notifications are fire-and-forget

        return self._server_capabilities

    def _ensure_initialized(self) -> None:
        if not self._initialized:
            self.initialize()

    # ------------------------------------------------------------------
    # MCP tools/list + tools/call
    # ------------------------------------------------------------------

    def list_tools(self, force_refresh: bool = False) -> List[Dict[str, Any]]:
        """Return the list of tools exposed by the Robinhood MCP server."""
        self._ensure_initialized()

        if self._cached_tools and not force_refresh:
            return self._cached_tools

        payload = self._build_request("tools/list")
        response = self._post(payload)
        result = self._extract_result(response)
        self._cached_tools = result.get("tools", []) if result else []
        logger.info("Robinhood MCP tools listed: %d tools", len(self._cached_tools))
        return self._cached_tools

    def call_tool(self, tool_name: str, arguments: Optional[Dict[str, Any]] = None) -> Any:
        """
        Invoke a named tool on the Robinhood MCP server.

        Args:
            tool_name: The tool identifier as returned by list_tools().
            arguments: Key-value arguments for the tool.

        Returns:
            The tool's result content.
        """
        self._ensure_initialized()

        params: Dict[str, Any] = {"name": tool_name}
        if arguments:
            params["arguments"] = arguments

        payload = self._build_request("tools/call", params)
        response = self._post(payload)
        result = self._extract_result(response)

        # MCP tools/call result has a 'content' list
        if isinstance(result, dict) and "content" in result:
            content_items = result["content"]
            if len(content_items) == 1 and content_items[0].get("type") == "text":
                try:
                    return json.loads(content_items[0]["text"])
                except json.JSONDecodeError:
                    return content_items[0]["text"]
            return content_items

        return result

    # ------------------------------------------------------------------
    # Trading convenience methods
    # ------------------------------------------------------------------

    def get_portfolio(self) -> Dict[str, Any]:
        """Retrieve the current portfolio summary."""
        return self.call_tool("trading/getPortfolio")

    def get_account_info(self) -> Dict[str, Any]:
        """Retrieve account details and buying power."""
        return self.call_tool("trading/getAccount")

    def get_positions(self) -> List[Dict[str, Any]]:
        """Return all open equity positions."""
        return self.call_tool("trading/getPositions")

    def get_quotes(self, symbols: List[str]) -> Dict[str, Any]:
        """
        Fetch market quotes for a list of ticker symbols.

        Args:
            symbols: e.g. ["AAPL", "TSLA"]
        """
        return self.call_tool("trading/getQuotes", {"symbols": symbols})

    def get_orders(self, status: Optional[str] = None) -> List[Dict[str, Any]]:
        """
        Retrieve order history.

        Args:
            status: Optional filter — "open", "filled", "cancelled", or None for all.
        """
        args: Dict[str, Any] = {}
        if status:
            args["status"] = status
        return self.call_tool("trading/getOrders", args or None)

    def get_market_data(self, symbol: str) -> Dict[str, Any]:
        """Fetch detailed market data (OHLCV, fundamentals) for a symbol."""
        return self.call_tool("trading/getMarketData", {"symbol": symbol})


# Module-level singleton — lazily initialized on first use
robinhood_connector = RobinhoodConnector()
