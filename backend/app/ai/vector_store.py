
import os

import chromadb


class VectorStore:
    def __init__(self):
        persist_directory = os.getenv(
            "CHROMA_PERSIST_DIRECTORY",
            "./chroma_data",
        )

        self.client = chromadb.PersistentClient(
            path=persist_directory
        )

        self.collection = self.client.get_or_create_collection(
            name="incident_knowledge"
        )

    def add_situation(
        self,
        situation_id: int,
        document: str,
        metadata: dict | None = None,
    ):
        normalized_metadata = metadata or {}

        # Normalize searchable metadata values.
        normalized_metadata = {
            key: (
                value.strip().lower()
                if isinstance(value, str)
                else value
            )
            for key, value in normalized_metadata.items()
        }

        self.collection.upsert(
            ids=[str(situation_id)],
            documents=[document],
            metadatas=[normalized_metadata],
        )

    def search_similar(
        self,
        query: str,
        limit: int = 3,
        where: dict | None = None,
    ):
        search_arguments = {
            "query_texts": [query],
            "n_results": limit,
        }

        if where:
            search_arguments["where"] = where

        return self.collection.query(
            **search_arguments
        )
