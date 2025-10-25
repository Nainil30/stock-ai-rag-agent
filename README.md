# 📊 Stock AI RAG Agent – Earnings Analysis Assistant

This project is an AI-powered assistant that performs comprehensive **financial analysis** of publicly listed Indian stocks using a combination of:

- 📈 **Real-time stock fundamentals and technicals**
- 📄 **PDF transcript summarization using LLMs**
- 🤖 **LLM-based reasoning for investment recommendations**

Built with modular "agent" classes, it serves as a foundation for scalable GenAI-powered financial applications.

---

## 🚀 Features

- 🔎 **Fetch stock data**: Uses Yahoo Finance (via `yfinance`) to retrieve current and historical data
- 📄 **PDF earnings call analysis**: Converts PDF transcripts to text and summarizes them
- 🤖 **LLM-based insights**: Uses open-source Hugging Face LLMs (like FLAN-T5) for reasoning, summarization, and decision support
- 📊 **Technical signals**: Calculates moving averages (SMA, EMA), breakout patterns, and assigns stage (per Stan Weinstein model)
- 💡 **Final recommendation**: Classifies stock as `Buy`, `Hold`, or `Sell` with verbose explanation
- 🧠 **Extensible Agents**: Modular classes (`TranscriptAgent`, `SummaryAgent`, `DataAgent`, `TechnicalAgent`, `FundamentalAgent`)
- 📤 **JSON export**: Generates a detailed structured analysis report (`reports/`)

---

## 🛠️ Tech Stack

| Component           | Tech Used                         |
|--------------------|-----------------------------------|
| Language            | Python 3.10+                      |
| LLMs                | Hugging Face Transformers (`flan-t5`) |
| Data Source         | Yahoo Finance (`yfinance`)        |
| PDF Parsing         | `PyPDF2`                          |
| Embeddings & RAG    | `sentence-transformers`, `ChromaDB` |
| Visualization       | Planned: Streamlit (optional)     |
| Deployment Ready    | ✅ Terminal app / Optional Web UI |
| Agent Design        | Modular Python classes            |

---

## 📂 Folder Structure

```plaintext
stock-ai-rag-agent/
│
├── agents/
│   ├── transcript_agent.py
│   ├── summary_agent.py
│   ├── data_agent.py
│   ├── technical_agent.py
│   └── fundamental_agent.py
│
├── config/
│   └── settings.py                # Contains HUGGINGFACE_TOKEN (use dotenv or remove before upload)
│
├── data/
│   └── transcripts/               # Place PDF transcripts here
│
├── reports/
│   └── analysis_TIMESTAMP.json    # Auto-generated reports
│
├── .gitignore
├── main.py
├── requirements.txt
└── README.md
⚙️ Setup Instructions

⚠️ Make sure not to upload your Hugging Face token or .venv/ folder to GitHub!

Clone the repository:

git clone https://github.com/<your-username>/stock-ai-rag-agent.git
cd stock-ai-rag-agent


Create virtual environment:

python -m venv venv
source venv/Scripts/activate  # or venv/bin/activate for Mac/Linux


Install dependencies:

pip install -r requirements.txt


Set Hugging Face API key:

Create a .env file:

echo HUGGINGFACE_TOKEN=your_token_here >> .env


Update settings.py to read from .env using python-dotenv:

from dotenv import load_dotenv
load_dotenv()
HUGGINGFACE_TOKEN = os.getenv("HUGGINGFACE_TOKEN")


Run the agent:

python main.py

✍️ Example Usage
Enter stock symbol (e.g., ASIANPAINT.NS or CAMS.NS): CAMS.NS
Enter transcript PDF path (or press Enter to skip): data/transcripts/Q4FY25_CAMS.pdf


✅ Generates:

Technical signal analysis

Fundamental health score

PDF-based transcript summary

Final recommendation (Buy / Hold / Sell)

Saves JSON report to /reports/

🧠 Sample Output (report JSON)
{
  "symbol": "CAMS.NS",
  "technical_signals": {
    "last_price": 3665.0,
    "ma50": 4117.5,
    "stage": "Stage 4 (Downtrend)"
  },
  "fundamentals": {
    "fundamental_score": 20,
    "grade": "C"
  },
  "transcript_summary": "...",
  "verbose_analysis": "Based on weak price action, Stage 4 trend, below MA200, and low fundamentals score, the stock is currently underperforming. No clear breakout seen. Transcript sentiment was neutral to slightly negative.",
  "final_recommendation": "SELL"
}

🧭 Future Roadmap

 Add Streamlit-based interactive UI

 Add Natural Language Querying for data lake access

 Connect to real-time market APIs (e.g., NSE)

 Add analyst consensus & social sentiment signals

 Summarize multiple transcripts per stock

 Host on Azure + integrate LangChain / LangGraph for orchestration

🧑‍💻 Contributing

Pull requests welcome. For major changes, open an issue first to discuss what you would like to change.

📜 License

This project is licensed under the MIT License. See LICENSE for details.

🧠 Inspiration

Built for learning, exploration, and production-grade experimentation with open-source GenAI stacks for financial analysis.
