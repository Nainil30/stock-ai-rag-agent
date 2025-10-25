import os
from PyPDF2 import PdfReader
from transformers import pipeline

class TranscriptAgent:
    def __init__(self, fast_mode=True):
        # Use lightweight summarizer by default
        if fast_mode:
            model_name = "google/flan-t5-base"  # fast on CPU
            task = "text2text-generation"
            self.summarizer = pipeline(task, model=model_name)
        else:
            model_name = "meta-llama/Llama-2-7b-chat-hf"
            task = "text-generation"
            self.summarizer = pipeline(task, model=model_name, device_map="auto")

    def upload_transcript(self, file_path):
        # Auto append .pdf if missing
        if not file_path.lower().endswith(".pdf"):
            file_path += ".pdf"
        if not os.path.exists(file_path):
            raise FileNotFoundError(f"Transcript not found: {file_path}")
        return file_path

    def pdf_to_text(self, pdf_path):
        text = ""
        reader = PdfReader(pdf_path)
        for page in reader.pages:
            page_text = page.extract_text()
            if page_text:
                text += page_text + "\n"
        print(f"Extracted text length: {len(text)}")
        return text

    def summarize_transcript(self, transcript_text):
        if len(transcript_text.strip()) == 0:
            return "No transcript text found to summarize."

        # --- Split into chunks ---
        chunk_size = 1000  # characters
        overlap = 100
        chunks = [transcript_text[i:i + chunk_size]
                  for i in range(0, len(transcript_text), chunk_size - overlap)]

        all_summaries = []
        for idx, chunk in enumerate(chunks, start=1):
            print(f"Summarizing chunk {idx}/{len(chunks)}...")
            prompt = f"Summarize this earnings call transcript section:\n{chunk}\nSummary:"
            result = self.summarizer(prompt, max_new_tokens=150, truncation=True)
            summary_text = result[0].get('generated_text') or result[0].get('summary_text')
            all_summaries.append(summary_text.strip())

        # --- Combine summaries into final summary ---
        final_prompt = "Combine these section summaries into one concise overall earnings call summary:\n" \
                       + "\n".join(all_summaries)
        final_result = self.summarizer(final_prompt, max_new_tokens=300, truncation=True)
        return final_result[0].get('generated_text') or final_result[0].get('summary_text')
