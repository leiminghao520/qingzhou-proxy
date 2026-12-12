import subprocess
import sys
import runpy
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
import privileged_helper as helper
from helper import OperationsHelper


def test_status_generation_and_subprocess_arguments(monkeypatch):
    process=Mock(return_value=SimpleNamespace(returncode=0,stdout='active\n',stderr=''))
    monkeypatch.setattr(helper.subprocess,'run',process)
    result=helper.status()
    assert result['ok'] and result['generation']=='active' and result['vless']=='active'
    assert not result.get('can_sync_vless')
    assert process.call_args.args[0][-2:]==['--property=InvocationID','--value']
    process.return_value=SimpleNamespace(returncode=1,stdout='inactive\n',stderr='')
    no_vless=helper.status()
    assert no_vless['generation'] is None and 'vless' not in no_vless


def test_root_only_allowlist_and_reload_failure(monkeypatch,capsys):
    monkeypatch.setattr(helper.os,'geteuid',lambda:1000)
    with pytest.raises(SystemExit):helper.main()
    monkeypatch.setattr(helper.os,'geteuid',lambda:0)
    monkeypatch.setattr(sys,'argv',['helper'])
    with pytest.raises(SystemExit):helper.main()
    monkeypatch.setattr(sys,'argv',['helper','rollback'])
    with pytest.raises(SystemExit):helper.main()
    monkeypatch.setattr(sys,'argv',['helper','status'])
    monkeypatch.setattr(helper,'run',lambda *a:SimpleNamespace(returncode=0,stdout='active\n'))
    helper.main();assert '"ok": true' in capsys.readouterr().out
    monkeypatch.setattr(sys,'argv',['helper','reload'])
    helper.main();assert '"ok": true' in capsys.readouterr().out
    monkeypatch.setattr(helper,'run',lambda *a:SimpleNamespace(returncode=1,stdout=''))
    with pytest.raises(RuntimeError,match='validation'):helper.main()
    results=iter([SimpleNamespace(returncode=0),SimpleNamespace(returncode=1)])
    monkeypatch.setattr(helper,'run',lambda *a:next(results))
    with pytest.raises(RuntimeError,match='reload'):helper.main()


def test_cli_failure_returns_nonzero(monkeypatch,capsys):
    monkeypatch.setattr(helper.os,'geteuid',lambda:0)
    monkeypatch.setattr(sys,'argv',['helper','reload'])
    monkeypatch.setattr(helper.subprocess,'run',lambda *a,**kw:SimpleNamespace(returncode=1,stdout='',stderr=''))
    with pytest.raises(SystemExit) as error:runpy.run_module('privileged_helper',run_name='__main__')
    assert error.value.code==1 and 'validation failed' in capsys.readouterr().err


@pytest.mark.parametrize('result,allowed', [
    (SimpleNamespace(returncode=0), True),
    (SimpleNamespace(returncode=1), False),
    (subprocess.TimeoutExpired('sudo', 2), False),
    (FileNotFoundError('sudo'), False),
])
def test_sync_permission_checks_exact_command_without_running_it(monkeypatch, result, allowed):
    run = Mock(side_effect=[result])
    monkeypatch.setattr(subprocess, 'run', run)
    assert OperationsHelper('/helper').can_sync_vless() is allowed
    assert run.call_args.args[0] == ['sudo', '-n', '-l', '--', '/helper', 'sync-vless']


def test_sudoers_matches_helper_allowlist():
    from pathlib import Path
    policy = (Path(__file__).parents[1] / 'deploy/hy2-admin-sudoers').read_text().strip()
    prefix = 'hy2admin ALL=(root) NOPASSWD: '
    assert policy.startswith(prefix)
    assert set(policy[len(prefix):].split(', ')) == {
        '/usr/local/sbin/hy2-admin-helper ' + action for action in OperationsHelper.ALLOWED
    }
