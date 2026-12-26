"""
Konecty SDK Python - A Python SDK for interacting with Konecty platform
"""

from .client import KonectyClient, KonectyDict, KonectyFilter, KonectyFindParams
from .events import KonectyEvent, KonectyEventActor, KonectyEventImpersonator, parse_konecty_event
from .webhook_signature import KONECTY_SIGNATURE_HEADER, verify_webhook_signature
from .file_manager import FileManager
from .model import KonectyModelGenerator
from .settings import fill_settings, fill_settings_sync
from .types import Address as KonectyAddress
from .types import (
    KonectyBaseModel,
    KonectyDateTime,
    KonectyEmail,
    KonectyLabel,
    KonectyLookup,
    KonectyPersonName,
    KonectyPhone,
    KonectyUpdateId,
    KonectyUser,
)

__all__ = [
    "KonectyClient",
    "KonectyEvent",
    "KonectyEventActor",
    "KonectyEventImpersonator",
    "parse_konecty_event",
    "KONECTY_SIGNATURE_HEADER",
    "verify_webhook_signature",
    "KonectyModel",
    "FileManager",
    "KonectyModelGenerator",
    "fill_settings",
    "fill_settings_sync",
    "KonectyAddress",
    "KonectyBaseModel",
    "KonectyDateTime",
    "KonectyEmail",
    "KonectyLabel",
    "KonectyLookup",
    "KonectyPersonName",
    "KonectyPhone",
    "KonectyUser",
    "KonectyModel",
    "KonectyFilter",
    "KonectyFindParams",
    "KonectyDict",
    "KonectyUpdateId",
]
