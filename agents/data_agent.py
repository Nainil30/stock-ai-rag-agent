"""
Data Agent for handling stock data operations.
"""
import yfinance as yf
import logging

class DataAgent:
    def __init__(self):
        logging.basicConfig(level=logging.INFO)
        self.logger = logging.getLogger(__name__)

    def fetch_stock_data(self, symbol, period="1y"):
        """
        Fetch stock data and basic info
        :param symbol: Stock ticker (e.g., RELIANCE.NS)
        :param period: Period for historical data (default 1 year)
        :return: Dictionary with stock info and historical prices
        """
        try:
            ticker = yf.Ticker(symbol)
            self.logger.info(f"Fetching data for {symbol}...")
            hist_data = ticker.history(period=period)
            info = ticker.info
            return {
                "symbol": symbol,
                "company_info": info,
                "historical": hist_data.to_dict()
            }
        except Exception as e:
            self.logger.error(f"Error fetching data for {symbol}: {e}")
            return None
