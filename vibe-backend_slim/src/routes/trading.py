from flask import Blueprint, request, jsonify
import logging
from src.connectors.robinhood_connector import robinhood_connector

trading_bp = Blueprint("trading", __name__)
logger = logging.getLogger(__name__)


@trading_bp.route("/tools", methods=["GET"])
def list_tools():
    """List all tools available on the Robinhood MCP server."""
    try:
        force = request.args.get("refresh", "false").lower() == "true"
        tools = robinhood_connector.list_tools(force_refresh=force)
        return jsonify({"tools": tools})
    except Exception as e:
        logger.error("Failed to list Robinhood MCP tools: %s", e)
        return jsonify({"error": str(e)}), 502


@trading_bp.route("/tools/call", methods=["POST"])
def call_tool():
    """
    Invoke any tool on the Robinhood MCP server.

    Body:
        tool_name  (str, required)
        arguments  (object, optional)
    """
    data = request.get_json()
    if not data or "tool_name" not in data:
        return jsonify({"error": "Missing tool_name in request body"}), 400

    try:
        result = robinhood_connector.call_tool(
            data["tool_name"],
            data.get("arguments"),
        )
        return jsonify({"result": result})
    except Exception as e:
        logger.error("Tool call failed (%s): %s", data.get("tool_name"), e)
        return jsonify({"error": str(e)}), 502


@trading_bp.route("/portfolio", methods=["GET"])
def get_portfolio():
    """Return the current portfolio summary."""
    try:
        return jsonify(robinhood_connector.get_portfolio())
    except Exception as e:
        logger.error("Failed to fetch portfolio: %s", e)
        return jsonify({"error": str(e)}), 502


@trading_bp.route("/account", methods=["GET"])
def get_account():
    """Return account details and buying power."""
    try:
        return jsonify(robinhood_connector.get_account_info())
    except Exception as e:
        logger.error("Failed to fetch account info: %s", e)
        return jsonify({"error": str(e)}), 502


@trading_bp.route("/positions", methods=["GET"])
def get_positions():
    """Return all open equity positions."""
    try:
        return jsonify({"positions": robinhood_connector.get_positions()})
    except Exception as e:
        logger.error("Failed to fetch positions: %s", e)
        return jsonify({"error": str(e)}), 502


@trading_bp.route("/quotes", methods=["GET"])
def get_quotes():
    """
    Return market quotes for one or more symbols.

    Query params:
        symbols  Comma-separated ticker list, e.g. ?symbols=AAPL,TSLA
    """
    symbols_param = request.args.get("symbols", "")
    if not symbols_param:
        return jsonify({"error": "Missing symbols query parameter"}), 400

    symbols = [s.strip().upper() for s in symbols_param.split(",") if s.strip()]
    try:
        return jsonify(robinhood_connector.get_quotes(symbols))
    except Exception as e:
        logger.error("Failed to fetch quotes for %s: %s", symbols, e)
        return jsonify({"error": str(e)}), 502


@trading_bp.route("/orders", methods=["GET"])
def get_orders():
    """
    Return order history.

    Query params:
        status  Optional filter: open | filled | cancelled
    """
    status = request.args.get("status")
    try:
        orders = robinhood_connector.get_orders(status=status)
        return jsonify({"orders": orders})
    except Exception as e:
        logger.error("Failed to fetch orders: %s", e)
        return jsonify({"error": str(e)}), 502


@trading_bp.route("/market-data/<symbol>", methods=["GET"])
def get_market_data(symbol: str):
    """Return detailed market data (OHLCV, fundamentals) for a symbol."""
    try:
        return jsonify(robinhood_connector.get_market_data(symbol.upper()))
    except Exception as e:
        logger.error("Failed to fetch market data for %s: %s", symbol, e)
        return jsonify({"error": str(e)}), 502
