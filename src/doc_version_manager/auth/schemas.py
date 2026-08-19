from dataclasses import dataclass
from uuid import UUID

from doc_version_manager.condominiums.models import PrincipalType


@dataclass(frozen=True)
class Identity:
    id: UUID
    kind: PrincipalType
    label: str
