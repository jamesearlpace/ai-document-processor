import json
from types import SimpleNamespace
import pytest
from deployHooks import Commands, deploy, provision
from exportReviewedCases import export
from reviewTestSupport import coverage
from reviewLoadTest import validate_rules


class HookCommands:
    def __init__(self, existing=True, succeeded=True):
        self.calls = []
        self.existing, self.succeeded = existing, succeeded

    def run(self, words, secret=False):
        self.calls.append((words, secret))
        if words[:2] == ['git', 'rev-parse']:
            return 'a' * 40
        if words[0] == 'git':
            return ''
        assert '--subscription' in words
        if words[1:4] == ['functionapp', 'config', 'appsettings']:
            return json.dumps('a' * 40) if words[4] == 'list' else '{}'
        if words[1:5] == ['eventgrid', 'system-topic', 'event-subscription', 'list']:
            return json.dumps([{'name': 'bronze-blob-trigger', 'provisioningState':
                               'Succeeded' if self.succeeded else 'Failed'}] if self.existing else [])
        if words[1:4] == ['functionapp', 'keys', 'list']:
            assert secret
            return json.dumps('synthetic-secret')
        if words[1:4] == ['storage', 'blob', 'exists']:
            return json.dumps({'exists': True})
        if words[1:5] == ['eventgrid', 'system-topic', 'event-subscription', 'create']:
            assert secret
        return '{}'


VALUES = {'AZURE_SUBSCRIPTION_ID': 'synthetic-subscription', 'PROCESSING_FUNCTION_APP_NAME': 'synthetic-app',
          'AZURE_RESOURCE_GROUP': 'synthetic-group', 'BRONZE_SYSTEM_TOPIC_NAME': 'synthetic-topic',
          'AZURE_STORAGE_ACCOUNT': 'syntheticstorage', 'EVAL_ON_DEPLOY': 'true'}


@pytest.mark.parametrize('exit_code', [0, 1, 2])
@pytest.mark.parametrize('existing', [True, False])
def test_each_deploy_runs_eval_and_preserves_its_exit_status(existing, exit_code):
    command = HookCommands(existing=existing)
    calls = []
    assert deploy(command, VALUES, lambda values: calls.append(values) or exit_code) == exit_code
    assert calls == [VALUES]
    assert sum('create' in words for words, _ in command.calls) == (0 if existing else 1)


def test_failed_existing_subscription_stops_without_recreating_or_evaluating():
    command = HookCommands(succeeded=False)
    with pytest.raises(RuntimeError, match='reconcile'):
        deploy(command, VALUES, lambda _: pytest.fail('must not evaluate'))
    assert not any('create' in words for words, _ in command.calls)


def test_provision_preserves_existing_prompts():
    command = HookCommands()
    assert provision(command, VALUES) == 0
    assert not any('upload' in words for words, _ in command.calls)


def test_secret_subprocess_timeout_does_not_print_arguments(monkeypatch):
    import subprocess
    def timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired(['az', '--endpoint', 'https://synthetic.invalid/?code=SECRET'], 1)
    monkeypatch.setattr(subprocess, 'run', timeout)
    with pytest.raises(TimeoutError) as error:
        Commands(10).run(['az', '--endpoint', 'https://synthetic.invalid/?code=SECRET'], secret=True)
    assert 'SECRET' not in str(error.value)


def test_load_coverage_reports_missing_and_duplicate_documents():
    records = [{'id': 'one', 'document_name': 'a'}, {'id': 'two', 'document_name': 'a'}]
    assert coverage(records, ['a', 'b']) == {'missing': ['b'], 'duplicates': {'a': ['one', 'two']}, 'case_count': 2}
    with pytest.raises(ValueError, match='always'):
        validate_rules({'mode': 'rules'})
    with pytest.raises(ValueError, match='one approval'):
        validate_rules({'mode': 'always', 'approvals_required': 2})
    validate_rules({'mode': 'always', 'approvals_required': 1, 'timeout_hours': 2})


def test_export_writes_only_person_approved_pairs_and_reports_changed_sources(tmp_path):
    records = [
        {'id': 'one', 'released_by': 'person', 'approvals': [{}], 'document_name': 'a.pdf',
         'gold_container': 'gold', 'gold_path': 'a-output.json'},
        {'id': 'two', 'released_by': 'rule'},
        {'id': 'three', 'released_by': 'person', 'approvals': [{}], 'document_name': 'b.pdf'},
    ]
    api = SimpleNamespace(records=lambda _: iter(records), request=lambda method, path:
        SimpleNamespace(status_code=409 if 'three' in path else 200, content=b'synthetic-pdf'))
    storage = SimpleNamespace(get_blob_client=lambda *args: SimpleNamespace(download_blob=lambda:
        SimpleNamespace(readall=lambda: b'{"total": 12}')))
    assert export(api, storage, tmp_path) == 2
    assert json.loads((tmp_path / 'one.expected.json').read_text()) == {'total': 12}
    assert (tmp_path / 'one.pdf').read_bytes() == b'synthetic-pdf'
    assert not (tmp_path / 'two.expected.json').exists()
    assert not (tmp_path / 'three.pdf').exists()
    assert json.loads((tmp_path / 'export-report.json').read_text())['failed'][0]['case_id'] == 'three'
