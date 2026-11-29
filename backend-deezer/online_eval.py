"""Online scores for one recommendation turn.

Off unless ``RAGAM_ONLINE_EVAL=1``. The case is sent only to a Phoenix server
on ``127.0.0.1:6006`` or ``localhost:6006``. DeepEval grades task adherence and
task coherence. Request traces stay free of listener words.
"""
import json
import logging
import os
import threading
import time
import uuid
from datetime import datetime, timezone
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

_LOCAL_PHOENIX = {'http://127.0.0.1:6006', 'http://localhost:6006'}
_PROJECT = 'ragam-recommendations'
_log = logging.getLogger('ragam.online_eval')
_same_model_warned = False

# DeepEval phones home unless this is set before it is imported.
os.environ.setdefault('DEEPEVAL_TELEMETRY_OPT_OUT', '1')


def phoenix_base(value):
    """Return a loopback Phoenix origin, or '' when the value points anywhere else."""
    base = (value or 'http://127.0.0.1:6006').strip().rstrip('/')
    return base if base in _LOCAL_PHOENIX else ''


def eval_chat_url(value):
    """OpenAI-compatible chat URL for a loopback Ollama. Anything else is rejected."""
    raw = (value or '').strip()
    if not raw:
        return ''
    if not raw.endswith('/chat/completions'):
        raw = raw.rstrip('/') + '/chat/completions'
    parts = urlsplit(raw)
    if (parts.scheme != 'http' or parts.hostname not in ('127.0.0.1', 'localhost')
            or parts.username or parts.password or parts.fragment or parts.port != 11434):
        return ''
    return raw


def enabled(settings):
    """True only for an explicit flag and a loopback Phoenix URL."""
    return settings.get('RAGAM_ONLINE_EVAL', '').strip() == '1' and bool(phoenix_base(settings.get('PHOENIX_ENDPOINT')))


def case_from(session, result, mood=''):
    """Snapshot the listener words, the task, and the tracks the judge will see."""
    text = ''
    excluded = []
    artists = []
    if session is not None:
        with session.lock:
            for item in reversed(getattr(session, 'chat', None) or []):
                if item.get('role') == 'user' and item.get('text'):
                    text = str(item['text'])[:2000]
                    break
            profile = getattr(session, 'profile', None) or {}
            excluded = [str(item) for item in (profile.get('exclude') or []) if str(item)][:50]
            artists = _names(profile.get('artists'))
    if not isinstance(mood, str):
        mood = ''
    themes = [str(theme) for theme in (result.get('themes') or [])][:12]
    tracks = _tracks(result)
    task = '\n'.join([
        f'Listener words: {text or "(none)"}',
        f'Requested themes: {", ".join(themes) or "(none)"}',
        f'Mood: {mood.strip() or "(none)"}',
        f'Artists: {", ".join(artists) or "(none)"}',
        f'Excluded track ids: {", ".join(excluded) or "(none)"}',
    ])
    lines = [
        f"{index}. {track['title']} — {track['artist']} (id {track['id']}). Reason: {track['reason']}"
        for index, track in enumerate(tracks, 1)
    ]
    return {
        'input': task,
        'output': '\n'.join(lines) or '(no tracks)',
        'themes': themes,
        'excluded': excluded,
        'tracks': tracks,
    }


def rule_annotations(case):
    """Code scores that sit beside the judge: excluded ids, and themes named in a reason."""
    chosen = {track['id'] for track in case['tracks']}
    leaked = sorted(chosen & set(case['excluded']))
    reasons = ' '.join(track['reason'] for track in case['tracks']).lower()
    themes = [theme for theme in case['themes'] if theme.strip()]
    mentioned = [theme for theme in themes if theme.lower() in reasons]
    theme_score = (len(mentioned) / len(themes)) if themes else 1.0
    return [
        {
            'name': 'excluded-tracks',
            'kind': 'CODE',
            'score': 0.0 if leaked else 1.0,
            'explanation': 'excluded ids still recommended: ' + ', '.join(leaked) if leaked else 'no excluded track was recommended',
        },
        {
            'name': 'theme-mentions',
            'kind': 'CODE',
            'score': round(theme_score, 3),
            'explanation': f'{len(mentioned)} of {len(themes)} themes appear in a reason',
        },
    ]


def submit(session, result, mood, connection, *, enabled, judge=None, store=None, logger=None):
    """Score after the response. ``enabled`` is false for tests and for a non-local Phoenix URL."""
    if not enabled:
        return
    case = case_from(session, result, mood)
    threading.Thread(
        target=run_case,
        args=(case, connection),
        kwargs={'judge': judge, 'store': store, 'logger': logger},
        daemon=True,
        name='ragam-online-eval',
    ).start()


def run_case(case, connection, *, judge=None, store=None, logger=None):
    """Judge one case, then store it. A judge failure still stores the rule scores."""
    logger = logger or _log
    judged = []
    if judge is not None or _judge_ready(connection):
        try:
            judged = (judge or _deepeval_judge)(case, connection)
        except Exception as exc:
            code = getattr(exc, 'code', None)
            logger.warning('online recommendation eval failed: %s%s', type(exc).__name__, f' {code}' if code else '')
    annotations = judged + rule_annotations(case)
    try:
        (store or phoenix_store)(case, annotations, connection.get('phoenix'))
    except Exception as exc:
        logger.warning('online recommendation eval store failed: %s', type(exc).__name__)


def phoenix_store(case, annotations, base_url):
    """Write the case and its scores to the local Phoenix project."""
    base = phoenix_base(base_url)
    if not base:
        raise ValueError('phoenix host')
    # Imported here: the client requires Python 3.11 and is unused when eval is off.
    from httpx import HTTPStatusError
    from phoenix.client import Client

    span_id = uuid.uuid4().hex[:16]
    now = datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.%fZ')
    client = Client(base_url=base)
    client.spans.log_spans(project_identifier=_PROJECT, spans=[{
        'name': 'recommendation',
        'context': {'trace_id': uuid.uuid4().hex, 'span_id': span_id},
        'span_kind': 'CHAIN',
        'start_time': now,
        'end_time': now,
        'status_code': 'OK',
        'attributes': {
            'input.value': case['input'],
            'output.value': case['output'],
            'openinference.span.kind': 'CHAIN',
        },
    }])
    # The span is queued. Annotations 404 until the row exists, and a repeat updates the same score.
    last_error = None
    for _attempt in range(20):
        try:
            for item in annotations:
                client.spans.add_span_annotation(
                    span_id=span_id,
                    annotation_name=item['name'],
                    annotator_kind=item['kind'],
                    score=item['score'],
                    explanation=item['explanation'][:1000],
                    sync=True,
                )
            return
        except HTTPStatusError as exc:
            if exc.response.status_code != 404:
                raise
            last_error = exc
            time.sleep(0.25)
    if last_error is not None:
        raise last_error


def warn_if_same_model(chat_model, eval_model, logger):
    """One warning when the judge model is the chat model. Same-model grades agree too often."""
    global _same_model_warned
    if _same_model_warned or not chat_model or chat_model != eval_model:
        return
    _same_model_warned = True
    logger.warning('online eval is using the same model as chat')


def _judge_ready(connection):
    """A local Ollama judge needs no key. A remote judge needs the chat key."""
    if not connection.get('llm_url') or not connection.get('eval_model'):
        return False
    if connection.get('llm_key'):
        return True
    return bool(eval_chat_url(connection.get('llm_url')))


def _judge_request(url, key, model, prompt):
    """Chat completion for the judge. The client header is the one Groq accepts."""
    body = json.dumps({
        'model': model,
        'temperature': 0,
        'messages': [{'role': 'user', 'content': prompt if isinstance(prompt, str) else str(prompt)}],
    }).encode()
    headers = {
        'Content-Type': 'application/json',
        'Accept': 'application/json',
        'User-Agent': 'ragam-chat/1.1',
    }
    if key:
        headers['Authorization'] = 'Bearer ' + key
    return Request(url, data=body, method='POST', headers=headers)


def _names(value):
    if not isinstance(value, list):
        return []
    return [item.strip() for item in value if isinstance(item, str) and item.strip()][:12]


def _tracks(result):
    rows = []
    for view in (result.get('tracks') or [])[:20]:
        if not isinstance(view, dict):
            continue
        artist = view.get('artist') if isinstance(view.get('artist'), dict) else {}
        reason = view.get('reason') if isinstance(view.get('reason'), dict) else {}
        rows.append({
            'id': str(view.get('id') or ''),
            'title': str(view.get('title') or ''),
            'artist': str(artist.get('name') or ''),
            'reason': str(reason.get('text') or '')[:500],
        })
    return rows


def _deepeval_judge(case, connection):
    """DeepEval GEval for task adherence and task coherence, via the OpenAI-compatible endpoint."""
    # Imported here: DeepEval is large, optional, and must not load for the test suite.
    from deepeval.metrics import GEval
    from deepeval.models.base_model import DeepEvalBaseLLM
    from deepeval.test_case import LLMTestCase, SingleTurnParams

    class ChatJudge(DeepEvalBaseLLM):
        def __init__(self):
            self._url = connection['llm_url']
            self._key = connection['llm_key']
            self._model_name = connection['eval_model']
            super().__init__(self._model_name)

        def load_model(self):
            return self

        def generate(self, prompt, schema=None):
            last_error = None
            for attempt in range(4):
                outbound = _judge_request(self._url, self._key, self._model_name, prompt)
                try:
                    with urlopen(outbound, timeout=90) as response:
                        payload = json.loads(response.read(1_000_000))
                    return payload['choices'][0]['message']['content']
                except HTTPError as exc:
                    exc.close()
                    if exc.code != 429 or attempt == 3:
                        raise
                    last_error = exc
                    time.sleep(12 * (attempt + 1))
            raise last_error

        async def a_generate(self, prompt, schema=None):
            return self.generate(prompt, schema=schema)

        def get_model_name(self):
            return self._model_name

    judge = ChatJudge()
    test_case = LLMTestCase(input=case['input'], actual_output=case['output'])
    rubrics = (
        ('task-adherence', 'Does each track and its reason follow the listener words, themes, mood, artists, and exclusions?',
         ['Check each track against the listener words and the requested themes.',
          'Penalize a track that ignores the request or uses an excluded id.',
          'Give a high score only when the set answers the request.']),
        ('task-coherence', 'Do the reasons agree with the tracks and with each other as one answer?',
         ['Check that each reason could belong to its title and artist.',
          'Penalize reasons that contradict the mood or each other.',
          'Give a high score when the list reads as one answer.']),
    )
    scores = []
    for name, criteria, steps in rubrics:
        metric = GEval(
            name=name,
            criteria=criteria,
            evaluation_steps=steps,
            evaluation_params=[SingleTurnParams.INPUT, SingleTurnParams.ACTUAL_OUTPUT],
            model=judge,
            async_mode=False,
            threshold=0.5,
        )
        metric.measure(test_case)
        scores.append({
            'name': name,
            'kind': 'LLM',
            'score': float(metric.score or 0),
            'explanation': str(metric.reason or '')[:1000],
        })
    return scores
