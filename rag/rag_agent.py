import chromadb
from sentence_transformers import SentenceTransformer

class RAGAgent:
    def __init__(self):
        self.client = chromadb.PersistentClient(path="embeddings/")
        self.collection = self.client.get_or_create_collection(name="transcripts")
        self.embedder = SentenceTransformer('all-MiniLM-L6-v2')

    def add_transcript(self, text, metadata):
        embedding = self.embedder.encode([text])[0]
        self.collection.add(documents=[text],
                            metadatas=[metadata],
                            ids=[metadata['id']])

    def query(self, question):
        q_embedding = self.embedder.encode([question])[0]
        results = self.collection.query(query_embeddings=[q_embedding], n_results=3)
        return results
