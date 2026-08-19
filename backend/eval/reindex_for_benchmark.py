"""
Benchmark Re-indexing Utility
=============================

Bypasses the async Celery ingestion pipeline to rapidly ingest a folder of 
documents into three isolated benchmark collections for Qdrant:
  - eval_fixed
  - eval_structure
  - eval_semantic

Usage:
    python backend/eval/reindex_for_benchmark.py --docs-dir path/to/eval/docs
"""
import argparse
import asyncio
from pathlib import Path
from typing import List

from dotenv import load_dotenv
load_dotenv() # Load API keys

# Setup sys path so we can import app
import sys
sys.path.insert(0, str(Path(__file__).parent.parent))

from app.ingestion.parsers import parse_document
from app.ingestion.chunker import DocumentChunker
from app.ingestion.embedder import get_embedder
from app.ingestion.indexer import get_qdrant_indexer
from app.core.config import settings
from qdrant_client import AsyncQdrantClient

STRATEGIES = {
    "fixed": DocumentChunker(strategy="fixed"),
    "structure": DocumentChunker(strategy="structure"),
    "semantic": DocumentChunker(strategy="semantic"),
}

async def process_and_index(docs_dir: Path, tenant_id: str = "eval"):
    indexer = get_qdrant_indexer()
    client: AsyncQdrantClient = await indexer._get_client()
    
    # Pre-parse all documents
    print("1. Parsing documents...")
    parsed_docs = []
    
    if not docs_dir.exists():
        print(f"Directory not found: {docs_dir}")
        return
        
    for filepath in docs_dir.glob("*"):
        if filepath.suffix.lower() not in [".md", ".txt"]:
            continue
            
        with open(filepath, "rb") as f:
            content = f.read()
            
        parsed_doc = parse_document(
            content=content,
            filename=filepath.name,
            file_type=filepath.suffix.lower().lstrip(".")
        )
        parsed_doc.document_id = filepath.stem # store for later
        parsed_doc.version_id = "1"
        parsed_doc.tenant_id = tenant_id
        parsed_docs.append(parsed_doc)
        print(f"  [{len(parsed_docs)}] Parsed {filepath.name}")
        
    if not parsed_docs:
        print(f"No valid documents found in {docs_dir}")
        return
        
    print(f"Successfully parsed {len(parsed_docs)} documents.\n")
    
    embedder = get_embedder()
    
    for strategy_name, chunker in STRATEGIES.items():
        collection_name = f"eval_{strategy_name}"
        print(f"2. Processing for strategy: {strategy_name}")
        print(f"   Target collection: {collection_name}")
        # Chunk
        all_chunks = []
        for doc in parsed_docs:
            chunks = chunker.chunk(
                parsed_doc=doc,
                document_id=doc.document_id,
                version_id=doc.version_id,
                tenant_id=doc.tenant_id
            )
            all_chunks.extend(chunks)
            
        print(f"   Generated {len(all_chunks)} chunks.")
        
        # Embed
        print(f"   Embedding chunks...")
        await embedder.embed_chunks(all_chunks)
        
        # Recreate collection
        print(f"   Recreating collection...")
        try:
            await client.delete_collection(collection_name)
        except Exception:
            pass
            
        # temporarily override settings so ensure_collection uses our collection_name
        original_collection = settings.qdrant_collection
        settings.qdrant_collection = collection_name
        await indexer.ensure_collection()
        settings.qdrant_collection = original_collection
        
        # Index into Qdrant
        print(f"   Indexing into Qdrant (dense + sparse)...")
        # We need to temporarily set the collection override on indexer or just pass chunks to upsert_chunks and it will use settings.
        settings.qdrant_collection = collection_name
        await indexer.upsert_chunks(all_chunks, sensitivity_label="public")
        settings.qdrant_collection = original_collection
        
        print(f"   => Completed strategy: {strategy_name}\n")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Re-index evaluation documents for benchmarking")
    parser.add_argument("--docs-dir", required=True, help="Path to corpus directory")
    parser.add_argument("--tenant-id", default="eval", help="Tenant ID to use")
    
    args = parser.parse_args()
    asyncio.run(process_and_index(Path(args.docs_dir), args.tenant_id))
