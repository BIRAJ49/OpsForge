"""Save the generated files of a project in place of the ones it has."""

from collections.abc import Collection

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from app.models.chatbot import ChatConversation
from app.models.generated_file import GeneratedFile
from app.models.project import Project


def replace_files(
    db: Session,
    project: Project,
    specs: list[dict[str, str]],
    staying: Collection[str] = (),
) -> list[GeneratedFile]:
    """A file that is there again keeps its row, and with it the OpsMind chats about it.

    Files at the paths in `staying` are left alone, also when another request has written
    them in the meantime. Chats about a file that is gone go on as chats about the project.
    """
    # Two requests for the same project replace its files one after the other.
    db.execute(select(Project.id).where(Project.id == project.id).with_for_update())
    stored = (
        select(GeneratedFile)
        .where(GeneratedFile.project_id == project.id)
        .execution_options(populate_existing=True)
    )
    known = {file.file_path: file for file in db.scalars(stored)}
    files = []
    for spec in specs:
        file = known.pop(spec["file_path"], None) or GeneratedFile(
            project_id=project.id
        )
        for key, value in spec.items():
            setattr(file, key, value)
        files.append(file)
    db.add_all(files)
    db.flush()

    kept = [file.id for file in files]
    kept += [known[path].id for path in staying if path in known]
    gone = db.scalars(
        select(GeneratedFile.id).where(
            GeneratedFile.project_id == project.id, GeneratedFile.id.not_in(kept)
        )
    ).all()
    if gone:
        db.execute(
            update(ChatConversation)
            .where(ChatConversation.file_id.in_(gone))
            .values(file_id=None)
        )
        db.execute(delete(GeneratedFile).where(GeneratedFile.id.in_(gone)))
    return files
