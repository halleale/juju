"""The worker's reported interval must match its actual loop configuration."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import os
from unittest import TestCase
from unittest.mock import patch

from backend.worker import main


class WorkerCadenceTests(TestCase):
    def test_standalone_rejects_single_run_or_invalid_interval_before_database(self):
        for args in (['--once'], ['--interval','0'], ['--interval','29'], ['--interval','3601']):
            with self.subTest(args=args), patch.dict(os.environ, {'JUJU_RUNTIME_ROLE':'worker'}, clear=True), \
                    patch('backend.worker.open_store') as factory, redirect_stderr(StringIO()):
                with self.assertRaises(SystemExit) as err:
                    main(args)
                self.assertEqual(err.exception.code,2)
                factory.assert_not_called()

    def test_standalone_web_cannot_run_worker(self):
        with patch.dict(os.environ, {'JUJU_RUNTIME_ROLE':'web'}, clear=True), \
                patch('backend.worker.open_store') as factory, redirect_stderr(StringIO()):
            with self.assertRaises(SystemExit):
                main([])
            factory.assert_not_called()

    def test_standalone_default_and_cli_override_match_actual_sleep_and_receipt(self):
        for env, args, cadence in [({'JUJU_RUNTIME_ROLE':'worker'}, [], 300),
                ({'JUJU_RUNTIME_ROLE':'worker','JUJU_WORKER_INTERVAL':'300'}, ['--interval','60'], 60)]:
            with self.subTest(cadence=cadence), patch.dict(os.environ,env,clear=True), \
                    patch('backend.runtime_preflight.validate_environment',return_value='worker'), \
                    patch('backend.worker.open_store'), patch('backend.worker.Providers'), \
                    patch('backend.worker.cycle',return_value={'status':'ok'}) as cycle, \
                    patch('backend.worker.time.sleep',side_effect=KeyboardInterrupt) as sleep, \
                    redirect_stdout(StringIO()):
                with self.assertRaises(KeyboardInterrupt):
                    main(args)
                self.assertEqual(cycle.call_args.kwargs['interval_seconds'],cadence)
                sleep.assert_called_once_with(cadence)

    def test_local_one_shot_is_explicitly_reported_as_zero_interval(self):
        with patch.dict(os.environ,{},clear=True), patch('backend.worker.open_store'), \
                patch('backend.worker.Providers'), patch('backend.worker.cycle',return_value={'status':'ok'}) as cycle, \
                patch('backend.worker.time.sleep') as sleep, redirect_stdout(StringIO()):
            main(['--once'])
            self.assertEqual(cycle.call_args.kwargs['interval_seconds'],0)
            sleep.assert_not_called()

    def test_explicit_cron_reports_actual_schedule_and_exits(self):
        env = {'JUJU_RUNTIME_ROLE':'worker','JUJU_WORKER_EXECUTION':'cron','JUJU_WORKER_INTERVAL':'1800'}
        with patch.dict(os.environ,env,clear=True), patch('backend.runtime_preflight.validate_environment'), \
                patch('backend.worker.open_store'),patch('backend.worker.Providers'), \
                patch('backend.worker.cycle',return_value={'status':'ok'}) as cycle, \
                patch('backend.worker.time.sleep') as sleep, redirect_stdout(StringIO()):
            main(['--once'])
            self.assertEqual(cycle.call_args.kwargs['interval_seconds'],1800)
            self.assertEqual(cycle.call_args.kwargs['execution_mode'],'cron')
            sleep.assert_not_called()
        with patch.dict(os.environ,env,clear=True), patch('backend.worker.open_store') as factory, redirect_stderr(StringIO()):
            with self.assertRaises(SystemExit):
                main([])
            factory.assert_not_called()
