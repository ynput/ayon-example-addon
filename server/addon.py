from typing import ClassVar, cast

from ayon_server.actions import (
    ActionExecutor,
    ExecuteResponseModel,
    SimpleActionManifest,
)
from ayon_server.addons import BaseServerAddon
from ayon_server.addons.models import FrontendScopes
from ayon_server.api.dependencies import CurrentUser, ProjectName
from ayon_server.entities import FolderEntity
from ayon_server.entities.models.folder import FolderModel
from ayon_server.events import EventModel
from ayon_server.exceptions import (
    NotFoundException,
    NotImplementedException,
)
from ayon_server.helpers.get_entity_class import get_entity_class
from ayon_server.lib.postgres import Postgres
from ayon_server.logging import logger

from .actions import (
    EXAMPLE_SIMPLE_ACTIONS,
    handle_attribute_action,
    handle_file_action,
    handle_list_action,
)
from .settings import ExampleSettings
from .site_settings import ExampleSiteSettings


class ExampleAddon(BaseServerAddon):
    settings_model: type[ExampleSettings] = ExampleSettings
    site_settings_model: type[ExampleSiteSettings] = ExampleSiteSettings

    # frontend_scopes defines, where the web frontend of the addon
    # should be displayed in openpype web app.
    # Supported scopes are "project" and "settings"
    #
    # Additional arguments may be passed (in this case)
    # to show the project hierarchy sidebar.

    frontend_scopes: ClassVar[FrontendScopes] = {
        "project": {"sidebar": "hierarchy"},
    }

    # Addon type defines the type of the addon.
    # it can be either "server" or "pipeline".
    # Server addons can be switched without creating a new
    # bundle.

    addon_type = "server"

    # intitalize method is called during the addon initialization
    # You can use it to register its custom REST endpoints

    def initialize(self) -> None:
        self.add_endpoint(
            "get-random-folder/{project_name}",
            self.get_random_folder,
            method="GET",
        )

    def get_private_dir(self) -> str:
        return "/storage/example_bordel"

    async def setup(self) -> None:
        pass

        # If the addon makes a change in server configuration,
        # e.g. adding a new attribute, you may trigger a server
        # restart by calling self.restart_server()
        # Use it with caution and only when necessary!
        # You don't want to restart the server every time the addon is loaded.

        # self.request_server_restart()

    # Example REST endpoint

    async def get_random_folder(
        self,
        user: CurrentUser,
        project_name: ProjectName,
    ) -> FolderModel:
        """Return a random folder from the database"""

        settings = cast(
            "ExampleSettings", await self.get_project_settings(project_name)
        )
        assert settings is not None  # Keep mypy happy

        # Get a random folder id from the project
        try:
            result = await Postgres.fetch(
                f"""
                SELECT id FROM project_{project_name}.folders
                WHERE folder_type = $1
                ORDER BY RANDOM() LIMIT 1
                """,
                settings.folder_type,
            )
        except Postgres.UndefinedTableError as e:
            raise NotFoundException(f"Project {project_name} not found") from e

        try:
            folder_id = result[0]["id"]
        except IndexError as e:
            raise NotFoundException("No folder found") from e

        # Load the folder entity

        folder = await FolderEntity.load(project_name, folder_id)

        # ensure_read_access method raises ForbiddenException, when the user
        # does not have rights to view the folder.

        await folder.ensure_read_access(user)

        # FolderEntity.as_user returns the folder (similarly to folder.payload)
        # but it respects the user access level (so it may hide certain attributes)
        return folder.as_user(user)

    #
    # Event handlers
    #

    async def get_cached_setting(self) -> str:
        """
        We use this setting in a event handler so it is a good idea
        to cache it for better performance.
        """
        if not hasattr(self, "_cached_setting") or self._cached_setting is None:
            studio_settings = cast("ExampleSettings", await self.get_studio_settings())
            self._cached_setting = studio_settings.grouped_settings.favorite_color
        return self._cached_setting

    async def on_settings_changed(
        self,
        old_settings: ExampleSettings,
        new_settings: ExampleSettings,
        **kwargs,
    ) -> None:
        """
        This method is called when the settings are changed.
        We update the cached setting here.
        """
        _ = old_settings, kwargs  # Unused
        new_favorite_color = new_settings.grouped_settings.favorite_color
        logger.debug(
            f"Example addon settings changed.New favorite color is {new_favorite_color}"
        )
        self._cached_setting = new_favorite_color

    async def on_task_status_changed(self, event: EventModel) -> None:
        favorite_color = await self.get_cached_setting()
        logger.debug(f"Example addon says, that {event.description}")
        logger.debug(f"Admin's favorite color is {favorite_color}")

    #
    # Browser actions
    #

    async def get_simple_actions(
        self,
        project_name: str | None = None,
        variant: str = "production",
    ) -> list[SimpleActionManifest]:
        """Return a list of simple actions provided by the addon"""

        _ = project_name  # Unused
        _ = variant  # Unused
        return EXAMPLE_SIMPLE_ACTIONS

    async def execute_action(
        self,
        executor: ActionExecutor,
    ) -> ExecuteResponseModel:
        """Execute an action provided by the addon"""

        if executor.identifier == "example-file-action":
            return await handle_file_action(executor)

        if executor.identifier == "example-attribute-action":
            return await handle_attribute_action(executor)

        if executor.identifier.startswith("example-list-action"):
            return await handle_list_action(executor)

        if executor.identifier.startswith("example-"):
            context = executor.context
            entity_type = context.entity_type
            entity_id = context.entity_ids[0]

            entity_class = get_entity_class(entity_type)
            entity = await entity_class.load(context.project_name, entity_id)

            return await executor.get_simple_response(
                message=f"Example action executed on {entity.type} {entity.path}",
            )

        if executor.identifier.startswith("launch-"):
            return await executor.get_launcher_action_response(args=["i_wont_work"])

        raise NotImplementedException(f"Not implemented action: {executor.identifier}")
