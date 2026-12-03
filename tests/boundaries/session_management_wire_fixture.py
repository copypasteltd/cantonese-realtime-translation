"""Synthetic API response pack from memory/no-socket fixtures, no live services."""
import importlib.util
import json
from pathlib import Path
import sys
import time
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
spec=importlib.util.spec_from_file_location('management_wire_memory',ROOT/'tests/api/test_session_management_contract.py')
fixture=importlib.util.module_from_spec(spec);spec.loader.exec_module(fixture)
case=fixture.SessionManagementContractTests()
case.setUp()
try:
    roles=case.get('roles').json()
    role_saved=case.roles().json()
    initial=case.get('glossary').json()
    empty=case.glossary([]).json()
    literal=case.glossary([{'source':' ＡＢＣ ','target':'𠮷保留'},{'source':'e\u0301','target':'组合'}],1).json()
    inherited=case.glossary(None,2).json()
    policy=case.get('retention').json()
    zero=case.policy(0,policy['version']).json()
    case.store.execute("UPDATE sessions SET created=?,retention_days=30,expires_at=? WHERE id='session'",(time.time()-3*86400,time.time()+27*86400))
    before=case.get('retention').json()
    expired_saved=case.policy(1,before['version']).json()
    expired_get=case.get('retention').json()
    print(json.dumps({'roles':roles,'role_saved':role_saved,'glossaries':[initial,empty,literal,inherited],
                      'policies':[policy,zero,expired_saved,expired_get]},ensure_ascii=False,separators=(',',':')))
finally:
    case.doCleanups()
