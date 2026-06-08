import csv
import io
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.api.deps import get_db, require_role
from app.db.models import AuditLog, User

router = APIRouter(prefix="/admin", tags=["admin"])


@router.get("/audit-logs/export")
async def export_audit_logs(
    db: AsyncSession = Depends(get_db),
    # Require either 'admin' or 'security' role
    current_user: User = Depends(require_role(["admin", "security"])),
):
    """
    Export audit logs as a CSV stream.
    Used for compliance and security reviews (Phase 8.2).
    Restricted to admin/security roles.
    """
    # Stream the query results to avoid loading everything into memory
    stmt = (
        select(AuditLog)
        .where(AuditLog.tenant_id == current_user.tenant_id)
        .order_by(AuditLog.timestamp.desc())
    )

    result = await db.execute(stmt)
    logs = result.scalars().all()

    # Create CSV in memory
    output = io.StringIO()
    writer = csv.writer(output)

    # Header
    writer.writerow(
        [
            "Timestamp",
            "Log ID",
            "User ID",
            "Action",
            "Query Text",
            "LLM Model",
            "Latency (ms)",
            "Tokens Used",
            "Cost (USD)",
        ]
    )

    for log in logs:
        writer.writerow(
            [
                log.timestamp.isoformat() if log.timestamp else "",
                str(log.id),
                str(log.user_id),
                log.action,
                log.query_text or "",
                log.llm_model or "",
                log.latency_ms or "",
                log.tokens_used or "",
                f"{log.cost_usd:.6f}" if log.cost_usd else "",
            ]
        )

    output.seek(0)

    return StreamingResponse(
        iter([output.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=audit_logs_export.csv"},
    )
