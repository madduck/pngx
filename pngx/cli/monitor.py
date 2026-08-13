import logging
import pathlib
import re
from typing import Self, cast

import click
from asyncinotify import Event, Inotify, Mask, Watch

from pngx.asyncio import asyncio_run
from pngx.pngx import PaperlessNGX

logger = logging.getLogger(__name__)


# ignore for typing due to missing stubs in asyncinotify:
class RecursiveInotify(Inotify):  # type: ignore[misc]
    _DIR_MASK = Mask.MOVED_FROM | Mask.MOVED_TO | Mask.CREATE | Mask.IGNORED

    def __init__(self) -> None:
        super().__init__()
        self._mask_map: dict[pathlib.Path, Mask | None] = {}

    def add_recursive_watch(
        self, path: pathlib.Path, mask: Mask | None = None
    ) -> list[Watch]:
        watches: list[Watch] = []
        for root, _, _ in path.walk():
            if not root.is_dir():
                continue

            self._mask_map[root] = mask
            if mask is None:
                mask = self._DIR_MASK
            else:
                mask |= self._DIR_MASK
            watches.append(self.add_watch(root, mask))
            logger.debug(f"Added a watch for directory {root}")

        return watches

    def __enter__(self) -> Self:
        return self

    def __iter__(self) -> Self:
        return self

    def __aiter__(self) -> Self:
        return self

    def sync_get(self) -> Event | None:
        ev = super().sync_get()
        if ev is None:
            return None

        if Mask.ISDIR in ev.mask:
            self._handle_directory_event(ev)

        return ev

    async def get(self) -> Event:
        ev = await super().get()

        if Mask.ISDIR in ev.mask:
            self._handle_directory_event(ev)

        return ev

    def _handle_directory_event(self, event: Event) -> None:
        if event.path is None:
            return

        elif Mask.CREATE in event.mask or Mask.MOVED_TO in event.mask:
            # created new folder or folder moved in, add watches
            mask = self._DIR_MASK
            if (stored_mask := self._mask_map.get(event.path)) is not None:
                mask |= stored_mask
            self.add_recursive_watch(event.path, mask)

        elif Mask.MOVED_FROM in event.mask:
            event_path = pathlib.PurePath(event.path)
            # a folder is moved to another location, remove watch
            # for this folder and subfolders
            for watch in self._watches.values():
                if watch.path == event_path or event_path in watch.path.parents:
                    logger.debug(f"Removing watch on directory: {event.path}")
                    self.rm_watch(watch)

        # IGNORED (directory deletion) is already handled within asyncinotify
        # at this point


def _identify_parent(
    file: pathlib.Path, folders: list[pathlib.Path]
) -> pathlib.Path | None:
    parent = None
    for folder in folders:
        if folder in file.parents:
            parent = folder
            break

    return parent


def _folder_to_tag(folder: str, tagres: list[str]) -> str:
    tag: str = folder
    for rgx in tagres or []:
        if rgx[0] == "s":
            delim: str = rgx[1]
            parts: list[str] = rgx.split(delim)
            if len(parts) not in (3, 4):
                logger.error(f"Invalid regular expression: {rgx}")
                continue

            prev = tag
            tag = re.sub(parts[1], parts[2], tag)
            logger.debug(f"tagre: {prev} ~= {rgx} → {tag}")

        else:
            logger.error(f"Regular expression must start with 's': {rgx}")
            continue

    logger.debug(f"Tag extracted from folder {folder}: {tag}")
    return tag


async def _filter_event(event: Event, done: set[pathlib.Path]) -> bool:
    try:
        if event.path is None:
            logger.debug(f"Skipping event without a path: {event}")
            return False

        elif event.path.is_dir() or Mask.ISDIR in event.mask:
            logger.debug(f"Skipping event for directory: {event.path}")
            return False

        elif Mask.MOVED_FROM in event.mask:
            logger.debug(f"Skipping event for {event.path} (move source)")
            return False

        elif Mask.IGNORED in event.mask:
            logger.debug(f"Skipping event for {event.path} (ignored)")
            return False

        elif event.path in done:
            logger.debug(f"Skipping file already done: {event.path}")
            return False

        elif event.path.stat().st_size == 0:
            logger.warning(f"Skipping event for empty file: {event}")
            return False

        return True

    except FileNotFoundError as err:
        logger.warning(f"File disappeared: {err}")
        return False


def _setup_watches(
    inotify: RecursiveInotify,
    folders: list[pathlib.Path],
    garbage_folder: pathlib.Path | None,
) -> dict[pathlib.Path, pathlib.Path]:
    garbages: dict[pathlib.Path, pathlib.Path] = {}
    for folder in folders:
        if not folder.is_dir():
            raise click.BadArgumentUsage(f"Not a folder: {folder}")
        watches = inotify.add_recursive_watch(folder, Mask.CLOSE_WRITE)

        if garbage_folder is not None:
            f = garbage_folder
            if not garbage_folder.is_dir():
                if not garbage_folder.is_absolute():
                    f = folder / garbage_folder
                    for watch in watches:
                        if watch.path == f:
                            inotify.rm_watch(watch)
            garbages[folder] = f

    return garbages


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
    "--tag", "-t", "tags", multiple=True, help="Tags to assign to all uploads"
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
    "--folders-as-tags",
    is_flag=True,
    default=True,
    help="Treat parent folders as tags for each uploaded file",
)
@click.option(
    "--tagre",
    "tagres",
    multiple=True,
    help="Python regular expressions to apply to tags from folder structure",
)
@click.option(
    "--tries",
    type=click.IntRange(min=1),
    default=1,
    help="Retry this many times to upload documents",
)
@click.option("--remove", is_flag=True, help="Remove files once uploaded")
@click.option(
    "--garbage-folder",
    type=click.Path(path_type=pathlib.Path),
    default=None,
    help="Move files to this folder when done, instead of removing",
)
@click.option(
    "--dryrun", is_flag=True, help="Don't actually upload (or remove)"
)
@click.argument("folders", type=click.Path(path_type=pathlib.Path), nargs=-1)
@click.pass_obj
@asyncio_run
async def monitor(
    pngx: PaperlessNGX,
    folders: list[pathlib.Path],
    owner: str | None,
    groups: list[str],
    tags: list[str],
    tags_must_exist: bool,
    dateres: list[str],
    nameres: list[str],
    folders_as_tags: bool,
    tagres: list[str],
    tries: int,
    remove: bool,
    dryrun: bool,
    garbage_folder: pathlib.Path | None = None,
) -> None:
    """Monitor folders for new files and upload them"""

    tagset = set(tags)

    try:
        async with pngx.connect():
            with RecursiveInotify() as inotify:
                done: set[pathlib.Path] = set()

                garbages = _setup_watches(inotify, folders, garbage_folder)

                async for event in inotify:
                    if event is None:
                        continue

                    logger.debug(f"Handling event: {event}")
                    if not await _filter_event(event, done):
                        continue

                    path = cast(pathlib.Path, event.path)
                    if folders_as_tags:
                        # we can cast to Path since _filter_event checks it
                        parent = _identify_parent(path, folders)
                        if parent is None:
                            raise click.ClickException(
                                "Cannot identify parent folder for "
                                f"{event.path}"
                            )

                        parts = path.relative_to(parent).parts[:-1]
                        foldertags = {_folder_to_tag(p, tagres) for p in parts}
                        logger.info(
                            "Tags extracted from folder hierarchy: "
                            f"{', '.join(foldertags)}"
                        )
                        tagset |= foldertags

                    if not dryrun:
                        await pngx.upload(
                            [path],
                            owner=owner,
                            groups=groups,
                            tags=tagset,
                            tags_must_exist=tags_must_exist,
                            dateres=dateres,
                            nameres=nameres,
                            tries=tries,
                            remove=remove,
                            garbage_folder=garbages.get(event.watch.path),
                        )

    except PaperlessNGX.Exception as err:
        raise click.UsageError(str(err)) from err
