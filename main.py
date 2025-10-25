import os
import json
import logging
import argparse
from datetime import datetime
from tqdm import tqdm

# --- Import agents ---
from agents.data_agent import DataAgent
from agents.summary_agent import SummaryAgent
from agents.transcript_agent import TranscriptAgent
from agents.technical_agent import TechnicalAgent
from agents.soic_analyzer import SOICAnalyzer
from rag.rag_agent import RAGAgent

# --- Logging setup ---
logging.basicConfig(level=logging.INFO,
                    format="%(asctime)s - %(levelname)s - %(message)s")
logger = logging.getLogger(__name__)

# --- Global agent instances (load once) ---
logger.info("Initializing agents...")
data_agent = DataAgent()
summary_agent = SummaryAgent()
transcript_agent = TranscriptAgent()
technical_agent = TechnicalAgent()
soic_analyzer = SOICAnalyzer()
rag_agent = RAGAgent()


def analyze_company(symbol, transcript_path=None):
    """Complete company analysis using all available agents"""
    try:
        # 1) Fetch stock data
        logger.info(f"Fetching stock data for {symbol}...")
        stock_data = data_agent.fetch_stock_data(symbol)
        if not stock_data:
            raise ValueError(f"No stock data found for {symbol}")

        # 2) Analyze fundamentals
        logger.info("Analyzing fundamentals...")
        fundamentals = soic_analyzer.analyze_fundamentals(stock_data["company_info"])

        # 3) Technical signals
        logger.info("Generating technical signals...")
        tech_signals = technical_agent.compute_signals(stock_data["historical"])

        # 4) Transcript processing (if provided)
        transcript_summary = None
        if transcript_path:
            logger.info(f"Processing transcript: {transcript_path}")
            transcript_path = transcript_agent.upload_transcript(transcript_path)
            transcript_text = transcript_agent.pdf_to_text(transcript_path)

            # Progress bar for chunk summarization
            logger.info("Summarizing transcript chunks...")
            transcript_summary = transcript_agent.summarize_transcript(transcript_text)

            # Store transcript in RAG DB
            logger.info("Adding transcript to RAG DB...")
            rag_agent.add_transcript(transcript_text,
                                     {"id": f"{symbol}_{datetime.now().isoformat()}"})

        # 5) AI-generated stock summary
        logger.info("Generating AI-based stock summary...")
        ai_summary = summary_agent.summarize_stock(stock_data)

        # 6) Final report
        report = {
            "symbol": symbol,
            "date": datetime.now().isoformat(),
            "fundamentals": fundamentals,
            "technical_signals": tech_signals,
            "ai_summary": ai_summary,
            "transcript_summary": transcript_summary
        }

        # 7) Save to JSON
        os.makedirs("data/processed", exist_ok=True)
        output_path = f"data/processed/{symbol}_full_report.json"
        with open(output_path, "w") as f:
            json.dump(report, f, indent=2, default=str)

        logger.info(f"Report generated for {symbol} -> {output_path}")
        return report

    except ConnectionError:
        logger.error("Internet connection issue. Please check your network.")
        raise
    except OSError as e:
        logger.error(f"File or system error: {e}")
        raise
    except Exception as e:
        logger.error(f"Unexpected error while analyzing {symbol}: {e}")
        raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Analyze Indian stocks and transcripts")
    parser.add_argument("--symbol", type=str, help="Stock symbol (e.g., ASIANPAINT.NS)")
    parser.add_argument("--transcript", type=str, help="Transcript PDF path (optional)")
    args = parser.parse_args()

    # Fallback to interactive input if arguments are not provided
    symbol = args.symbol if args.symbol else input("Enter stock symbol (e.g., ASIANPAINT.NS or CAMS.NS): ").strip()
    transcript_path = args.transcript if args.transcript else input("Enter transcript PDF path (or press Enter to skip): ").strip()
    transcript_path = transcript_path if transcript_path else None

    logger.info(f"Starting analysis for {symbol}...")
    analyze_company(symbol, transcript_path)
