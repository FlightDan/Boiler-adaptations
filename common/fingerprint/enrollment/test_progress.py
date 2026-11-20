import asyncio
import importlib.util
from pathlib import Path
import unittest


spec = importlib.util.spec_from_file_location('fingerprint_bridge', Path(__file__).with_name('main.py'))
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class RunningProcess:
    returncode = None


class EnrollmentProgressTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.plugin = module.Plugin()
        self.plugin.enroll_state = {'result': 'identifying', 'samples': 0, 'total': 8}
        self.plugin.enroll_device = '/net/reactivated/Fprint/Device/0'
        self.plugin.enroll_waiting_start = True
        self.plugin.enroll_unit = 'enroll-current.service'
        self.plugin.proc = RunningProcess()
        self.plugin.cancelled = False
        self.calls = []

    def response(self, value):
        async def capture(*arguments):
            self.calls.append(arguments)
            return 0, value
        self.plugin._user_capture = capture

    async def test_password_then_readiness_uses_current_device(self):
        self.response('b false\n')
        self.assertEqual((await self.plugin.enroll_progress())['result'], 'identifying')
        self.response('b true\n')
        self.assertEqual((await self.plugin.enroll_progress())['result'], 'ready')
        self.assertEqual(self.calls[-1][-3:], ('/net/reactivated/Fprint/Device/0',
                                               'net.reactivated.Fprint.Device', 'finger-needed'))

    async def test_no_query_before_enroll_client_announces(self):
        self.plugin.enroll_waiting_start = False
        self.response('b true')
        self.assertEqual((await self.plugin.enroll_progress())['result'], 'identifying')
        self.assertFalse(self.calls)

    async def test_failed_device_query_keeps_authentication_state(self):
        async def failed(*arguments):
            raise OSError('service unavailable')
        self.plugin._user_capture = failed
        self.assertEqual((await self.plugin.enroll_progress())['result'], 'identifying')

    async def test_late_response_cannot_restore_cancelled_session(self):
        started = asyncio.Event()
        unblock = asyncio.Event()
        async def slow(*arguments):
            started.set()
            await unblock.wait()
            return 0, 'b true'
        self.plugin._user_capture = slow
        task = asyncio.create_task(self.plugin.enroll_progress())
        await started.wait()
        self.plugin.cancelled = True
        self.plugin.enroll_state = None
        unblock.set()
        self.assertEqual(await task, {'result': 'idle'})

    async def test_late_response_cannot_replace_a_sampling_event(self):
        started = asyncio.Event()
        unblock = asyncio.Event()
        async def slow(*arguments):
            started.set()
            await unblock.wait()
            return 0, 'b true'
        self.plugin._user_capture = slow
        task = asyncio.create_task(self.plugin.enroll_progress())
        await started.wait()
        self.plugin.enroll_state = {'result': 'sampling', 'samples': 1}
        unblock.set()
        self.assertEqual(await task, {'result': 'sampling', 'samples': 1})

    async def test_late_response_cannot_replace_a_new_session(self):
        started = asyncio.Event()
        unblock = asyncio.Event()
        async def slow(*arguments):
            started.set()
            await unblock.wait()
            return 0, 'b true'
        self.plugin._user_capture = slow
        task = asyncio.create_task(self.plugin.enroll_progress())
        await started.wait()
        self.plugin.enroll_unit = 'enroll-next.service'
        self.plugin.enroll_state = {'result': 'identifying', 'samples': 0}
        unblock.set()
        self.assertEqual(await task, {'result': 'identifying', 'samples': 0})


if __name__ == '__main__':
    unittest.main()
