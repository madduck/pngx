import hashlib
import logging
import pathlib

import click
from yarl import URL

from pngx.asyncio import asyncio_run
from pngx.pngx import PaperlessNGX

logger = logging.getLogger(__name__)


def create_url_shortcut(url: URL, path: pathlib.Path) -> pathlib.Path:
    scpath = path.with_suffix(f"{path.suffix}.url")
    with open(scpath, "w") as f:
        print("[InternetShortcut]", file=f)
        print(f"URL={url}", file=f)
        print(r"IconFile=C:\Windows\System32\SHELL32.dll", file=f)
        print("IconIndex=132", file=f)

    return scpath


@click.command
@click.option(
    "--delete", "-d", is_flag=True, help="Remove files that are present in PGNX"
)
@click.option(
    "--shortcut-url",
    "-su",
    help="Create a URL shortcut to files present in PGNX with this base URL",
)
@click.option(
    "--shortcut",
    "-s",
    is_flag=True,
    help="Create a URL shortcut to files present in PGNX",
)
@click.argument("filenames", type=click.Path(path_type=pathlib.Path), nargs=-1)
@click.pass_obj
@asyncio_run
async def check(
    pngx: PaperlessNGX,
    filenames: list[pathlib.Path],
    delete: bool,
    shortcut: bool,
    shortcut_url: None | str,
) -> None:
    """Check for existence of files in Paperless NGX"""
    url = URL(shortcut_url) if shortcut_url else pngx._url / "documents"
    try:
        async with pngx.connect():
            for f in filenames:
                checksum = hashlib.md5(f.read_bytes()).hexdigest()

                results = [
                    d async for d in await pngx.documents(checksum=checksum)
                ]

                if not results:
                    logger.info(f"{f} has not been uploaded")
                    continue

                assert len(results) == 1
                furl = url / str(results[0].id)
                logger.info(f"File {f} is at {furl}")

                if shortcut or shortcut_url is not None:
                    res = create_url_shortcut(furl, f)
                    logger.debug(f"Created shortcut: {res}")

                if delete:
                    f.unlink()
                    logger.debug("Unlinked: {f}")

    except PaperlessNGX.Exception as err:
        raise click.UsageError(str(err)) from err
