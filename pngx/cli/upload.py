import pathlib

import click

from pngx.asyncio import asyncio_run
from pngx.pngx import PaperlessNGX


@click.command
@click.option("--owner", "-o", help="Owner for uploaded documents")
@click.option(
    "--group",
    "-g",
    "groups",
    multiple=True,
    help="Groups for uploaded documents",
)
@click.option(
    "--correspondent",
    "-c",
    help="Correspondent for uploaded documents",
)
@click.option(
    "--correspondent-must-exist/--make-missing-correspondent",
    is_flag=True,
    help=(
        "Correspondent will not be created, but an error produced "
        "if correspondent does not exist"
    ),
)
@click.option(
    "--tag",
    "-t",
    "tags",
    multiple=True,
    help="Tags to assign to the documents",
)
@click.option(
    "--tags-must-exist/--make-missing-tags",
    help=(
        "Tags will not be created, "
        "but an error produced if a tag does not exist"
    ),
)
@click.option(
    "--datere",
    "dateres",
    multiple=True,
    help="Python regular expressions to extract date and remainder groups",
)
@click.option(
    "--namere",
    "nameres",
    multiple=True,
    help="Python regular expressions to manipulate document name",
)
@click.option(
    "--tries",
    type=click.IntRange(min=1),
    default=3,
    help="Retry this many times to upload documents",
)
@click.option(
    "--monitor", "-m", is_flag=True, help="Upload files in paths as they appear"
)
@click.option("--remove", is_flag=True, help="Remove files once uploaded")
@click.argument("filenames", type=click.Path(path_type=pathlib.Path), nargs=-1)
@click.pass_obj
@asyncio_run
async def upload(
    pngx: PaperlessNGX,
    filenames: list[pathlib.Path],
    owner: str | None,
    groups: list[str],
    correspondent: str,
    correspondent_must_exist: bool,
    tags: list[str],
    tags_must_exist: bool,
    dateres: list[str],
    nameres: list[str],
    tries: int,
    remove: bool,
) -> None:
    """Upload files to Paperless NGX"""
    try:
        async with pngx.connect():
            await pngx.upload(
                filenames,
                owner=owner,
                groups=groups,
                correspondent=correspondent,
                correspondent_must_exist=correspondent_must_exist,
                tags=tags,
                tags_must_exist=tags_must_exist,
                dateres=dateres,
                nameres=nameres,
                tries=tries,
                remove=remove,
            )

    except PaperlessNGX.Exception as err:
        raise click.UsageError(str(err)) from err
