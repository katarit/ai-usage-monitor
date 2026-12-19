import json
import sys
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

from ai_usage_monitor import cli, codex_online as online
from ai_usage_monitor.models import utc_now
from ai_usage_monitor.providers import CODEX_ONLINE_USAGE_SOURCE, Provider, summarize
from ai_usage_monitor.render import render_text


def response(percent=20, *, weekly_only=False):
    reset = int((utc_now() + timedelta(days=2)).timestamp())
    return {"accountId": "private-account", "rateLimits": {
        "limitId": "codex", "planType": "plus",
        "primary": None if weekly_only else {"usedPercent": percent, "windowDurationMins": 300, "resetsAt": reset},
        "secondary": {"usedPercent": 40, "windowDurationMins": 10080, "resetsAt": reset},
        "credits": {"hasCredits": True, "unlimited": False, "balance": "12.5"},
    }}


# Real stdio framing, notifications, RPC errors and process shutdown are exercised.
SERVER = r'''
import sys,json,time
mode=sys.argv[1]; refreshed=False
for line in sys.stdin:
 d=json.loads(line);method=d['method']
 if method=='initialized':continue
 if mode=='hang':time.sleep(30);continue
 if mode=='eof':sys.exit(0)
 result={}
 if method=='account/read':
  if mode=='auth-account' and not d['params']['refreshToken']:
   print(json.dumps({'id':d['id'],'error':{'code':-1,'message':'401 expired'}}),flush=True);continue
  refreshed=refreshed or d['params']['refreshToken'];result={'account':{'type':'chatgpt'}}
 elif method=='account/rateLimits/read':
  if mode=='auth' and not refreshed:
   print(json.dumps({'id':d['id'],'error':{'code':-1,'message':'Failed to read rate limits: HTTP 401 secret-token private@example.test'}}),flush=True);continue
  if mode in ('429','500'):
   print(json.dumps({'id':d['id'],'error':{'code':-1,'message':'Failed to read rate limits: HTTP '+mode+' private@example.test'}}),flush=True);continue
  result={'rateLimits':{'limitId':'codex','planType':'plus','primary':{'usedPercent':22,'windowDurationMins':300,'resetsAt':4102444800},'secondary':None}}
 elif method!='initialize':sys.exit(2)
 print(json.dumps({'method':'account/updated','params':{'ignored':True}}),flush=True)
 print(json.dumps({'id':d['id'],'result':result}),flush=True)
'''


class CodexOnlineTests(unittest.TestCase):
    def test_protocol_auth_recovery_without_turn_or_token_exposure(self):
        with tempfile.TemporaryDirectory() as tmp:
            cls = online.AccountClient
            with patch.object(online, 'AccountClient', side_effect=lambda h: cls(h, command=[sys.executable, '-u', '-c', SERVER, 'auth'])):
                value, refreshed = online.fetch_account_usage(Path(tmp))
            self.assertTrue(refreshed)
            self.assertEqual(value['primary']['used_percent'], 22)
            self.assertNotIn('secret-token', json.dumps(value))

    def test_account_read_auth_error_also_refreshes(self):
        cls = online.AccountClient
        with tempfile.TemporaryDirectory() as tmp, patch.object(online, 'AccountClient', side_effect=lambda h: cls(h, command=[sys.executable, '-u', '-c', SERVER, 'auth-account'])):
            value, refreshed = online.fetch_account_usage(Path(tmp))
        self.assertTrue(refreshed)
        self.assertEqual(value['primary']['used_percent'], 22)

    def test_malformed_cache_does_not_stop_collection(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            online.write_cache(home / '.ai-usage-monitor' / online.CACHE_NAME, {'history': [{'fetched_at': 42}], 'retry_at': [], 'auth_refreshed_at': 12, 'failures': 'bad'})
            with patch.object(online, 'fetch_account_usage', side_effect=online.AccountReadError('rate limited')):
                self.assertEqual(online.load_codex_online_usage(home).error, 'rate limited')

    def test_protocol_timeout_and_eof_cleanup(self):
        for mode in ('hang', 'eof'):
            with tempfile.TemporaryDirectory() as tmp:
                client = online.AccountClient(Path(tmp), command=[sys.executable, '-u', '-c', SERVER, mode], timeout=.2)
                with self.assertRaises(online.AccountReadError):
                    with client:
                        pass
                self.assertIsNotNone(client.process.poll())
                self.assertFalse(client.reader.is_alive())

    def test_protocol_redacts_errors_and_rejects_turns(self):
        with tempfile.TemporaryDirectory() as tmp:
            with online.AccountClient(Path(tmp), command=[sys.executable, '-u', '-c', SERVER, '429']) as client:
                with self.assertRaisesRegex(online.AccountReadError, '^rate limited$'):
                    client.call('account/rateLimits/read')
                with self.assertRaises(ValueError):
                    client.call('turn/start')

    def test_rate_limits_context_is_not_a_throttle_signal(self):
        with tempfile.TemporaryDirectory() as tmp:
            with online.AccountClient(Path(tmp), command=[sys.executable, '-u', '-c', SERVER, '500']) as client:
                with self.assertRaisesRegex(online.AccountReadError, '^account request failed$'):
                    client.call('account/rateLimits/read')

    def test_multi_bucket_and_weekly_only(self):
        raw = response(weekly_only=True)
        raw['rateLimitsByLimitId'] = {'codex': raw['rateLimits'], 'other': response()['rateLimits']}
        clean = online.sanitize_response(raw)
        snap = online.snapshot({'fetched_at': utc_now().isoformat(), 'response': clean})
        self.assertEqual([w.name for w in snap.windows], ['week'])
        self.assertNotIn('private-account', json.dumps(clean))
        self.assertEqual(clean['credit_balance'], '12.5')
        raw['rateLimits']['limitId'] = 'other'
        with self.assertRaises(online.AccountReadError):
            online.sanitize_response(raw)

    def test_invalid_windows_fail_closed(self):
        for key, value in [('usedPercent', float('nan')), ('usedPercent', True), ('windowDurationMins', 15), ('resetsAt', 'bad')]:
            raw = response(); raw['rateLimits']['primary'][key] = value
            with self.assertRaises(online.AccountReadError):
                online.sanitize_response(raw)

    def test_quota_updates_with_no_local_sessions_and_cache_ttl(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            with patch.object(online, 'fetch_account_usage', return_value=(online.sanitize_response(response(20)), True)) as fetch:
                first = online.load_codex_online_usage(home)
                second = online.load_codex_online_usage(home)
                self.assertEqual(fetch.call_count, 1)
                self.assertEqual(first.snapshots[-1].timestamp, second.snapshots[-1].timestamp)
            future = utc_now() + timedelta(seconds=61)
            with patch.object(online, 'utc_now', return_value=future), patch.object(online, 'fetch_account_usage', return_value=(online.sanitize_response(response(27)), False)) as fetch:
                newer = online.load_codex_online_usage(home)
                fetch.assert_called_once_with(home, refresh_auth=False)
            self.assertEqual(newer.snapshots[-1].windows[0].used_percent, 27)
            events, files, notes, local = Provider('Codex', [home / 'sessions']).collect()
            summary = summarize('Codex', events, files, None, notes, local + newer.snapshots)
            self.assertEqual(summary.events, 0)
            self.assertEqual(summary.rate_limits[0].used_percent, 27)
            self.assertEqual(summary.limit_source, CODEX_ONLINE_USAGE_SOURCE)

    def test_failure_keeps_success_time_and_backoff_survives_restart(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            with patch.object(online, 'fetch_account_usage', return_value=(online.sanitize_response(response()), True)):
                first = online.load_codex_online_usage(home)
            future = utc_now() + timedelta(seconds=61)
            with patch.object(online, 'utc_now', return_value=future), patch.object(online, 'fetch_account_usage', side_effect=online.AccountReadError('rate limited')) as fetch:
                failed = online.load_codex_online_usage(home)
                online.load_codex_online_usage(home)
                self.assertEqual(fetch.call_count, 1)
            self.assertEqual(failed.snapshots[-1].timestamp, first.snapshots[-1].timestamp)
            self.assertEqual(failed.error, 'rate limited')
            cache = online.read_cache(home / '.ai-usage-monitor' / online.CACHE_NAME)
            self.assertGreater(online.parse_timestamp(cache['retry_at']), future)

    def test_initial_failure_backs_off_and_then_recovers(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            with patch.object(online, 'fetch_account_usage', side_effect=online.AccountReadError('authentication failed')) as fetch:
                self.assertEqual(online.load_codex_online_usage(home).snapshots, [])
                online.load_codex_online_usage(home)
                self.assertEqual(fetch.call_count, 1)
            with patch.object(online, 'utc_now', return_value=utc_now() + timedelta(minutes=2)), patch.object(online, 'fetch_account_usage', return_value=(online.sanitize_response(response()), True)):
                self.assertIsNone(online.load_codex_online_usage(home).error)

    def test_periodic_auth_refresh_and_history_bound(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp); now = utc_now()
            old = (now - timedelta(hours=7)).isoformat()
            path = home / '.ai-usage-monitor' / online.CACHE_NAME
            online.write_cache(path, {'auth_refreshed_at': old, 'history': [{'fetched_at': old, 'response': online.sanitize_response(response())}] * 250})
            with patch.object(online, 'fetch_account_usage', return_value=(online.sanitize_response(response()), True)) as fetch:
                online.load_codex_online_usage(home)
                fetch.assert_called_once_with(home, refresh_auth=True)
            self.assertEqual(len(online.read_cache(path)['history']), online.HISTORY_KEEP)

    def test_cli_wiring_priority_and_error_render(self):
        now = utc_now()
        snap = online.snapshot({'fetched_at': now.isoformat(), 'response': online.sanitize_response(response(33))})
        result = online.CodexOnlineUsage([snap], [], 'authentication failed', '12.5')
        local = online.snapshot({'fetched_at': (now + timedelta(seconds=20)).isoformat(), 'response': online.sanitize_response(response(1))})
        local.source = 'local-session'
        args = cli.parse_args(['--codex-online-usage', '--codex-online-ttl', '120'])
        with patch.object(cli, 'load_codex_online_usage', return_value=result) as fetch, patch.object(cli, 'default_codex_provider') as codex, patch.object(cli, 'default_claude_provider') as claude:
            codex.return_value.collect.return_value = ([], 0, [], [local])
            claude.return_value.collect.return_value = ([], 0, [], [])
            summary = cli.collect_summaries(args)[1]
            self.assertEqual(fetch.call_args.kwargs['ttl_seconds'], 120)
        self.assertEqual(summary.rate_limits[0].used_percent, 33)
        self.assertIsNone(summary.rate_limits[0].projected_used_percent)
        rendered = render_text([summary])
        self.assertIn('UPDATE FAILED', rendered)
        self.assertIn('12.5 balance', rendered)


if __name__ == '__main__':
    unittest.main()
