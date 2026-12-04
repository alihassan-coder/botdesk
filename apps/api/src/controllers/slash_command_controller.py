from src.schemas.slash_command import SlashCommandOut
from src.services import slash_command_service


def list_slash_commands() -> list[SlashCommandOut]:
    return [
        SlashCommandOut(
            name=command.name,
            title=command.title,
            description=command.description,
            kind=command.kind,
            args_hint=command.args_hint,
        )
        for command in slash_command_service.catalogue()
    ]
