import asyncio
import json
from dataclasses import dataclass
from uuid import UUID, uuid4

from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker, undefer

from app.core.config import Settings
from app.core.vault import payload
from app.engine.contracts import Problem
from app.engine.library.connections import CREDENTIAL
from app.models import Workspace, WorkspaceFile
from app.services.connections import binding

FILE_LIMIT = 5 * 1024 * 1024
WORKSPACE_LIMIT = 50 * 1024 * 1024
SUFFIXES = {"csv", "xlsx", "pdf", "sqlite", "sqlite3", "db", "json", "txt"}


@dataclass(frozen=True)
class FileData:
    id: UUID
    name: str
    content: bytes

    def reference(self):
        return {"file_id": str(self.id), "name": self.name, "size": len(self.content)}


def prepare(name: str, content: bytes) -> FileData:
    if (
        not name.strip()
        or len(name) > 160
        or any(ord(char) < 32 or char in "/\\" for char in name)
        or name.rpartition(".")[2].lower() not in SUFFIXES
    ):
        raise Problem("file_type", "Use a simple filename with a supported extension.")
    if not 0 < len(content) <= FILE_LIMIT:
        raise Problem("file_size", "Files must be between 1 byte and 5 MiB.")
    return FileData(uuid4(), name, content)


def store(db: Session, workspace: UUID, data: list[FileData]) -> None:
    if not data:
        return
    db.scalar(select(Workspace.id).where(Workspace.id == workspace).with_for_update())
    used = db.scalar(
        select(func.coalesce(func.sum(WorkspaceFile.size), 0)).where(
            WorkspaceFile.workspace_id == workspace
        )
    )
    if used + sum(len(item.content) for item in data) > WORKSPACE_LIMIT:
        raise Problem("workspace_file_limit", "This workspace has reached its 50 MiB file limit.")
    db.add_all(
        [
            WorkspaceFile(
                id=item.id,
                name=item.name,
                size=len(item.content),
                content=item.content,
                workspace_id=workspace,
            )
            for item in data
        ]
    )


def find(db: Session, workspace: UUID, file_id: UUID) -> WorkspaceFile | None:
    return db.scalar(
        select(WorkspaceFile)
        .options(undefer(WorkspaceFile.content))
        .where(WorkspaceFile.workspace_id == workspace, WorkspaceFile.id == file_id)
    )


class WorkspaceResources:
    def __init__(self, sessions: sessionmaker, workspace: UUID, settings: Settings):
        self.sessions = sessions
        self.workspace = workspace
        self.settings = settings
        self.generated: list[FileData] = []

    async def read(self, file_id: str):
        def load():
            try:
                identifier = UUID(file_id)
            except ValueError as exc:
                raise Problem("file_not_found", "The workspace file was not found.") from exc
            with self.sessions() as db:
                file = find(db, self.workspace, identifier)
                if file is None or file.size > FILE_LIMIT:
                    raise Problem("file_not_found", "The workspace file was not found.")
                return FileData(file.id, file.name, file.content)

        data = await asyncio.to_thread(load)
        return data.reference(), data.content

    async def write(self, name: str, content: bytes):
        data = prepare(name, content)
        if self.generated:
            raise Problem("file_count", "A node can generate one workspace file per attempt.")
        self.generated.append(data)
        return data.reference()

    def credential(self, reference: str, kind: str):
        with self.sessions() as db:
            stored = payload(db, self.workspace, reference, self.settings, kind)
        if stored is not None:
            return binding(stored, self.settings)
        try:
            raw = self.settings.engine_node_credentials
            config = json.loads(raw.get_secret_value()) if raw else {}
            entry = CREDENTIAL.validate_python(config[str(self.workspace)][reference])
            if entry.kind == kind:
                return entry
        except (KeyError, TypeError, ValueError, ValidationError):
            pass
        raise Problem(
            "credential_unavailable",
            "The workspace credential reference is missing or incompatible.",
        )
