"""
Summary Agent for generating stock analysis and summaries.
"""
import logging
from transformers import pipeline

class SummaryAgent:
    def __init__(self, fast_mode=True):
        logging.basicConfig(level=logging.INFO)
        self.logger = logging.getLogger(__name__)

        # Use a faster summarization model if fast_mode=True
        if fast_mode:
            model_name = "google/flan-t5-base"  # smaller & CPU-friendly
            task = "text2text-generation"
        else:
            model_name = "meta-llama/Llama-2-7b-chat-hf"  # heavy model
            task = "text-generation"

        self.logger.info(f"Loading model {model_name} (fast_mode={fast_mode})...")
        self.summarizer = pipeline(task, model=model_name)

    def summarize_stock(self, stock_data):
        company = stock_data['company_info'].get('longName', stock_data['symbol'])
        sector = stock_data['company_info'].get('sector', 'N/A')
        pe = stock_data['company_info'].get('trailingPE', 'N/A')

        prompt = (f"Summarize stock {company} in sector {sector}. "
                  f"It has a P/E ratio of {pe}. "
                  f"Explain if it's good or risky for a beginner investor in 3 sentences.")

        self.logger.info("Generating summary...")
        if "flan" in self.summarizer.model.name_or_path:
            # FLAN expects plain instruction → output text in .text key
            result = self.summarizer(prompt, max_length=200, truncation=True)
            return result[0]['generated_text'] if 'generated_text' in result[0] else result[0]['generated_text']
        else:
            # LLaMA output
            result = self.summarizer(prompt, max_length=200, truncation=True, do_sample=False)
            return result[0]['generated_text']

