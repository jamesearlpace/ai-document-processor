import copy
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

import evalGolden
import tunePrompt as tuning
from pipelineUtils.field_diff import score_documents


PROMPT = {'system_prompt': 'Extract fields.', 'user_prompt': 'Read the document:',
          'response_schema': {'type': 'object'}, 'customer_extension': {'keep': True}}
NAMES = [f'document-{number:02d}.pdf' for number in range(20)]


def result(names, wrong=(), field='total'):
    expected = {name: {'total': 5, 'vendor': name} for name in names}
    actual = copy.deepcopy(expected)
    for name in wrong:
        actual[name][field] = 'wrong'
    scored = score_documents(expected, actual)
    return dict(scored, status='complete', run_id='20261207T000000-12345678',
                build_commit='a' * 40, model='test-model', skipped=[], outputs={}, cleanup=[])


def test_split_is_stable_disjoint_and_never_has_a_small_holdout():
    tune, holdout = tuning.split_documents(NAMES)
    assert (tune, holdout) == tuning.split_documents(list(reversed(NAMES)))
    assert len(holdout) == 6 and len(tune) == 14
    assert set(tune).isdisjoint(holdout) and sorted(tune + holdout) == NAMES
    assert len(tuning.split_documents(NAMES, 1)[1]) == 6
    with pytest.raises(ValueError, match='at least 20'):
        tuning.split_documents(NAMES[:-1])


@pytest.mark.parametrize('options', [{'max_rounds': 4}, {'max_rounds': 0}, {'max_rounds': 1.5},
                                     {'min_gain': 0}, {'min_gain': float('nan')}, {'min_gain': -1}])
def test_unsafe_tune_options_refused(options):
    with pytest.raises(ValueError):
        tuning.tune_options({'tune': options})


def test_cost_includes_baseline_both_splits_final_holdout_and_revisions():
    estimate = tuning.cost_estimate(14, 6, 3)
    assert estimate['maximum_document_evaluations'] == 68
    assert estimate['document_intelligence_calls'] == 68
    assert estimate['extraction_model_calls'] == 68
    assert estimate['revision_model_calls'] == 3


def test_tune_only_learns_from_tune_failures_and_proposes_system_prompt_only():
    tune, holdout = tuning.split_documents(NAMES)
    calls, revisions, report = [], [], {}

    def evaluate(prompt, names, label):
        calls.append((prompt, names, label))
        return result(names, names[:2] if label.startswith('baseline') else [])

    def propose(prompt, failures):
        revisions.append(failures)
        assert {failure['document'] for failure in failures} == set(tune[:2])
        assert not any(name in json.dumps(failures) for name in holdout)
        return 'Read the final total; preserve the vendor.'

    proposed = tuning.tune(PROMPT, tune, holdout, 3, .02, evaluate, propose, report)
    assert proposed == dict(PROMPT, system_prompt='Read the final total; preserve the vendor.')
    assert PROMPT['system_prompt'] == 'Extract fields.'
    assert [call[2] for call in calls] == ['baseline-tune', 'baseline-holdout', 'round-1-tune', 'candidate-holdout']
    assert len(revisions) == 1 and report['status'] == 'proposed'
    assert report['candidate']['holdout']['score'] > report['baseline']['holdout']['score']
    assert report['per_field_change']['holdout']['total']['extra_wrong'] == -2


def test_three_round_limit_and_best_candidate_selection_never_use_holdout_feedback():
    tune, holdout = tuning.split_documents(NAMES)
    calls, inputs, report = [], [], {}
    errors = {'baseline-tune': 5, 'baseline-holdout': 2, 'round-1-tune': 3,
              'round-2-tune': 4, 'round-3-tune': 2, 'candidate-holdout': 2}

    def evaluate(prompt, names, label):
        calls.append(label)
        return result(names, names[:errors[label]])

    def propose(prompt, failures):
        inputs.append(prompt['system_prompt'])
        return f'Revision {len(inputs)}'

    assert tuning.tune(PROMPT, tune, holdout, 3, .02, evaluate, propose, report) is None
    assert inputs == ['Extract fields.', 'Revision 1', 'Revision 1']
    assert calls[-1] == 'candidate-holdout' and len(calls) == 6
    assert report['prompts']['after'] == 'Revision 3'
    assert 'overfit' in report['reason'].lower()
    assert [round['kept'] for round in report['rounds']] == [True, False, True]


def test_good_prompt_declines_without_a_revision_or_proposal():
    tune, holdout = tuning.split_documents(NAMES)
    report, calls = {}, []

    def evaluate(prompt, names, label):
        calls.append(label)
        return result(names)

    assert tuning.tune(PROMPT, tune, holdout, 3, .02, evaluate,
                       lambda *_: pytest.fail('Good prompt must not be revised'), report) is None
    assert calls == ['baseline-tune', 'baseline-holdout']
    assert report['status'] == 'declined' and 'already correct' in report['reason']


@pytest.mark.parametrize('min_gain,regression,reason', [(.5, False, 'below min_gain'), (.02, True, 'field regression')])
def test_holdout_gain_and_per_field_guard(min_gain, regression, reason):
    tune, holdout = tuning.split_documents(NAMES)
    report = {}

    def evaluate(prompt, names, label):
        if label.startswith('baseline'):
            return result(names, names[:3])
        return result(names, names[:1], field='vendor') if regression and label == 'candidate-holdout' else result(names)

    assert tuning.tune(PROMPT, tune, holdout, 3, min_gain, evaluate, lambda *_: 'Improve extraction.', report) is None
    assert reason in report['reason']


def test_failure_scope_denominator_and_invalid_revision_are_rejected():
    with pytest.raises(ValueError, match='outside its split'):
        tuning.tune_failures(result(NAMES), NAMES[:-1])
    with pytest.raises(ValueError, match='denominator'):
        tuning.field_changes(result(NAMES), result(NAMES[:-1]))
    with pytest.raises(ValueError, match='nonempty'):
        tuning.revise_document(PROMPT, None)


def arguments(tmp_path, count=20):
    golden = tmp_path / 'golden'
    golden.mkdir()
    (golden / 'eval.yaml').write_text('eval: {}\ntune: {max_rounds: 3, min_gain: 0.02}\n')
    for name in NAMES[:count]:
        (golden / name).write_bytes(b'synthetic-document')
        (golden / Path(name).with_suffix('.expected.json')).write_text('{"total": 5}')
    return tuning.parser().parse_args(['--golden', str(golden), '--report', str(tmp_path / 'report.json'),
        '--proposal', str(tmp_path / 'proposed.yaml'), '--tenant', 'tenant', '--subscription', 'subscription',
        '--resource-group', 'group', '--storage', 'storage', '--app', 'app'])


def test_small_set_refuses_before_any_azure_call(tmp_path, monkeypatch):
    args = arguments(tmp_path, 19)
    monkeypatch.setattr(tuning, 'LivePipeline', lambda *_: pytest.fail('must not contact Azure'))
    assert tuning.run_tune(args) == 2
    assert 'at least 20' in json.loads(args.report.read_text())['reason']
    assert not args.proposal.exists()


@pytest.mark.parametrize('good,changed_etag,change_schema', [(False, False, False), (True, False, False),
                                                          (False, True, False), (False, False, True)])
def test_command_writes_proposal_only_after_success_and_never_replaces_inputs(
        tmp_path, monkeypatch, good, changed_etag, change_schema):
    args = arguments(tmp_path)
    source = tmp_path / 'source.yaml'
    source.write_text(yaml.safe_dump(dict(PROMPT, response_schema={'type': 'array'}) if change_schema else PROMPT))
    args.prompt = source
    before = source.read_bytes()
    settings = {'BUILD_COMMIT': 'a' * 40, 'OPENAI_MODEL': 'test-model'}

    class FakePipeline:
        def __init__(self, *_):
            self.settings = settings
            self.reads = 0
            self.evaluations = []

        def read_live_prompt(self):
            self.reads += 1
            return yaml.safe_dump(PROMPT), 'changed' if changed_etag and self.reads > 1 else 'same'

        def evaluate(self, prompt, names, label):
            return result(names, [] if good or not label.startswith('baseline') else names[:2])

        def propose(self, prompt, failures):
            return 'Read the final invoice fields.'

    monkeypatch.setattr(tuning, 'LivePipeline', FakePipeline)
    monkeypatch.setattr(tuning, 'live_settings', lambda _: settings)
    assert tuning.run_tune(args) == (2 if changed_etag or change_schema else 0)
    assert source.read_bytes() == before
    assert args.proposal.exists() is (not good and not changed_etag and not change_schema)
    report = json.loads(args.report.read_text())
    if args.proposal.exists():
        assert yaml.safe_load(args.proposal.read_text()) == dict(PROMPT, system_prompt='Read the final invoice fields.')
        assert report['live_prompt_etag_before'] == report['live_prompt_etag_after']


def test_existing_proposal_and_report_input_collision_refuse_without_overwriting(tmp_path, monkeypatch):
    args = arguments(tmp_path)
    args.proposal.write_text('Previous proposal')
    monkeypatch.setattr(tuning, 'LivePipeline', lambda *_: pytest.fail('must not contact Azure'))
    assert tuning.run_tune(args) == 2
    assert args.proposal.read_text() == 'Previous proposal'
    args.proposal.unlink()
    args.report = args.golden / 'eval.yaml'
    before = args.report.read_bytes()
    assert tuning.run_tune(args) == 2
    assert args.report.read_bytes() == before


@pytest.mark.parametrize('transport', ['sdk', 'cli'])
def test_live_evaluation_uses_existing_transport_and_run_specific_prompt(tmp_path, monkeypatch, transport):
    args = arguments(tmp_path)
    args.transport = transport
    pipeline = object.__new__(tuning.LivePipeline)
    pipeline.args, pipeline.directory = args, tmp_path
    pipeline.evaluations = []
    pipeline.settings = {'BUILD_COMMIT': 'a' * 40, 'OPENAI_MODEL': 'test-model', 'PROMPT_FILE': 'custom.yaml'}

    def evaluate(selected):
        assert selected.transport == transport and selected.documents == NAMES[:14]
        assert selected.live_prompt_name == 'custom.yaml'
        assert yaml.safe_load(selected.prompt.read_text()) == PROMPT
        scored = result(selected.documents, selected.documents[:1])
        scored['outputs'] = {name: {'blob': '_eval/' + scored['run_id'] + '/' + name} for name in selected.documents}
        selected.report.write_text(json.dumps(scored))
        return 1  # A complete failing baseline is valid input to tuning.

    monkeypatch.setattr(tuning, 'run_eval', evaluate)
    assert pipeline.evaluate(PROMPT, NAMES[:14], 'test')['score'] < 1
    def incomplete(selected):
        selected.report.write_text(json.dumps({'status': 'incomplete'}))
        return 2
    monkeypatch.setattr(tuning, 'run_eval', incomplete)
    with pytest.raises(RuntimeError, match='did not finish'):
        pipeline.evaluate(PROMPT, NAMES[:14], 'incomplete')


def test_eval_subset_selection_is_exact_and_rejects_unknown_names(tmp_path):
    args = arguments(tmp_path)
    args.documents = NAMES[::2]
    assert [path.name for path in evalGolden.golden_documents(args)] == args.documents
    args.documents = ['../outside.pdf']
    with pytest.raises(ValueError, match='unknown'):
        evalGolden.golden_documents(args)
