"""Additional client-wire boundaries using shared memory/no-socket fixture only.
Not Android/iOS execution, decoder validation, UI or actual speech evidence.
"""
import importlib.util
import json
import httpx
from pathlib import Path
import unittest
from services.api.store import digest

_spec=importlib.util.spec_from_file_location('mobile_content_memory_fixture',Path(__file__).with_name('test_desktop_content_contract.py'))
_fixture=importlib.util.module_from_spec(_spec);_spec.loader.exec_module(_fixture)


class MobileContentContractTests(unittest.TestCase):
    setUp=_fixture.DesktopContentContractTests.setUp
    async def send(self,method,path,user="owner",**kwargs):
        headers={"Authorization":"Bearer fixture-"+user}
        if "content"in kwargs:headers["Content-Type"]="application/json"
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app),base_url="http://127.0.0.1:18930")as client:
            return await client.request(method,path,headers=headers,**kwargs)
    request=_fixture.DesktopContentContractTests.request
    edit=_fixture.DesktopContentContractTests.edit

    def test_last_legal_cas_increment_preserves_integer_and_rejects_next_write(self):
        self.store.execute("INSERT INTO human_edits(session_id,segment_id,edit_version,machine_revision,source_revision,source_text,author_id)VALUES('session','one',2147483646,2,1,'fixture prior','owner')")
        reply=self.edit({'expected_edit_version':2147483646,'translated_text':'final legal version'})
        self.assertEqual(reply.status_code,201,reply.text);body=reply.json()
        self.assertIs(type(body['edit_version']),int);self.assertEqual(body['edit_version'],2147483647)
        self.assertEqual(body['human_edit']['source_text'],'fixture prior')
        self.assertEqual(body['human_edit']['translated_text'],'final legal version')
        rejected=self.edit({'expected_edit_version':2147483647,'source_text':'must reject'})
        self.assertEqual(rejected.status_code,422,rejected.text)
        self.assertEqual(self.store.one("SELECT COUNT(*)AS n FROM human_edits WHERE segment_id='one'")['n'],2)

    def test_cas_bool_float_and_string_tokens_do_not_become_expected_integer_versions(self):
        for value in (True,False,0.0,'0',None,-1,2147483647):
            reply=self.edit({'expected_edit_version':value,'source_text':'fixture edit'})
            self.assertEqual(reply.status_code,422,reply.text)
        self.assertEqual(self.store.one('SELECT COUNT(*)AS n FROM human_edits')['n'],0)

    def test_literal_plus_and_distinct_unicode_normalizations_survive_query_encoding(self):
        self.store.execute("UPDATE segments SET source_text=? WHERE id='one'",('𠮷🙂+x %_! e\u0301',))
        self.store.execute("UPDATE segments SET source_text=? WHERE id='two'",('é',))
        for query,expected in(('+x',['one']),('e\u0301',['one']),('é',['two']),('🙂',['one']),('%_!',['one'])):
            reply=self.request('GET',self.base+'/search',params={'q':query,'limit':50,'offset':0})
            self.assertEqual(reply.status_code,200,reply.text);body=reply.json()
            self.assertEqual(body['q'].encode('utf-8'),query.encode('utf-8'))
            self.assertEqual([r['segment_id']for r in body['segments']],expected)

    def test_astral_scalar_limit_does_not_count_utf16_units_or_normalize_human_input(self):
        text='𠮷'*9996+'a'*10000+'e\u0301\t\n'
        self.assertEqual(len(text),20000)
        reply=self.edit({'expected_edit_version':0,'source_text':text,'reason':'可见\u200b说明'})
        self.assertEqual(reply.status_code,201,reply.text)
        self.assertEqual(reply.json()['human_edit']['source_text'].encode('utf-8'),text.encode('utf-8'))
        self.assertEqual(reply.json()['human_edit']['reason'],'可见\u200b说明')
        self.assertIsNone(reply.json()['human_edit']['translated_text'])
        rejected=self.edit({'expected_edit_version':1,'source_text':text+'x'})
        self.assertEqual(rejected.status_code,422,rejected.text)
        self.assertEqual(self.store.one("SELECT source_text FROM segments WHERE id='one'")['source_text'],'粵語%_!𠮷')

    def test_valid_scalar_fields_still_obey_total_utf8_json_request_budget(self):
        oversized={"expected_edit_version":0,"source_text":"𠮷"*20000}
        encoded=json.dumps(oversized,ensure_ascii=False,separators=(",", ":")).encode("utf-8")
        self.assertGreater(len(encoded),65536)
        reply=self.request("POST",self.base+"/segments/one/edits",content=encoded)
        self.assertEqual(reply.status_code,413,reply.text)
        self.assertEqual(reply.json()["error"]["code"],"body_too_large")
        self.assertEqual(self.store.one("SELECT COUNT(*)AS n FROM human_edits")["n"],0)
        exact=json.dumps({"expected_edit_version":0,"source_text":"合法边界"},ensure_ascii=False,separators=(",", ":")).encode("utf-8")
        exact=exact+b" "*(65536-len(exact))
        self.assertEqual(len(exact),65536)
        reply=self.request("POST",self.base+"/segments/one/edits",content=exact)
        self.assertEqual(reply.status_code,201,reply.text)
        self.assertEqual(reply.json()["edit_version"],1)

    def test_supplied_blank_or_nonvisible_reason_is_not_silently_ignored(self):
        for reason in ('',' ','\t\r\n','\u200b','\ue000','\x00'):
            reply=self.edit({'expected_edit_version':0,'source_text':'changed','reason':reason})
            self.assertEqual(reply.status_code,422,reply.text)
        self.assertEqual(self.store.one('SELECT COUNT(*)AS n FROM human_edits')['n'],0)
        omitted=self.edit({'expected_edit_version':0,'source_text':'changed'})
        self.assertEqual(omitted.status_code,201,omitted.text);self.assertIsNone(omitted.json()['human_edit']['reason'])

    def test_deleted_credentials_or_removed_membership_cannot_read_or_append_from_old_draft(self):
        paths=('/segments/one/history','/search?q=fixture')
        self.store.execute("UPDATE memberships SET status='removed' WHERE user_id='owner'")
        for path in paths:self.assertEqual(self.request('GET',self.base+path).status_code,403)
        self.assertEqual(self.edit({'expected_edit_version':0,'source_text':'old draft'}).status_code,403)
        self.store.execute('DELETE FROM auth_tokens WHERE hash=?',(digest('fixture-owner'),))
        for path in paths:self.assertEqual(self.request('GET',self.base+path).status_code,401)
        self.assertEqual(self.edit({'expected_edit_version':0,'source_text':'old draft'}).status_code,401)
        self.assertEqual(self.store.one('SELECT COUNT(*)AS n FROM human_edits')['n'],0)


if __name__=='__main__':unittest.main()
