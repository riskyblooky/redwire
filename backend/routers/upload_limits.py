"""The upload caps the server enforces, so the browser can refuse an
oversized file up front with the real limit (they're env-tunable:
EVIDENCE_MAX_BYTES, INTEL_ATTACHMENT_MAX_BYTES, VAULT_FILE_MAX_BYTES)."""

from fastapi import APIRouter, Depends

from auth.dependencies import get_current_user
from models.user import User
from schemas.system import UploadLimits
from utils import uploads

router = APIRouter(prefix="/upload-limits", tags=["upload-limits"])


@router.get("", response_model=UploadLimits)
async def get_upload_limits(_: User = Depends(get_current_user)):
    """Upload caps in bytes for evidence, intel attachments and vault files."""
    return {
        "evidence": uploads.MAX_EVIDENCE_BYTES,
        "intel_attachment": uploads.MAX_INTEL_ATTACHMENT_BYTES,
        "vault_file": uploads.MAX_VAULT_FILE_BYTES,
    }
