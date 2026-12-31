"""Offline restoration checks, including ambiguous failures after each mutation."""

import json
from copy import deepcopy
from types import SimpleNamespace

import pytest

from tests.e2e import sandbox
from tests.e2e import test_access_lifecycle as live
from tests.e2e.access import build_access_plan

PROPERTY = 'properties/123'
ORIGINAL = {
    'name': f'{PROPERTY}/accessBindings/456',
    'user': 'test@example.invalid',
    'roles': ['predefinedRoles/admin'],
}


async def prepare(tmp_path, monkeypatch, *, fail_operation=None, stale_reads=0):
    """Fake the access API, whose lists may show the deleted binding for a while."""
    inherited = {**ORIGINAL, 'name': 'accounts/789/accessBindings/456'}
    plan = build_access_plan(
        PROPERTY,
        f'{PROPERTY}/audiences/111',
        ORIGINAL['user'],
        ORIGINAL['name'],
        ORIGINAL['roles'],
        'abc123abc123',
    )
    plan['dry_run'] = await sandbox.dry_run(plan)
    assert len(plan['dry_run']['requests']) == 9
    path = tmp_path / 'plan.json'
    path.write_text(json.dumps(plan))
    journal_path = tmp_path / 'journal.json'
    state = {'binding': deepcopy(ORIGINAL), 'failed': False, 'writes': [], 'stale': 0}

    async def fake_call(server, tool_name, **arguments):
        if tool_name == 'ga_get':
            return {'name': PROPERTY, 'parent': 'accounts/789'}
        if tool_name == 'ga_list':
            binding = (
                inherited if arguments['parent'] == 'accounts/789' else state['binding']
            )
            if arguments['parent'] == PROPERTY and state['stale']:
                state['stale'] -= 1
                binding = ORIGINAL
            return {
                'accessBindings': [deepcopy(binding)] if binding else [],
                '_mcp': {'next_arguments': None},
            }
        assert tool_name == 'ga_manage_access_bindings'
        assert arguments.get('parent', PROPERTY) == PROPERTY
        assert arguments.get('name', ORIGINAL['name']) == ORIGINAL['name']
        operation = arguments['operation']
        body = arguments.get('body', {})
        key = 'clear' if operation == 'update' and body['roles'] == [] else operation
        if key == 'delete':
            state['stale'] = stale_reads
        state['writes'].append(key)
        if operation in {'delete', 'batch_delete'} or key == 'clear':
            state['binding'] = None
            result = {}
        else:
            value = (
                body['requests'][0]['accessBinding']
                if operation.startswith('batch_')
                else body
            )
            state['binding'] = {**ORIGINAL, 'roles': deepcopy(value['roles'])}
            result = (
                {'accessBindings': [deepcopy(state['binding'])]}
                if operation.startswith('batch_')
                else deepcopy(state['binding'])
            )
        if key == fail_operation and not state['failed']:
            state['failed'] = True
            raise OSError('Synthetic connection lost after mutation')
        return result

    async def no_wait(seconds):
        pass

    monkeypatch.setattr(live, 'call', fake_call)
    monkeypatch.setattr(live, 'asyncio', SimpleNamespace(sleep=no_wait))
    monkeypatch.setattr(sandbox, 'call', fake_call)
    config = SimpleNamespace(
        getoption=lambda name: {
            '--sandbox-plan': str(path),
            '--sandbox-journal': str(journal_path),
        }[name]
    )

    def last_event():
        cases = json.loads(journal_path.read_text())['cases']
        return cases['property_access_lifecycle']['events'][-1]

    return config, state, last_event


@pytest.mark.anyio
@pytest.mark.parametrize(
    'fail_operation',
    [
        None,
        'delete',
        'create',
        'update',
        'clear',
        'batch_create',
        'batch_update',
        'batch_delete',
    ],
)
async def test_access_lifecycle_restores_original_after_each_failure(
    fail_operation, tmp_path, monkeypatch
):
    config, state, last_event = await prepare(
        tmp_path, monkeypatch, fail_operation=fail_operation
    )
    if fail_operation:
        with pytest.raises(OSError, match='after mutation'):
            await live.test_property_access_lifecycle_and_restore(
                None, PROPERTY, config
            )
    else:
        await live.test_property_access_lifecycle_and_restore(None, PROPERTY, config)
    assert state['binding'] == ORIGINAL
    assert last_event()['restored'] is True
    assert last_event()['account_binding_unchanged'] is True


@pytest.mark.anyio
async def test_a_short_delay_in_the_list_does_not_stop_the_lifecycle(
    tmp_path, monkeypatch
):
    config, state, last_event = await prepare(tmp_path, monkeypatch, stale_reads=3)
    await live.test_property_access_lifecycle_and_restore(None, PROPERTY, config)
    assert state['binding'] == ORIGINAL
    assert last_event()['restored'] is True


@pytest.mark.anyio
async def test_a_deleted_binding_is_restored_once_the_list_catches_up(
    tmp_path, monkeypatch
):
    config, state, last_event = await prepare(tmp_path, monkeypatch, stale_reads=6)
    with pytest.raises(AssertionError):
        await live.test_property_access_lifecycle_and_restore(None, PROPERTY, config)
    assert state['writes'] == ['delete', 'create']
    assert state['binding'] == ORIGINAL
    assert last_event()['restored'] is True


@pytest.mark.anyio
async def test_a_binding_that_stays_listed_is_never_reported_as_restored(
    tmp_path, monkeypatch
):
    config, state, last_event = await prepare(tmp_path, monkeypatch, stale_reads=1000)
    with pytest.raises(pytest.fail.Exception, match='original roles are'):
        await live.test_property_access_lifecycle_and_restore(None, PROPERTY, config)
    assert state['writes'] == ['delete']
    assert last_event()['restored'] is False
