"""Stage outputs in their destination directory until all writes succeed."""
import os
from contextvars import ContextVar
from functools import wraps
from uuid import uuid4

from .session import StaleRequest

_pending = ContextVar("pending_exports")


def stage(path):
    tmp = path.with_name(f".sa_{uuid4().hex}{path.suffix}")
    _pending.get().append((tmp, path))
    return tmp


def publish(fn):
    @wraps(fn)
    async def wrapped(*args, **kwargs):
        from .export_tools import ExportError
        from .pick_tools import note_saved

        files, backups, created = [], [], []
        token = _pending.set(files)
        try:
            result = await fn(*args, **kwargs)
            for tmp, dest in files:
                if kwargs.get("overwrite") and dest.exists():
                    old = dest.with_name(f".sa_{uuid4().hex}.bak")
                    os.link(dest, old)
                    backups.append((old, dest))
                    os.replace(tmp, dest)
                else:
                    os.link(tmp, dest)
                    created.append((tmp, dest))
        except BaseException as exc:
            for tmp, dest in created:
                if dest.exists() and tmp.samefile(dest):
                    dest.unlink()
            for old, dest in backups:
                old.replace(dest)
            if isinstance(exc, StaleRequest):
                raise ExportError("Session or epoch changed. Recreate result / 请重新生成结果") from exc
            if isinstance(exc, FileExistsError):
                raise ExportError(f"{exc.filename2} already exists") from exc
            if isinstance(exc, OSError):
                raise ExportError(str(exc)) from exc
            raise
        finally:
            _pending.reset(token)
            for tmp, _ in files:
                tmp.unlink(missing_ok=True)
        for old, _ in backups:
            old.unlink(missing_ok=True)
        for _, dest in files:
            note_saved(dest)
        return result
    return wrapped
