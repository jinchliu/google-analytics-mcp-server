"""Property-only role lifecycle with independent account admin and restoration."""

import asyncio
from pathlib import Path

import pytest
from mcp.server.mcpserver.exceptions import ToolError
from tests.e2e.access import build_access_plan
from tests.e2e.helpers import call
from tests.e2e.sandbox import Sandbox

pytestmark = [pytest.mark.live, pytest.mark.live_write, pytest.mark.anyio]

VIEWER, ANALYST = ['predefinedRoles/viewer'], ['predefinedRoles/analyst']
# The roles that each step leaves behind; None stands for no binding.
ROLES_AFTER = {
    'delete_original': None,
    'create_viewer': VIEWER,
    'replace_roles': ANALYST,
    'clear_roles': None,
    'batch_create': VIEWER,
    'batch_update': ANALYST,
    'batch_delete': None,
}


def has_roles(binding, expected):
    if expected is None or binding is None:
        return binding is expected
    return set(binding['roles']) == set(expected)


async def find_binding(server, parent, principal):
    arguments = {
        'resource': 'accessBindings',
        'parent': parent,
        'limit': 100,
        'response_format': 'json_full',
        'api_version': 'v1alpha',
    }
    matched = []
    for _ in range(20):
        for attempt in range(3):
            try:
                page = await call(server, 'ga_list', **arguments)
                break
            except ToolError as error:
                if 'Network request to' not in str(error) or attempt == 2:
                    raise
                await asyncio.sleep(1)
        matched.extend(
            item
            for item in page.get('accessBindings', [])
            if item.get('user', '').casefold() == principal.casefold()
        )
        arguments = page['_mcp']['next_arguments']
        if not arguments:
            assert len(matched) <= 1
            return matched[0] if matched else None
    pytest.fail('Access inventory is incomplete; no mutation is permitted.')


async def test_property_access_lifecycle_and_restore(
    server, property_name, pytestconfig
):
    plan_path = pytestconfig.getoption('--sandbox-plan')
    journal_path = pytestconfig.getoption('--sandbox-journal')
    if not plan_path or not journal_path:
        pytest.fail(
            'The approved access lifecycle requires its preview plan and journal.'
        )
    runner = Sandbox(
        Path(plan_path),
        Path(journal_path),
        property_name,
        plan_factory=build_access_plan,
    )
    plan = runner.plan
    prop = await call(server, 'ga_get', name=property_name)
    account = prop['parent']
    inherited = await find_binding(server, account, plan['principal'])
    assert inherited and 'predefinedRoles/admin' in inherited['roles']
    original = await find_binding(server, property_name, plan['principal'])
    assert original and original['name'] == plan['binding']
    assert set(original['roles']) == set(plan['roles'])
    case = 'property_access_lifecycle'
    runner.begin(case)
    runner.note(
        case, original=original, independent_account_administrator=inherited['name']
    )

    async def settle(expected, attempts=4):
        """Read until the binding is as expected; a list may still show the old one."""
        for attempt in range(attempts):
            if attempt:
                await asyncio.sleep(1)
            current = await find_binding(server, property_name, plan['principal'])
            if has_roles(current, expected):
                break
        return current

    async def require_roles(expected):
        current = await settle(expected)
        assert has_roles(current, expected)
        runner.note(case, observed_roles=expected)
        return current

    async def run(step, **replacements):
        result = await runner.execute(server, case, step, **replacements)
        return result, await require_roles(ROLES_AFTER[step])

    try:
        await run('delete_original')
        created, current = await run('create_viewer')
        assert current['name'] == created['name']
        replacements = {'$access': current['name']}
        await run('replace_roles', **replacements)
        await run('clear_roles', **replacements)
        created, current = await run('batch_create')
        assert current['name'] == created['accessBindings'][0]['name']
        replacements = {'$access': current['name']}
        await run('batch_update', **replacements)
        await run('batch_delete', **replacements)
    finally:
        last_step = next(
            event['step']
            for event in reversed(runner.data['cases'][case]['events'])
            if event.get('phase') == 'before'
        )
        current = await settle(ROLES_AFTER[last_step], attempts=10)
        if current is None:
            await runner.execute(server, case, 'restore_create')
        elif last_step == 'delete_original':
            # Either nothing was deleted or the list is out of date, and a create
            # would be wrong in the first case. Never report this as restored.
            runner.note(case, restored=False, still_listed=current['name'])
            pytest.fail(
                f'{last_step} was sent, but the binding is still listed. Check the'
                f' access of {plan["principal"]} on {property_name} by hand; its'
                f' original roles are {original["roles"]}.'
            )
        elif not has_roles(current, original['roles']):
            await runner.execute(
                server, case, 'restore_update', **{'$access': current['name']}
            )
        restored = await require_roles(original['roles'])
        account_after = await find_binding(server, account, plan['principal'])
        assert account_after == inherited
        runner.note(
            case,
            restored=True,
            binding=restored['name'],
            account_binding_unchanged=True,
        )
