from typing import Any, Dict, List, Optional, Tuple

from fastapi import status
from fastapi.encoders import jsonable_encoder
import logging

logger = logging.getLogger(__name__)


def api_response(
    success: bool, message: str, data: Optional[Any] = None, http_status: int = None
) -> Tuple[Dict[str, Any], int]:
    """
    Build a standard API response body and HTTP status code.
    Uses jsonable_encoder so that datetime, UUID, etc. are JSON serializable.
    """
    encoded_data = jsonable_encoder(data) if data is not None else None
    body: Dict[str, Any] = {
        "status": "success" if success else "error",
        "message": message,
        "data": encoded_data,
    }
    # Lightweight log; avoids dumping full data payload
    logger.info(f"{body['status'].upper()}:{message}")
    if http_status is None:
        http_status = status.HTTP_200_OK if success else status.HTTP_400_BAD_REQUEST
    return body, http_status


def detect_no_changes(payload: dict, original: dict, fields: List[str]) -> bool:
    """
    Returns True if, for all given fields, the value in payload is either None
    or equal to the corresponding value in original.
    """
    for field in fields:
        if field not in payload:
            continue
        payload_val = payload.get(field)
        if payload_val is None:
            continue
        if original.get(field) != payload_val:
            return False
    return True

