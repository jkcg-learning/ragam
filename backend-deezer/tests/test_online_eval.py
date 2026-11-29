import threading
import unittest

import online_eval


class Session:
    def __init__(self):
        self.lock = threading.Lock()
        self.chat = [
            {'role': 'assistant', 'text': 'earlier'},
            {'role': 'user', 'text': 'rain on a quiet street'},
        ]
        self.profile = {'exclude': ['9'], 'artists': ['Miles Davis'], 'themes': ['rain']}


def result():
    return {'themes': ['rain'], 'tracks': [{
        'id': '9', 'title': 'Street', 'artist': {'name': 'Quartet'},
        'reason': {'text': 'rain on the pavement'},
    }]}


class OnlineEvalTests(unittest.TestCase):
    def test_flag_accepts_only_a_loopback_phoenix(self):
        self.assertFalse(online_eval.enabled({}))
        self.assertFalse(online_eval.enabled({'RAGAM_ONLINE_EVAL': '1', 'PHOENIX_ENDPOINT': 'https://example.test'}))
        self.assertTrue(online_eval.enabled({'RAGAM_ONLINE_EVAL': '1'}))
        self.assertTrue(online_eval.enabled({'RAGAM_ONLINE_EVAL': '1', 'PHOENIX_ENDPOINT': 'http://localhost:6006'}))

    def test_case_uses_the_latest_listener_words(self):
        case = online_eval.case_from(Session(), result(), 'calme')
        self.assertIn('rain on a quiet street', case['input'])
        self.assertNotIn('earlier', case['input'])
        self.assertIn('Street', case['output'])
        self.assertEqual(case['excluded'], ['9'])

    def test_rules_catch_an_excluded_track_and_a_named_theme(self):
        case = online_eval.case_from(Session(), result(), '')
        scores = {item['name']: item for item in online_eval.rule_annotations(case)}
        self.assertEqual(scores['excluded-tracks']['score'], 0.0)
        self.assertEqual(scores['excluded-tracks']['kind'], 'CODE')
        self.assertEqual(scores['theme-mentions']['score'], 1.0)

    def test_submit_does_nothing_until_enabled(self):
        called = []
        online_eval.submit(Session(), result(), '', {}, enabled=False, judge=lambda *_: called.append(1))
        self.assertEqual(called, [])

    def test_run_stores_the_case_and_keeps_rule_scores_when_the_judge_fails(self):
        stored = {}

        def judge(case, connection):
            raise RuntimeError('judge down')

        def store(case, annotations, base_url):
            stored['case'] = case
            stored['annotations'] = annotations
            stored['base_url'] = base_url

        online_eval.run_case(
            online_eval.case_from(Session(), result(), ''),
            {'phoenix': 'http://127.0.0.1:6006'},
            judge=judge, store=store, logger=_Quiet(),
        )
        self.assertIn('rain on a quiet street', stored['case']['input'])
        self.assertEqual(stored['base_url'], 'http://127.0.0.1:6006')
        self.assertEqual(stored['annotations'][0]['name'], 'excluded-tracks')

    def test_judge_request_uses_the_chat_client_header(self):
        request = online_eval._judge_request('https://example.test/chat/completions', 'secret', 'model', 'score this')
        self.assertEqual(request.get_header('User-agent'), 'ragam-chat/1.1')
        self.assertNotIn(b'secret', request.data)

    def test_ollama_judge_stays_on_loopback_and_sends_no_key(self):
        url = online_eval.eval_chat_url('http://127.0.0.1:11434/v1')
        self.assertEqual(url, 'http://127.0.0.1:11434/v1/chat/completions')
        self.assertEqual(online_eval.eval_chat_url('https://api.groq.com/openai/v1'), '')
        self.assertEqual(online_eval.eval_chat_url('http://example.test:11434/v1'), '')
        request = online_eval._judge_request(url, '', 'llama3.2', 'score this')
        self.assertIsNone(request.get_header('Authorization'))
        self.assertTrue(online_eval._judge_ready({'llm_url': url, 'llm_key': '', 'eval_model': 'llama3.2'}))

    def test_store_refuses_a_remote_phoenix(self):
        with self.assertRaises(ValueError):
            online_eval.phoenix_store({'input': 'secret words', 'output': 'tracks'}, [], 'https://example.test')


class _Quiet:
    def warning(self, *_args):
        return None


if __name__ == '__main__':
    unittest.main()
