import asyncio
import os
import sys
from pathlib import Path
import hashlib
from uuid import uuid4

# Add backend to path so we can import app modules
sys.path.insert(0, str(Path(__file__).parent.parent / "backend"))

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import sessionmaker

from app.core.config import settings
from app.db.database import async_engine
from app.db.models import Document, DocumentVersion, ACLMapping, Tenant, User, Role, UserRole, IngestionJob

CORPUS_DIR = Path(__file__).parent.parent / "corpus"
STORAGE_DIR = Path(__file__).parent.parent / "backend" / "storage"

async def seed():
    async_session = sessionmaker(async_engine, class_=AsyncSession, expire_on_commit=False)
    
    async with async_session() as db:
        # Check if default tenant exists
        from sqlalchemy import select
        result = await db.execute(select(Tenant).where(Tenant.name == "default_tenant"))
        tenant = result.scalars().first()
        
        if not tenant:
            tenant_id = uuid4()
            tenant = Tenant(id=tenant_id, name="default_tenant")
            db.add(tenant)
        else:
            tenant_id = tenant.id
            
        result = await db.execute(select(User).where(User.email == "admin@example.com"))
        user = result.scalars().first()
        if not user:
            user_id = uuid4()
            user = User(id=user_id, tenant_id=tenant_id, email="admin@example.com", full_name="Admin", is_superuser=True)
            db.add(user)
        else:
            user_id = user.id
            
        await db.commit()

        # Ingest files
        if not CORPUS_DIR.exists():
            print("Corpus directory not found. Did you run download_corpus.py?")
            return

        for filepath in CORPUS_DIR.glob("*.md"):
            with open(filepath, "rb") as f:
                content = f.read()
            
            content_hash = hashlib.sha256(content).hexdigest()
            doc_id = uuid4()
            version_id = uuid4()
            
            # Save to storage
            storage_path = STORAGE_DIR / str(tenant_id) / filepath.name
            storage_path.parent.mkdir(parents=True, exist_ok=True)
            with open(storage_path, "wb") as f:
                f.write(content)
                
            doc = Document(
                id=doc_id,
                tenant_id=tenant_id,
                title=filepath.stem,
                source_path=str(storage_path),
                file_type="md",
                sensitivity_label="internal" if "runbook" not in filepath.name else "restricted",
                created_by=user_id,
                current_version_id=version_id
            )
            db.add(doc)
            
            version = DocumentVersion(
                id=version_id,
                document_id=doc_id,
                version_number=1,
                content_hash=content_hash,
                file_size_bytes=len(content),
                storage_path=str(storage_path),
                status="ready",
                embedding_model=settings.gemini_embed_model
            )
            db.add(version)
            
            # ACL
            role_name = "viewer" if "runbook" not in filepath.name else "sre"
            acl = ACLMapping(document_id=doc_id, tenant_id=tenant_id, role_name=role_name, permission="read")
            db.add(acl)
            
            job_id = uuid4()
            job = IngestionJob(
                id=job_id,
                document_id=doc_id,
                version_id=version_id,
                tenant_id=tenant_id,
                status="queued"
            )
            db.add(job)
            
            await db.commit()
            
            print(f"Ingesting {filepath.name} synchronously for seeding...")
            from app.ingestion.jobs import ingest_document
            
            try:
                # Call Celery task directly for sync execution
                ingest_document(
                    job_id=str(job_id),
                    document_id=str(doc_id),
                    version_id=str(version_id),
                    tenant_id=str(tenant_id),
                    storage_path=str(storage_path),
                    file_type="md",
                    sensitivity_label=doc.sensitivity_label,
                    role_tags=[role_name],
                    tags=["seed"]
                )
            except Exception as e:
                print(f"Failed to ingest {filepath.name}: {e}")

if __name__ == "__main__":
    asyncio.run(seed())
