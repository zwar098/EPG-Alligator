"""How the container starts the app: as root only to hand /config to an ordinary user (PUID and PGID,
1000 unless set), then as that user, with none of root's rights.

An install from before 0.10.0 has files that belong to root, so they change owner first. Where that can't
be done (some network drives) and the user can't write there either, the app stays root: the guide
matters more. Started as another user already (Docker's `user:`), it only checks that it can write.
"""

from __future__ import annotations

import logging
import os
import sys
import tempfile
from pathlib import Path

from . import config

log = logging.getLogger("app.start")

DEFAULT_ID = 1000
LOWEST_PORTS = Path("/proc/sys/net/ipv4/ip_unprivileged_port_start")


class BadId(ValueError):
    pass


def ids(environ=os.environ) -> tuple[int, int]:
    """The user and group to run as."""
    out = []
    for name in ("PUID", "PGID"):
        value = (environ.get(name) or "").strip() or str(DEFAULT_ID)
        if not (value.isascii() and value.isdigit() and int(value) < 2**32 - 1):
            raise BadId(f"{name} must be a number, such as 1000, not “{value}”")
        out.append(int(value))
    return out[0], out[1]


def _everything(folder: Path):
    """The folder and all in it. Links aren't followed."""
    yield str(folder)
    for parent, folders, files in os.walk(folder):
        for name in (*folders, *files):
            yield os.path.join(parent, name)


def hand_over(folder: Path, uid: int, gid: int) -> tuple[int, OSError | None]:
    """Give the folder and everything in it to the user: how many changed, and the first that couldn't."""
    changed, problem = 0, None
    for path in _everything(folder):
        try:
            st = os.lstat(path)
            if (st.st_uid, st.st_gid) != (uid, gid):
                os.lchown(path, uid, gid)
                changed += 1
        except FileNotFoundError:
            continue
        except OSError as exc:
            problem = problem or exc
    return changed, problem


def cant_write(folder: Path) -> str | None:
    """What in the folder this user can't write to, if anything. A file is really made: network
    drives can say yes and then refuse."""
    try:
        with tempfile.NamedTemporaryFile(dir=folder, prefix=".write-test-"):
            pass
    except OSError:
        return str(folder)
    for path in _everything(folder):
        need = os.R_OK | os.W_OK | (os.X_OK if os.path.isdir(path) else 0)
        if not os.path.islink(path) and os.path.exists(path) and not os.access(path, need):
            return path
    return None


def become(uid: int, gid: int) -> None:
    os.setgroups([])
    os.setgid(gid)
    os.setuid(uid)  # root's rights go with it
    os.environ["HOME"] = "/tmp"  # not /root


def could_write(folder: Path, uid: int, gid: int) -> bool:
    """`cant_write`, asked as that user, in a process of its own: there's no way back to root."""
    pid = os.fork()
    if pid == 0:
        try:
            become(uid, gid)
            os._exit(1 if cant_write(folder) else 0)
        except BaseException:  # noqa: BLE001
            os._exit(2)
    return os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]) == 0


def needs_root_for(port: int) -> bool:
    """Whether only root may listen on the port. In Docker that's rare: with `network_mode: host`."""
    try:
        return port < int(LOWEST_PORTS.read_text())
    except (OSError, ValueError):
        return port < 1024


def settle(folder: Path, port: int) -> None:
    """Leave this process as the user the app should run as."""
    uid, gid = ids()
    if os.geteuid() != 0:  # Docker's `user:`
        if stuck := cant_write(folder):
            me = f"{os.geteuid()}:{os.getegid()}"
            raise PermissionError(
                f"The app runs as user {me}, which can't write to {stuck}. On the computer running Docker, give it "
                f"the folder that {folder} is: sudo chown -R {me} <that folder>. Or take “user:” out of the compose "
                "file, and the app does this itself")
        return
    if uid == 0:
        log.info("Running as root, because PUID is 0")
        return
    if needs_root_for(port):
        log.warning("Running as root: only root can use port %d here. Set PORT to 1024 or higher to run without it", port)
        return
    changed, problem = hand_over(folder, uid, gid)
    if changed:
        log.info("%s now belongs to user %d:%d (%d files and folders)", folder, uid, gid, changed)
    if not could_write(folder, uid, gid):
        log.warning("Running as root: user %d:%d can't write to %s%s", uid, gid, folder,
                    f", and its owner can't be changed ({problem})" if problem else "")
        return
    become(uid, gid)
    log.info("Running as user %d:%d", uid, gid)


def main() -> None:
    logging.basicConfig(level="INFO", format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    port = os.environ.get("PORT") or "8080"
    try:
        config.DATA_DIR.mkdir(parents=True, exist_ok=True)
        settle(config.DATA_DIR, int(port))
    except (BadId, PermissionError) as exc:
        log.error("Can't start. %s", exc)
        sys.exit(1)
    # Replaces this process, so Docker's stop signal reaches the server.
    os.execvp("uvicorn", ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", port,
                          "--proxy-headers", "--forwarded-allow-ips=*"])


if __name__ == "__main__":
    main()
