import asyncio
import importlib
import json
import sys
from types import ModuleType, SimpleNamespace
import azure.functions as func
import pytest


@pytest.fixture
def api(monkeypatch):
    blobs = ModuleType('pipelineUtils.blob_functions')
    blobs.blob_service_client = object()
    monkeypatch.setitem(sys.modules, 'pipelineUtils.blob_functions', blobs)
    monkeypatch.delitem(sys.modules, 'review_api', raising=False)
    module = importlib.import_module('review_api')
    return module


def request(action='decision', body=None, params=None, headers=None):
    return func.HttpRequest(method='POST', url='https://example.invalid/api/reviews/case/' + action,
        route_params={'id': 'case', 'action': action}, params=params or {}, headers=headers or {},
        body=json.dumps(body if body is not None else {'decision': 'approve', 'actor': 'one'}).encode())


class Client:
    def __init__(self, record):
        self.record, self.events = record, []
        self.status_options = []

    async def get_status(self, identifier, **kwargs):
        self.status_options.append(kwargs)
        return SimpleNamespace(runtime_status=SimpleNamespace(name='Running'), input={'review': {'enabled': True}})

    async def raise_event(self, identifier, name, payload):
        self.events.append((name, payload))
        self.record['history'].append({'command_id': payload['command_id']})
        self.record['status'] = 'cancelled' if name == 'ReviewCancel' else 'processing'


def test_sequential_duplicate_decision_returns_409(api, monkeypatch):
    record = {'id': 'case', 'status': 'awaiting_review', 'revision': 1, 'history': [], 'approvals': []}
    monkeypatch.setattr(api.review_store, 'read_record', lambda identifier: record)
    client = Client(record)
    # Exercise the endpoint body with a fake rich client. The Functions binding
    # wrapper constructs that client from its JSON trigger input in Azure.
    endpoint = api.command.build().get_user_function().__wrapped__
    assert asyncio.run(endpoint(request(), client)).status_code == 202
    assert asyncio.run(endpoint(request(), client)).status_code == 409
    assert len(client.events) == 1


def test_cancel_then_approve_is_refused(api, monkeypatch):
    record = {'id': 'case', 'status': 'awaiting_review', 'revision': 1, 'history': []}
    monkeypatch.setattr(api.review_store, 'read_record', lambda identifier: record)
    client = Client(record)
    endpoint = api.command.build().get_user_function().__wrapped__
    assert asyncio.run(endpoint(request('cancel', {'actor': 'operator'}), client)).status_code == 202
    assert asyncio.run(endpoint(request(), client)).status_code == 409
    assert [name for name, _ in client.events] == ['ReviewCancel']


def test_cancel_before_first_review_record_reads_the_instance_snapshot(api, monkeypatch):
    record = {'id': 'case', 'status': 'processing', 'revision': 0, 'history': []}
    client = Client(record)
    monkeypatch.setattr(api.review_store, 'read_record', lambda identifier: record if client.events else None)
    endpoint = api.command.build().get_user_function().__wrapped__
    assert asyncio.run(endpoint(request('cancel', {'actor': 'operator'}), client)).status_code == 202
    assert client.status_options == [{'show_input': True}]
    assert client.record['status'] == 'cancelled'


def test_invalid_model_json_requires_correction(api, monkeypatch):
    record = {'id': 'case', 'status': 'awaiting_review', 'revision': 1, 'history': [],
              'reasons': [{'reason': 'invalid_json'}]}
    monkeypatch.setattr(api.review_store, 'read_record', lambda identifier: record)
    client = Client(record)
    assert asyncio.run(api.command.build().get_user_function().__wrapped__(request(), client)).status_code == 400
    assert client.events == []


def test_document_uses_only_record_path(api, monkeypatch):
    record = {'id': 'case', 'container': 'bronze', 'document_name': 'safe/file.pdf', 'source_etag': 'original'}
    monkeypatch.setattr(api.review_store, 'read_record', lambda identifier: record)
    paths, conditions = [], []
    blob = SimpleNamespace(get_blob_properties=lambda: SimpleNamespace(size=3, etag='current',
        content_settings=SimpleNamespace(content_type='application/pdf')),
        download_blob=lambda **kwargs: (conditions.append(kwargs) or SimpleNamespace(readall=lambda: b'PDF')))
    service = SimpleNamespace(get_blob_client=lambda container, path: (paths.append((container, path)) or blob))
    monkeypatch.setattr(api, 'blob_service_client', service)
    result = asyncio.run(api.get_document.build().get_user_function()(request(params={'path': 'private/key', 'container': 'other'})))
    assert result.get_body() == b'PDF'
    assert paths == [('bronze', 'safe/file.pdf')]
    assert conditions[0]['etag'] == 'original'


def test_list_carries_cursor_to_store(api, monkeypatch):
    calls = []
    monkeypatch.setattr(api.review_store, 'list_records', lambda *args: (calls.append(args) or {'items': [], 'next_cursor': 'next'}))
    result = asyncio.run(api.list_reviews.build().get_user_function()(request(params={'limit': '17', 'cursor': 'current'})))
    assert calls == [('awaiting_review', 17, 'current')]
    assert json.loads(result.get_body())['next_cursor'] == 'next'


def test_release_after_lost_acknowledgement_still_has_one_blob(monkeypatch):
    blobs = ModuleType('pipelineUtils.blob_functions')
    blobs.blob_service_client = object()
    monkeypatch.setitem(sys.modules, 'pipelineUtils.blob_functions', blobs)
    monkeypatch.delitem(sys.modules, 'activities.releaseReview', raising=False)
    module = importlib.import_module('activities.releaseReview')
    written, attempts = {}, []
    def get_blob(container, path):
        def upload(body, **kwargs):
            assert kwargs['overwrite']
            written[(container, path)] = (body, kwargs['metadata'])
            attempts.append(path)
            if len(attempts) == 1:
                raise RuntimeError('Acknowledgement was lost after the write')
        return SimpleNamespace(upload_blob=upload)
    payload = {'container': 'gold', 'path': 'a/file.pdf-output.json', 'output': {'total': 3},
               'case_id': 'case', 'released_by': 'person', 'rules_version': 'v1', 'released_at': '2026-01-01T00:00:00Z'}
    service = SimpleNamespace(get_blob_client=get_blob)
    with pytest.raises(RuntimeError, match='Acknowledgement'):
        module.release(payload, service)
    module.release(payload, service)
    assert len(written) == 1
    assert json.loads(written[('gold', payload['path'])][0]) == {'total': 3}


def test_entra_command_ignores_the_body_actor(api, monkeypatch):
    import base64
    monkeypatch.setenv('REVIEW_AUTH_MODE', 'entra')
    monkeypatch.setenv('AZURE_TENANT_ID', 'test-tenant')
    principal = {'auth_typ': 'aad', 'claims': [{'typ': 'oid', 'val': 'signed-object-id'},
        {'typ': 'tid', 'val': 'test-tenant'}, {'typ': 'roles', 'val': 'Review.Approver'}]}
    headers = {'x-ms-client-principal': base64.b64encode(json.dumps(principal).encode()).decode()}
    record = {'id': 'case', 'status': 'awaiting_review', 'revision': 1, 'history': [], 'approvals': []}
    monkeypatch.setattr(api.review_store, 'read_record', lambda identifier: record)
    client = Client(record)
    result = asyncio.run(api.command.build().get_user_function().__wrapped__(
        request(body={'decision': 'approve', 'actor': 'forged-name'}, headers=headers), client))
    assert result.status_code == 202
    assert client.events[0][1]['actor'] == 'signed-object-id'


def test_optional_page_on_and_off(api, monkeypatch):
    enabled = False
    monkeypatch.setattr(api, 'Configuration', lambda: SimpleNamespace(read_env_boolean=lambda key: enabled))
    endpoint = api.review_page.build().get_user_function()
    assert asyncio.run(endpoint(request())).status_code == 404
    enabled = True
    result = asyncio.run(endpoint(request()))
    assert result.status_code == 200 and b'<html' in result.get_body()
