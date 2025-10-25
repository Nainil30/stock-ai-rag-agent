from agents.transcript_agent import TranscriptAgent
from rag.rag_agent import RAGAgent

# --- Step 1: Load Transcript and Convert to Text ---
transcript_agent = TranscriptAgent()
pdf_path = "data/transcripts/Q4FY25_CAMS.pdf"
text = transcript_agent.pdf_to_text(pdf_path)

# --- Step 2: Add Transcript to RAG Vector DB ---
rag = RAGAgent()
rag.add_transcript(text, {"id": "CAMS_Q4_2025"})

# --- Step 3: Ask a Question ---
question = "What did management say about revenue growth?"
results = rag.query(question)

# --- Step 4: Print Results ---
print("\n--- Query Results ---")
for doc, meta in zip(results['documents'][0], results['metadatas'][0]):
    print(f"Metadata: {meta}")
    print(f"Transcript Chunk: {doc}\n")
