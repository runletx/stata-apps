import asyncio

import pytest

from stata_apps import server  # noqa: F401  (register tools before importing their modules)
from stata_apps import kit_tools, export_tools
from stata_apps.publication import publish, stage
from stata_apps.session import StaleRequest


def test_pair_race(tmp_path, monkeypatch):
    from stata_apps import pick_tools
    monkeypatch.setattr(pick_tools, "note_saved", lambda p: None)
    code, data = tmp_path / "x.do", tmp_path / "x.dta"

    async def go():
        barrier = asyncio.Barrier(2)

        @publish
        async def save(value):
            stage(data).write_text(value)
            stage(code).write_text(value)
            await barrier.wait()

        results = await asyncio.gather(save("one"), save("two"), return_exceptions=True)
        assert results.count(None) == 1
        assert sum(isinstance(r, export_tools.ExportError) for r in results) == 1
        assert code.read_text() == data.read_text()
        data.unlink()
        with pytest.raises(export_tools.ExportError):
            await asyncio.gather(save("a"), save("b"))
        assert list(tmp_path.iterdir()) == [code]

    asyncio.run(go())


@pytest.mark.parametrize("reset", [True, False])
@pytest.mark.parametrize("event", [True, False])
def test_switch_before_snapshot(tmp_path, monkeypatch, reset, event):
    from types import SimpleNamespace

    async def go():
        ready, resume = asyncio.Event(), asyncio.Event()
        job = SimpleNamespace(session_id="a", epoch=1, job_id="id", kind="test")
        session = SimpleNamespace(session_id="a", epoch=1)

        async def call(op, args, *, expect, timeout):
            assert expect == ("a", 1)
            if args.get("snapshot_path"):
                ready.set()
                await resume.wait()
                if expect != (session.session_id, session.epoch):
                    raise StaleRequest(*expect, session.session_id, session.epoch)
                pytest.fail("wrong data")
            return {"changed": True, "N": 3}, "a", 1

        session.call = call
        api = export_tools if event else kit_tools
        monkeypatch.setattr(api, "session", session)
        monkeypatch.setattr(api, "ENGINE", "stata")
        target = tmp_path / "a.do"
        if event:
            monkeypatch.setattr(api, "_pick_job", lambda _: job)
            monkeypatch.setattr(api, "_specs_of", lambda _: ({}, [], []))
            monkeypatch.setattr(api.dofile, "needed_vars", lambda *a: ["x"])
            task = api.export("id", str(target), write=True)
        else:
            task = publish(api._do_source)(vars(job), ["x"], {"notes": []}, target, True, False, True)
        pending = asyncio.create_task(task)
        await asyncio.wait_for(ready.wait(), 3)
        if reset:
            session.session_id = "b"
        else:
            session.epoch += 1
        resume.set()
        with pytest.raises(export_tools.ExportError, match="Recreate"):
            await pending
        assert not list(tmp_path.iterdir())

    asyncio.run(go())


def test_store_eviction_does_not_return_latest(monkeypatch):
    store = kit_tools.KitStore()
    monkeypatch.setattr(kit_tools, "store", store)
    store.KEEP = 1
    for name in ("old", "new"):
        store.put({"id": name, "provenance": {"session_id": "a", "epoch": 1}}, None, {}, opened=True)
    assert store.get("old") is None and store.current == "new"
    assert store.get("new")["spec"]["id"] == "new"


def test_overwrite_failure_rolls_back(tmp_path, monkeypatch):
    from stata_apps import publication
    code = tmp_path / "result.do"
    data = tmp_path / "result.dta"
    code.write_text("old code")
    data.write_text("old snapshot")

    @publish
    async def write(*, overwrite):
        stage(data).write_text("new snapshot")
        stage(code).write_text("new code")

    original = publication.os.replace

    def broken(src, dest):
        if dest == code and src.suffix == ".do":
            raise PermissionError("locked")
        return original(src, dest)

    monkeypatch.setattr(publication.os, "replace", broken)
    with pytest.raises(export_tools.ExportError, match="locked"):
        asyncio.run(write(overwrite=True))
    assert code.read_text() == "old code" and data.read_text() == "old snapshot"
    assert set(tmp_path.iterdir()) == {code, data}

@pytest.mark.parametrize("reset", [True, False])
def test_switch_after_variable_list(tmp_path, monkeypatch, reset):
    from types import SimpleNamespace

    async def go():
        before, resume = asyncio.Event(), asyncio.Event()
        session = SimpleNamespace(session_id="a", epoch=1)

        async def call(op, args, *, expect, timeout):
            assert expect == ("a", 1)
            if op == "kit":
                before.set()
                await resume.wait()
                return {"vars": [{"name": "x"}]}, "a", 1
            assert "snapshot_path" not in args
            assert expect != (session.session_id, session.epoch)
            raise StaleRequest(*expect, session.session_id, session.epoch)

        session.call = call
        monkeypatch.setattr(kit_tools, "session", session)
        monkeypatch.setattr(kit_tools, "ENGINE", "stata")
        task = publish(kit_tools._do_source)({"session_id": "a", "epoch": 1}, None, {"notes": []},
                                             tmp_path / "a.do", True, False, True)
        pending = asyncio.create_task(task)
        await asyncio.wait_for(before.wait(), 3)
        if reset:
            session.session_id = "b"
        else:
            session.epoch += 1
        resume.set()
        with pytest.raises(export_tools.ExportError, match="Recreate"):
            await pending
        assert not list(tmp_path.iterdir())

    asyncio.run(go())


def test_concurrent_real_export_path(tmp_path, monkeypatch):
    from pathlib import Path
    from types import SimpleNamespace
    from stata_apps import pick_tools

    async def go():
        barrier = asyncio.Barrier(2)
        store = kit_tools.KitStore()
        session = SimpleNamespace(session_id="a", epoch=1)
        for key in ["one", "two"]:
            store.put({"id": key, "kind": "table.models", "recipe": "regression",
                       "provenance": {"session_id": "a", "epoch": 1}}, None, {})

        async def call(op, args, *, expect, timeout):
            assert expect == ("a", 1)
            if "snapshot_path" in args:
                Path(args["snapshot_path"]).write_text(asyncio.current_task().get_name())
                await barrier.wait()
            return {"N": 1, "changed": True}, "a", 1

        session.call = call
        monkeypatch.setattr(kit_tools, "store", store)
        monkeypatch.setattr(kit_tools, "session", session)
        monkeypatch.setattr(kit_tools, "ENGINE", "stata")
        monkeypatch.setattr(kit_tools.kdofile, "needed_vars", lambda spec: ["x"])
        monkeypatch.setattr(kit_tools.kdofile, "build", lambda spec, **kw: spec["id"])
        monkeypatch.setattr(pick_tools, "note_saved", lambda p: None)
        path = tmp_path / "table.do"
        tasks = [asyncio.create_task(kit_tools.export(k, view=None, fmt="do", lang="en", path=str(path),
                                                     write=True, overwrite=False, snapshot=True, content=False,
                                                     siunitx=False), name=k) for k in store.items]
        results = await asyncio.wait_for(asyncio.gather(*tasks, return_exceptions=True), 5)
        assert sum(isinstance(r, export_tools.ExportError) for r in results) == 1, results
        assert sum(isinstance(r, dict) and r["written"] for r in results) == 1
        assert path.read_text() == (tmp_path / "table_data.dta").read_text()
        assert len(list(tmp_path.iterdir())) == 2

    asyncio.run(go())
