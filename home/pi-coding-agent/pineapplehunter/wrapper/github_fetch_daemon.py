"""Broker pi-web-access reads and a narrow GitHub Actions CLI on the host."""

import argparse
import asyncio
import os
import re
import subprocess
import tempfile

from dbus_next import NameFlag, RequestNameReply
from dbus_next.aio import MessageBus
from dbus_next.service import ServiceInterface, method

BUS_NAME = "io.github.pineapplehunter.GitHubFetch1"
OBJECT_PATH = "/io/github/pineapplehunter/GitHubFetch1"
MAX_STREAM_BYTES = 8 * 1024 * 1024
VIEW_FIELDS = {
    "pr": (
        (
            "title,number,state,isDraft,author,baseRefName,headRefName,"
            "headRepositoryOwner,createdAt,mergedAt,closedAt,labels,milestone,"
            "additions,deletions,changedFiles,files,commits,reviews,"
            "statusCheckRollup,comments,body,closingIssuesReferences,url"
        ),
        (
            "title,number,state,isDraft,author,baseRefName,headRefName,"
            "headRepositoryOwner,createdAt,mergedAt,closedAt,labels,milestone,"
            "additions,deletions,changedFiles,files,commits,reviews,"
            "comments,body,url"
        ),
    ),
    "issue": (
        (
            "title,number,state,stateReason,author,createdAt,closedAt,labels,"
            "assignees,milestone,comments,body,"
            "closedByPullRequestsReferences,url"
        ),
        (
            "title,number,state,author,createdAt,closedAt,labels,assignees,"
            "milestone,comments,body,url"
        ),
    ),
}


def allowed(args: list[str]) -> bool:
    if len(args) == 7:
        kind, view, number, repo_flag, repo, json_flag, fields = args
        return (
            (view, repo_flag, json_flag) == ("view", "--repo", "--json")
            and number.isascii()
            and number.isdecimal()
            and repo.count("/") == 1
            and all(repo.split("/"))
            and not any(char in repo for char in ":\\%?#{}")
            and fields in VIEW_FIELDS.get(kind, ())
        )

    if len(args) not in (2, 4) or args[0] != "api":
        return False
    path, _, query = args[1].partition("?")
    parts = path.split("/")
    # Check the API route literally; don't let gh or the server reinterpret it.
    if (
        len(parts) < 3
        or parts[0] != "repos"
        or any(part in ("", ".", "..") for part in parts)
        or any(char in path for char in "%\\#{}")
    ):
        return False

    match parts[3:], args[2:]:
        case [], ["--jq", ".size" | ".default_branch"]:
            return not query
        case ["git", "trees", _, *_], ["--jq", ".tree[].path"]:
            return query == "recursive=1"
        case ["readme"] | ["contents", _, *_], ["--jq", ".content"]:
            return (
                query.startswith("ref=")
                and len(query) > 4
                and "&" not in query
                and "#" not in query
            )
        case ["pulls", number, "comments"], []:
            return number.isascii() and number.isdecimal() and query in (
                "per_page=100&page=1",
                "per_page=100&page=2",
                "per_page=100&page=3",
            )
        case ["pulls", "comments", number], []:
            return number.isascii() and number.isdecimal() and not query
    return False


def run(gh: str, args: list[str]) -> tuple[int, bytes, bytes]:
    env = {**os.environ, "GH_PROMPT_DISABLED": "1"}
    for key in ("GH_DEBUG", "DEBUG"):
        env.pop(key, None)

    with (
        tempfile.TemporaryFile() as output,
        tempfile.TemporaryFile() as errors,
    ):
        result = subprocess.run(
            [gh, *args],
            shell=False,
            check=False,
            cwd="/",
            stdin=subprocess.DEVNULL,
            stdout=output,
            stderr=errors,
            env=env,
            timeout=15,
        )
        status = result.returncode
        errors.seek(0)
        stderr = errors.read(MAX_STREAM_BYTES + 1)
        if len(stderr) > MAX_STREAM_BYTES:
            stderr = stderr[:MAX_STREAM_BYTES] + b"\ngh: stderr truncated\n"

        if status:
            return status, b"", stderr
        output.seek(0)
        stdout = output.read(MAX_STREAM_BYTES + 1)
        if len(stdout) > MAX_STREAM_BYTES:
            return 1, b"", b"gh: output too large\n" + stderr
        return 0, stdout, stderr


def valid_repo(repo: str) -> bool:
    owner, _, name = repo.partition("/")
    return (
        len(owner) <= 39
        and len(name) <= 100
        and re.fullmatch(r"[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*", owner) is not None
        and re.fullmatch(r"\.?[A-Za-z0-9_][A-Za-z0-9._-]*", name) is not None
        and not name.lower().endswith(".git")
    )


def valid_selector(selector: str) -> bool:
    # Reject flags and API path syntax; leave selector validation to gh.
    return (
        not selector.startswith("-")
        and selector not in ("", ".", "..")
        and not any(char in selector for char in "/\\%?#")
    )


def actions_args(args: list[str]) -> list[str] | None:
    match args:
        case ["run" | "workflow", "list", "--repo", repo]:
            repo_index = 3
        case ["run", "view", selector, "--repo", repo, *flags] if (
            valid_selector(selector)
            and flags in ([], ["--log"], ["--log-failed"])
        ):
            repo_index = 4
        case ["workflow", "run", selector, "--repo", repo] if (
            valid_selector(selector)
        ):
            repo_index = 4
        case _:
            return None
    if not valid_repo(repo):
        return None
    command = list(args)
    command[repo_index] = f"github.com/{repo}"
    return command


class GitHubFetch(ServiceInterface):
    def __init__(self, gh: str) -> None:
        super().__init__(BUS_NAME)
        self.gh = gh

    # dbus-next uses D-Bus signatures as annotations here.
    @method()
    async def Run(self, args: "as") -> "iayay":  # noqa: F722, F821
        command = args if allowed(args) else actions_args(args)
        if command is None:
            return [1, b"", b"gh: unsupported invocation\n"]
        try:
            reply = await asyncio.to_thread(run, self.gh, command)
            return list(reply)
        except (OSError, subprocess.TimeoutExpired):
            return [1, b"", b"gh: GitHub fetch failed on the host\n"]


async def serve(gh: str) -> None:
    connection = await MessageBus().connect()
    connection.export(OBJECT_PATH, GitHubFetch(gh))
    ownership = await connection.request_name(
        BUS_NAME, NameFlag.DO_NOT_QUEUE
    )
    if ownership != RequestNameReply.PRIMARY_OWNER:
        raise RuntimeError(f"could not own {BUS_NAME}: {ownership.name}")
    await connection.wait_for_disconnect()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("gh")
    asyncio.run(serve(parser.parse_args().gh))
