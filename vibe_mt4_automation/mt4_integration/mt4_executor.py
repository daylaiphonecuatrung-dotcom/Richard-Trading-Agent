import sys
import os
import json
import time

# Append the api directory to access dwx_client.py
current_dir = os.path.dirname(os.path.abspath(__file__))
dwx_api_path = os.path.join(current_dir, "dwxconnect", "python", "api")
sys.path.append(dwx_api_path)

from dwx_client import dwx_client
from core.logger import setup_logger
from core.config import config

logger = setup_logger("MT4_Executor")

class MT4Executor:
    """
    Communicates with MetaTrader 4 utilizing DWX Connect (File-based JSON).
    Requires the DWX Server EA attached to a chart in MT4.
    """
    _instance = None
    
    def __new__(cls, *args, **kwargs):
        if not cls._instance:
            cls._instance = super(MT4Executor, cls).__new__(cls)
            cls._instance._initialized = False
        return cls._instance

    def __init__(self):
        if getattr(self, '_initialized', False): return
        self._initialized = True
        
        self.mt4_files_dir = config.MT4_FILES_DIR
        self.connected = False
        
        # We start the DWX client which polls MT4 files
        try:
            self.dwx = dwx_client(None, self.mt4_files_dir, sleep_delay=0.005, max_retry_command_seconds=10, load_orders_from_file=True, verbose=True)
            self.connected = True
            
            # Reset command IDs to prevent "ID already exists" after bot restart
            self.dwx.reset_command_ids()
            
            logger.info(f"Initialized MT4Executor Singleton watching: {self.mt4_files_dir}")
        except Exception as e:
            logger.error(f"Failed to initialize DWX Connect: {e}")

    def place_order(self, symbol: str, action: str, lot_size: float, sl: float = 0.0, tp: float = 0.0, price: float = 0.0, magic: int = 123456):
        """
        Sends an execution command to MT4.
        action can be 'buy', 'sell', 'buy limit', 'sell limit', 'buy stop', 'sell stop'
        """
        if not self.connected:
            return {"status": "error", "message": "DWX client is not connected."}
            
        logger.info(f"Preparing order: {action} {lot_size} {symbol} @ {price}")
        
        # Mappings for DWX client: 'buy', 'sell', 'buylimit', 'selllimit', 'buystop', 'sellstop'
        clean_action = action.strip().lower().replace(" market", "").replace("_market", "")
        action_map = {
            "buy": "buy", "sell": "sell",
            "buy limit": "buylimit", "sell limit": "selllimit",
            "buy stop": "buystop", "sell stop": "sellstop",
            "buylimit": "buylimit", "selllimit": "selllimit",
            "buystop": "buystop", "sellstop": "sellstop"
        }
        
        order_type = action_map.get(clean_action)
        if not order_type:
            return {"status": "error", "message": f"Unsupported action: {action}"}
        
        try:
            # open_order(symbol, order_type, lots, price, stop_loss, take_profit, magic, comment, expiration)
            self.dwx.open_order(
                symbol=symbol,
                order_type=order_type,
                lots=lot_size,
                price=price if price > 0 else 0,
                stop_loss=sl,
                take_profit=tp,
                magic=magic,
                comment="RichardAgent",
                expiration=0
            )
            
            time.sleep(1)
            return {
                "status": "success", 
                "message": f"Order {order_type} dispatched to MT4.",
                "ticket": "Check MT4 Terminal"
            }
        except Exception as e:
            logger.error(f"Error placing order via DWX: {e}")
            return {"status": "error", "message": str(e)}

    def get_account_info(self):
        """
        Retrieves the latest account info and open trades count from MT4
        """
        if not self.connected or not hasattr(self.dwx, 'account_info'):
            return {"status": "error", "message": "DWX client is not ready or unconnected."}
            
        acc = self.dwx.account_info
        open_orders = getattr(self.dwx, 'open_orders', {})
        
        if not acc:
            return {"status": "error", "message": "No account info available from MT4 yet."}
            
        return {
            "status": "success",
            "balance": acc.get("Balance", acc.get("balance", 0)),
            "equity": acc.get("Equity", acc.get("equity", 0)),
            "profit": acc.get("Profit", acc.get("profit", 0)),
            "margin_free": acc.get("Free Margin", acc.get("margin_free", 0)),
            "margin_level": acc.get("Margin Level", acc.get("margin_level", 0)),
            "broker": acc.get("Broker", "Unknown"),
            "open_trades": len(open_orders)
        }

    def get_current_price(self, symbol: str):
        """
        Get latest quote from MT4
        """
        if not self.connected: 
            return None
        # DWX stores symbols in market_data
        data = self.dwx.market_data.get(symbol, {})
        if not data:
            # Fallback for some symbols
            for k, v in self.dwx.market_data.items():
                if symbol in k: return v.get("bid", v.get("Bid", 0))
            return None
        return data.get("bid", data.get("Bid", 0))

    def get_open_orders(self):
        """Returns the list of currently open trades from MT4."""
        if not self.connected: return []
        orders = getattr(self.dwx, 'open_orders', {})
        res = []
        for ticket, o in orders.items():
            res.append({
                "ticket": ticket,
                "symbol": o.get("symbol"),
                "type": o.get("type"),
                "lots": o.get("lots"),
                "price": o.get("open_price"),
                "pnl": o.get("pnl")
            })
        return res

    def get_trade_history(self):
        """Returns the list of closed trades from MT4 history."""
        if not self.connected: return []
        history = getattr(self.dwx, 'history', {})
        res = []
        for ticket, o in history.items():
            res.append({
                "ticket": ticket,
                "symbol": o.get("symbol"),
                "pnl": o.get("pnl"),
                "close_time": o.get("close_time")
            })
        return res

    def close_order(self, ticket):
        """Closes a specific order by ticket."""
        if not self.connected: return False
        self.dwx.close_order(ticket)
        return True

    def close_all_orders(self):
        """Closes all open positions."""
        if not self.connected: return False
        self.dwx.close_all_orders()
        return True

    def close(self):
        # Stop polling threads or resources if necessary. DWX uses daemon threads.
        logger.info("Closing Richard MT4 Executor.")
        pass
