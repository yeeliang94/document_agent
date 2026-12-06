"""A job's sandbox kept open after its run, so a follow-up carries on in it (app/engine/warm.py)."""

import asyncio
import time
from types import SimpleNamespace

from app.engine import warm


class Box:
    def __init__(self, id='box', status='running'):
        self.id, self._status, self.deleted = id, status, False
        self.client = SimpleNamespace(containers=SimpleNamespace(delete=self._delete))

    async def _delete(self, container_id):
        self.deleted = True

    async def status(self):
        return self._status


def test_a_parked_sandbox_is_taken_back_once_with_what_it_holds():
    async def go():
        box = Box()
        warm.park('job', warm.Parked(box, '4g', {'packet.zip': ('abc', '/mnt/data/p.zip')}, outputs='o1'))
        assert warm.is_parked('job')
        back = await warm.take('job', '4g')
        assert back.box is box and back.uploads['packet.zip'] == ('abc', '/mnt/data/p.zip') and back.outputs == 'o1'
        assert await warm.take('job', '4g') is None and not box.deleted

    asyncio.run(go())


def test_a_sandbox_with_other_memory_gone_or_past_its_time_is_deleted_not_reused():
    async def go():
        for box, memory, late in ((Box('a'), '16g', False), (Box('b', 'expired'), '4g', False), (Box('c'), '4g', True)):
            warm.park('job', warm.Parked(box, '4g'))
            if late:
                warm._parked['job'].until = time.monotonic() - 1
            assert await warm.take('job', memory) is None and box.deleted

    asyncio.run(go())


def test_a_parked_sandbox_is_deleted_when_its_time_is_up_or_the_app_stops(monkeypatch):
    async def go():
        monkeypatch.setattr(warm, 'KEEP_MINUTES', 0)
        first = Box('a')
        warm.park('one', warm.Parked(first, '4g'))
        await asyncio.sleep(0.01)
        assert first.deleted and not warm.is_parked('one')

        monkeypatch.setattr(warm, 'KEEP_MINUTES', 18)
        second, replaced, third = Box('b'), Box('c'), Box('d')
        warm.park('two', warm.Parked(second, '4g'))
        warm.park('two', warm.Parked(replaced, '4g'))  # a later run of the same job: the earlier one goes
        warm.park('three', warm.Parked(third, '4g'))
        await asyncio.sleep(0.01)
        assert second.deleted and not replaced.deleted
        await warm.close_all()
        assert replaced.deleted and third.deleted and not warm.is_parked('two')

    asyncio.run(go())


def test_the_outputs_fingerprint_changes_with_any_file_or_name(tmp_path):
    (tmp_path / 'a.xlsx').write_bytes(b'1')
    first = warm.outputs_fingerprint(tmp_path)
    assert warm.outputs_fingerprint(tmp_path) == first
    (tmp_path / 'a.xlsx').write_bytes(b'2')
    second = warm.outputs_fingerprint(tmp_path)
    (tmp_path / 'a.xlsx').rename(tmp_path / 'b.xlsx')
    assert len({first, second, warm.outputs_fingerprint(tmp_path)}) == 3
    assert warm.outputs_fingerprint(tmp_path / 'missing') == warm.outputs_fingerprint(tmp_path / 'also-missing')


def test_a_new_parked_sandbox_is_not_wanted_until_the_run_says_so():
    assert warm.Parked(Box(), '4g').wanted is False
