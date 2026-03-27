from app.database.database import engine
from app.database.models import (
    Annotation,
    Conversation,
    DataTableExtractionJob,
    DataTableExtractionResult,
    DataTableRow,
    Highlight,
    Message,
    Paper,
    PaperNote,
    Project,
    ProjectPaper,
    ProjectRole,
    User,
)
from fastapi import FastAPI, Request
from sqladmin import Admin, ModelView
from sqladmin.authentication import AuthenticationBackend


class UserAdmin(ModelView, model=User):
    column_list = [User.id, User.name]
    column_searchable_list = [User.name]


class ProjectAdmin(ModelView, model=Project):
    column_list = [Project.id, Project.title, Project.description]
    column_searchable_list = [Project.title]


class ProjectRoleAdmin(ModelView, model=ProjectRole):
    column_list = [ProjectRole.id, "project", "user", ProjectRole.role]
    column_searchable_list = [ProjectRole.role, ProjectRole.project_id, ProjectRole.user_id]
    column_sortable_list = [ProjectRole.role]


class ProjectPaperAdmin(ModelView, model=ProjectPaper):
    column_list = [ProjectPaper.id, ProjectPaper.project_id, ProjectPaper.paper_id]
    column_searchable_list = [ProjectPaper.project_id, ProjectPaper.paper_id]


class HighlightAdmin(ModelView, model=Highlight):
    column_list = [Highlight.id, Highlight.user_id, Highlight.paper_id, Highlight.raw_text]
    column_searchable_list = [Highlight.raw_text]


class PaperAdmin(ModelView, model=Paper):
    column_list = [Paper.id, Paper.title, Paper.user_id]
    column_searchable_list = [Paper.title]


class AnnotationAdmin(ModelView, model=Annotation):
    column_list = [Annotation.id, Annotation.user_id, Annotation.paper_id, Annotation.content]
    column_searchable_list = [Annotation.content]


class PaperNoteAdmin(ModelView, model=PaperNote):
    column_list = [PaperNote.id, PaperNote.user_id, PaperNote.paper_id, PaperNote.content]
    column_searchable_list = [PaperNote.content]


class ConversationAdmin(ModelView, model=Conversation):
    column_list = [Conversation.id, Conversation.user_id, Conversation.conversable_id, Conversation.title]
    column_searchable_list = [Conversation.title]


class MessageAdmin(ModelView, model=Message):
    column_list = [Message.id, Message.user_id, Message.conversation_id, Message.content, Message.role]
    column_searchable_list = [Message.content]


class DataTableExtractionJobAdmin(ModelView, model=DataTableExtractionJob):
    column_list = [DataTableExtractionJob.id, DataTableExtractionJob.project_id, DataTableExtractionJob.status, DataTableExtractionJob.created_at]
    column_searchable_list = [DataTableExtractionJob.project_id, DataTableExtractionJob.status]


class DataTableExtractionResultAdmin(ModelView, model=DataTableExtractionResult):
    column_list = [DataTableExtractionResult.id, DataTableExtractionResult.success, DataTableExtractionResult.created_at]
    column_searchable_list = [DataTableExtractionResult.success]


class DataTableRowAdmin(ModelView, model=DataTableRow):
    column_list = [DataTableRow.id, DataTableRow.data_table_id, DataTableRow.paper_id, DataTableRow.values, DataTableRow.created_at]
    column_searchable_list = [DataTableRow.data_table_id, DataTableRow.paper_id]


class LocalAdminAuth(AuthenticationBackend):
    """Simple password-only auth for local desktop admin panel."""

    super_password = "admin"

    async def login(self, request: Request) -> bool:
        form = await request.form()
        if form.get("password") == self.super_password:
            request.session["authenticated"] = True
            return True
        return False

    async def logout(self, request: Request) -> bool:
        request.session.clear()
        return True

    async def authenticate(self, request: Request) -> bool:
        return bool(request.session.get("authenticated"))


def setup_admin(app: FastAPI):
    admin = Admin(app, engine, authentication_backend=LocalAdminAuth(secret_key="local"))
    admin.add_view(UserAdmin)
    admin.add_view(PaperAdmin)
    admin.add_view(HighlightAdmin)
    admin.add_view(AnnotationAdmin)
    admin.add_view(PaperNoteAdmin)
    admin.add_view(ConversationAdmin)
    admin.add_view(MessageAdmin)
    admin.add_view(ProjectAdmin)
    admin.add_view(ProjectRoleAdmin)
    admin.add_view(ProjectPaperAdmin)
    admin.add_view(DataTableExtractionJobAdmin)
    admin.add_view(DataTableExtractionResultAdmin)
    admin.add_view(DataTableRowAdmin)
