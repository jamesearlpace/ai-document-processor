from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit
import pytest
from reviewClient import ReviewClient, open_cases


def test_open_count_follows_every_page_and_deduplicates_transitions(monkeypatch):
    monkeypatch.delenv('REVIEW_ACCESS_TOKEN', raising=False)
    calls = []
    def request(method, url, **kwargs):
        query = parse_qs(urlsplit(url).query)
        calls.append(query)
        status = query['status'][0]
        if status == 'awaiting_review':
            body = {'items': [{'id': 'one', 'status': status}], 'next_cursor': 'next'} if 'cursor' not in query else {
                'items': [{'id': 'two', 'status': status}], 'next_cursor': None}
        elif status == 'processing':
            body = {'items': [{'id': 'one', 'status': status}], 'next_cursor': None}
        else:
            body = {'items': [], 'next_cursor': None}
        return SimpleNamespace(status_code=200, json=lambda: body)
    client = ReviewClient('https://example.invalid/api', key='synthetic', session=SimpleNamespace(request=request))
    assert open_cases(client)['count'] == 2
    assert len(calls) == 4


def test_repeated_cursor_cannot_loop_forever(monkeypatch):
    monkeypatch.delenv('REVIEW_ACCESS_TOKEN', raising=False)
    session = SimpleNamespace(request=lambda *args, **kwargs: SimpleNamespace(status_code=200,
        json=lambda: {'items': [], 'next_cursor': 'same'}))
    client = ReviewClient('https://example.invalid/api', key='synthetic', session=session)
    with pytest.raises(RuntimeError, match='repeated'):
        list(client.records('awaiting_review'))
