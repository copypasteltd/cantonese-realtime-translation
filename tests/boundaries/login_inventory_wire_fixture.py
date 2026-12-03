"""Actual app factory response pack, synthetic accounts/crypto/no-socket ASGI only."""
import importlib.util
import json
from pathlib import Path
import sys
import time
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
spec=importlib.util.spec_from_file_location('login_wire_fixture',ROOT/'tests/api/test_login_inventory_integration.py')
fixture=importlib.util.module_from_spec(spec);spec.loader.exec_module(fixture)
case=fixture.LoginInventoryIntegrationTests();case.setUp()
try:
    case.seed();account=case.accounts['a'];user=account['user']['id'];tenant=account['tenant']['id']
    from services.api.store import digest
    with case.store.transaction()as db:
        for index in range(55):
            db.execute("INSERT INTO auth_tokens(hash,user_id,kind,csrf,expires,active_tenant_id)VALUES(?,?,'bearer',NULL,?,?)",(digest('synthetic-extra-login-'+str(index)),user,time.time()+600,tenant))
    pages=[];after=None
    while True:
        path='/v1/auth/logins?limit=50'+(''if after is None else'&after='+after)
        reply=case.req('GET',path);assert reply.status_code==200,reply.text
        value=reply.json();pages.append({'after':after,'page':value});after=value['next_after']
        if after is None:break
    self_id=case.login_id(account['cookie']);other_id=case.login_id('fixture-bearer-A')
    other=case.req('POST','/v1/auth/logins/revoke',body=case.revoke_body('fixture-bearer-A'))
    assert other.status_code==200,other.text
    proof={'target_track_ended':case.store.one("SELECT state FROM tracks WHERE id='track-bearer'")['state']=='ended',
           'caller_track_active':case.store.one("SELECT state FROM tracks WHERE id='track-a'")['state']=='active',
           'peer_track_active':case.store.one("SELECT state FROM tracks WHERE id='track-b'")['state']=='active',
           'invitation_count':case.store.one('SELECT COUNT(*)AS n FROM invites')['n'],
           'source_count':case.store.one('SELECT COUNT(*)AS n FROM segments')['n']}
    self_result=case.req('POST','/v1/auth/logins/revoke',body=case.revoke_body())
    assert self_result.status_code==200,self_result.text
    result={'pages':pages,'self_id':self_id,'other_id':other_id,'other_result':other.json(),'self_result':self_result.json(),
            'no_set_cookie':self_result.headers.get('Set-Cookie')is None,'proof':proof,
            'caller_after_self':case.req('GET','/v1/auth/logins').status_code}
    encoded=json.dumps(result,ensure_ascii=False,separators=(',',':'))
    for secret in(account['cookie'],'fixture-bearer-A',fixture.CURRENT,account['csrf']):assert secret not in encoded
    print(encoded)
finally:case.doCleanups()
