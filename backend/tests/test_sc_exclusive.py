"""Screen Central-only series (INSTR 1202T0200Z): no DramaRama lane ever posts them — planner, pins, promotions,
DramaRama Long recuts and Drive imports. No provider calls."""
import asyncio
import datetime
from zoneinfo import ZoneInfo

import pytest

from backend.app.models import QueueItem
from backend.app.social import queue_manager as qm, upload_post as up

ET = ZoneInfo("America/New_York")
UTC = datetime.timezone.utc
SERIES = "Ex Hunted Me in Court After I Fled Pregnant [7672862069703595025]"
FB = ["09:00", "13:00", "17:00", "21:00"]


def at(d, h):
    return datetime.datetime(2026, 12, d, h, tzinfo=ET).astimezone(UTC)


@pytest.fixture
def drama(session):
    cfg = qm.load_schedule(session)
    qm.save_schedule(session, {**cfg, "timezone": "America/New_York", "pipelines": {
        "DramaRama": {"posts_per_day": 4, "platforms": {"facebook": FB}},
        "DramaRama Long": {"platforms": {"facebook": ["20:00"]}}}})
    yield
    qm.save_schedule(session, None)


def row(s, series, n, pipeline="DramaRama", **kw):
    kw.setdefault("video_path", "video.mp4")
    kw.setdefault("accounts", ["Dramarama:facebook"])
    kw.setdefault("title", f"Reviewed hook | Part {n}")
    it = QueueItem(pipeline=pipeline, source=f"{pipeline} / {series}", status="ready",
                   video_name=f"20260811_{series.split(' [')[0]}_EP{n:03d}_x_7672862064964128017.mp4",
                   description="d", tags="#DramaRama", **kw)
    s.add(it)
    s.commit()
    return it


def test_the_list_holds_ex_hunted_by_id_and_name():
    assert qm.SC_EXCLUSIVE_SERIES["7672862069703595025"] == "Ex Hunted Me in Court After I Fled Pregnant"
    assert qm.sc_exclusive(SERIES)
    assert qm.sc_exclusive("Some Other Folder [7672862069703595025]")          # renamed folder: the id still matches
    assert qm.sc_exclusive("ex hunted me in court after i fled pregnant [123]")  # re-uploaded under a new id
    assert not qm.sc_exclusive("My Ex Never Filed Our Divorce [7700502382509102100]")


def test_dramarama_planner_never_gives_it_a_slot(session, drama):
    ex = [row(session, SERIES, n) for n in (1, 2)]
    other = row(session, "Alpha [1]", 1)
    qm.plan_schedule(session, at(2, 7))
    assert [x.scheduled_at for x in ex] == [None, None]
    assert other.scheduled_at is not None
    _, _, plans, _ = qm.drama_net_plans(session, at(2, 7))
    assert not any(qm.sc_exclusive(it) for it, _ in plans.get("facebook", []))


def test_dramarama_long_recut_of_it_gets_no_slot(session, drama):
    recut = row(session, SERIES, 1, pipeline="DramaRama Long", title="The Beginning | Ex Hunted Me in Court After I Fled Pregnant")
    qm.plan_schedule(session, at(2, 7))
    assert recut.scheduled_at is None


@pytest.mark.parametrize("pipeline,accounts", [
    ("DramaRama", ["Dramarama:facebook"]),            # FB winners / pilots / Stories
    ("DramaRama", ["Dramarama:youtube"]),
    ("DramaRama Long", ["Dramarama:facebook"]),       # recuts
])
def test_a_pinned_or_promoted_row_is_refused_before_any_download(session, drama, monkeypatch, pipeline, accounts):
    monkeypatch.setattr("backend.app.drive_sync.download_drive_file", lambda *a: pytest.fail("downloaded"))
    monkeypatch.setattr(up, "upload_video", lambda *a, **k: pytest.fail("sent"))
    it = row(session, SERIES, 3, pipeline=pipeline, accounts=accounts, pinned_at=at(2, 9), scheduled_at=at(2, 9))
    with pytest.raises(up.UploadPostError, match="Screen Central-only"):
        asyncio.run(qm.publish_queue_item(it.id, session, regular=False))


def test_screen_central_rows_of_it_are_not_refused():
    it = QueueItem(pipeline="Screen Central DramaRama", source=f"Screen Central DramaRama / {SERIES}",
                   accounts=["Cinama:youtube"], title="Ex Hunted Me in Court After I Fled Pregnant | Part 1")
    assert qm.sc_exclusive(it) and not qm.drama_lane_refuses(it)


def test_drive_sync_of_the_dramarama_folder_skips_it(session, monkeypatch):
    from backend.app import drive_sync

    class Req:
        def __init__(self, v): self.v = v
        def execute(self): return self.v

    class Files:
        def get(self, **k): return Req({"name": "DramaRama"})
        def list(self, q, **k):
            if "folder" in q:
                return Req({"files": [{"id": "f1", "name": SERIES}, {"id": "f2", "name": "Alpha [1]"}]})
            fid = q.split("'")[1]
            return Req({"files": [{"id": f"v-{fid}", "name": f"{fid}_EP001.mp4", "mimeType": "video/mp4"}]})

    class Svc:
        def files(self): return Files()

    monkeypatch.setattr(drive_sync, "get_drive_service", lambda: Svc())
    drive_sync.sync_drive_to_queue("https://drive.google.com/drive/folders/parent123", "", False, session)
    names = [it.source for it in session.query(QueueItem).all()]
    assert any("Alpha" in n for n in names)
    assert not any(qm.sc_exclusive(n) for n in names)
