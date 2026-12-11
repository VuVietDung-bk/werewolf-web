"""Editor documents and commands for owner-scoped role libraries."""

from typing import Annotated, Literal
from unicodedata import normalize as unicode_normalize
from uuid import UUID

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

from app.roles import RoleInput
from app.names import normalize_name

Title = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=40),
    BeforeValidator(normalize_name),
]
MAX_REVISION = 2_147_483_647
Description = Annotated[str, StringConstraints(max_length=1000), BeforeValidator(normalize_name)]
RoleKey = Annotated[str, StringConstraints(pattern=r'^[A-Za-z0-9._-]{1,80}$')]


class Preferences(BaseModel):
    model_config = ConfigDict(extra='forbid')
    mode: Literal['random', 'draft'] = 'random'
    candidate_keys: list[RoleKey] = Field(default_factory=list, max_length=100)


class LibraryRole(RoleInput):
    model_config = ConfigDict(extra='forbid')
    key: RoleKey


class LibraryDocument(BaseModel):
    model_config = ConfigDict(extra='forbid')
    name: Title
    description: Description = ''
    roles: list[LibraryRole] = Field(default_factory=list, max_length=100)
    distribution_preferences: Preferences = Field(default_factory=Preferences)

    @model_validator(mode='after')
    def unique_roles(self):
        keys = [role.key for role in self.roles]
        names = [unicode_normalize('NFC', role.name.strip()).casefold() for role in self.roles]
        if len(keys) != len(set(keys)):
            raise ValueError('Key role bị trùng trong bộ')
        if len(names) != len(set(names)):
            raise ValueError('Tên role bị trùng trong bộ')
        candidates = self.distribution_preferences.candidate_keys
        if len(candidates) != len(set(candidates)) or not set(candidates) <= set(keys):
            raise ValueError('Kho ứng viên có key lặp hoặc role không thuộc bộ')
        for role in self.roles:
            for field in ('name', 'description', 'faction_label', 'seer_result'):
                setattr(role, field, unicode_normalize('NFC', getattr(role, field).strip()))
            role.team_chat_label = (
                unicode_normalize('NFC', role.team_chat_label.strip())
                if role.team_chat_label and role.team_chat_label.strip()
                else None
            )
        self.description = self.description.strip()
        return self


class SaveLibraryInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    document: LibraryDocument
    expected_revision: int | None = Field(default=None, ge=1, le=MAX_REVISION)
    client_request_id: UUID


class DeleteLibraryInput(BaseModel):
    expected_revision: int = Field(ge=1, le=MAX_REVISION)
    client_request_id: UUID


class RoleSource(BaseModel):
    model_config = ConfigDict(extra='forbid')
    kind: Literal['builtin', 'saved']
    id: RoleKey
    revision: Annotated[str, StringConstraints(pattern=r'^[A-Za-z0-9._-]{1,40}$')]


class ApplyLibraryInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    source: RoleSource
    mode: Literal['replace', 'add'] = 'replace'
    selected_keys: list[RoleKey] | None = Field(default=None, max_length=100)
    expected_catalog_version: int = Field(ge=0, le=MAX_REVISION)
    client_request_id: UUID


class SaveRoomLibraryInput(BaseModel):
    name: Title
    description: Description = ''
    expected_catalog_version: int = Field(ge=0, le=MAX_REVISION)
    client_request_id: UUID


class CommitImportInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    name: Title
    target_id: UUID | None = None
    expected_revision: int | None = Field(default=None, ge=1, le=MAX_REVISION)
    client_request_id: UUID
