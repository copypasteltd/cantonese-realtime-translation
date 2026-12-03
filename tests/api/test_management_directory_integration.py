"""Actual factory routes, bearer scopes and readonly retention; no socket/runtime/model execution."""
import importlib.util
from pathlib import Path
import socket
import time
import unittest
from unittest.mock import patch
from services.api.store import digest
SPEC=importlib.util.spec_from_file_location("directory_app_fixture",Path(__file__).with_name("test_session_management_contract.py"))
fixture=importlib.util.module_from_spec(SPEC);SPEC.loader.exec_module(fixture)

class ManagementDirectoryIntegrationTests(unittest.TestCase):
    send=fixture.SessionManagementContractTests.send
    request=fixture.SessionManagementContractTests.request
    def setUp(self):
        for name in("bind","listen","connect","connect_ex"):
            guard=patch.object(socket.socket,name,side_effect=AssertionError("sockets forbidden"));guard.start();self.addCleanup(guard.stop)
        fixture.SessionManagementContractTests.setUp(self)
        self.store.execute("UPDATE memberships SET role='org_admin' WHERE user_id='owner'")
    def directory(self,kind="roles",user="owner",**params):
        route=self.base+"/roles"if kind=="roles"else"/v1/workspaces/team/members"
        return self.request("GET",route,user=user,params={"page_size":"20","after":"0",**params})
    def test_01_real_current_credentials_and_owner_admin_gates_precede_malformed_query(self):
        for kind in("roles","members"):
            for user in("viewer","collector","controller","foreign"):
                result=self.directory(kind,user,page_size="bad");self.assertEqual(result.status_code,404,(kind,user,result.text));self.assertNotIn("directory_version",result.text)
        self.store.execute("UPDATE auth_tokens SET expires=? WHERE hash=?",(time.time()-1,digest("fixture-owner")))
        self.assertEqual(self.directory(page_size="bad").status_code,401)
    def test_02_selected_tenant_change_and_membership_removal_block_old_owner_pin(self):
        first=self.directory().json()["directory_page"]
        self.store.execute("INSERT INTO memberships VALUES('foreign','owner','member','active',1,?)",(time.time(),))
        self.store.execute("UPDATE auth_tokens SET active_tenant_id='foreign' WHERE hash=?",(digest("fixture-owner"),))
        denied=self.directory(directory_version=first["version"]);self.assertEqual(denied.status_code,404,denied.text)
        self.store.execute("UPDATE auth_tokens SET active_tenant_id='team' WHERE hash=?",(digest("fixture-owner"),))
        self.store.execute("UPDATE memberships SET status='removed' WHERE tenant_id='team' AND user_id='owner'")
        self.assertEqual(self.directory(directory_version=first["version"]).status_code,403)
    def test_03_expired_live_content_is_denied_without_retention_backfill_or_block_write(self):
        self.store.execute("UPDATE sessions SET expires_at=?,state='live',retention_blocked=0 WHERE id='session'",(time.time()-1,))
        before=self.store.one("SELECT *FROM sessions WHERE id='session'");changes=self.store.db.total_changes;trace=[];self.store.db.set_trace_callback(trace.append)
        try:result=self.directory()
        finally:self.store.db.set_trace_callback(None)
        self.assertEqual(result.status_code,410,result.text);self.assertEqual(self.store.db.total_changes,changes);self.assertEqual(self.store.one("SELECT *FROM sessions WHERE id='session'"),before)
        self.assertFalse(any(sql.lstrip().upper().startswith(("UPDATE ","INSERT ","DELETE ","BEGIN IMMEDIATE"))for sql in trace))
    def test_04_legacy_expiry_derivation_is_pure_and_unknown_completion_never_gets_rolling_grace(self):
        for mutation,expected in (("retention_days=1,created=0,expires_at=NULL",410),("retention_days=30,created="+str(time.time())+",expires_at=NULL",200),("retention_days=0,completed=1,expires_at=NULL,retention_completed_at=NULL",409),("retention_days=0,completed=1,expires_at=NULL,retention_completed_at=0",410),("retention_days=0,completed=0,expires_at=NULL,retention_completed_at=NULL",200)):
            self.store.execute("UPDATE sessions SET "+mutation+" WHERE id='session'") # Only fixed synthetic SQL above.
            changes=self.store.db.total_changes;row=self.store.one("SELECT *FROM sessions WHERE id='session'");result=self.directory()
            self.assertEqual(result.status_code,expected,result.text);self.assertEqual(self.store.db.total_changes,changes);self.assertEqual(row,self.store.one("SELECT *FROM sessions WHERE id='session'"))
            if expected==409:self.assertEqual(result.json()["error"]["code"],"directory_retention_unresolved")
    def test_05_transcript_changes_do_not_change_directory_pin_but_public_members_and_roles_do(self):
        roles=self.directory().json()["directory_page"]["version"];members=self.directory("members").json()["directory_page"]["version"]
        self.store.execute("UPDATE segments SET source_text='new synthetic source',revision=revision+1 WHERE id='one'")
        self.assertEqual(self.directory(directory_version=roles).status_code,200);self.assertEqual(self.directory("members",directory_version=members).status_code,200)
        self.store.execute("UPDATE users SET display_name='changed synthetic name' WHERE id='viewer'")
        self.assertEqual(self.directory("members",directory_version=members).status_code,409);self.assertEqual(self.directory(directory_version=roles).status_code,200)
        changed=self.request("POST",self.base+"/roles",json={"user_id":"viewer","role":"viewer","expected_version":1,"revoked":True});self.assertEqual(changed.status_code,200,changed.text)
        conflict=self.directory(directory_version=roles);self.assertEqual(conflict.status_code,409);self.assertEqual(conflict.json()["error"]["code"],"directory_version_conflict");self.assertNotIn("roles",conflict.json())
    def test_06_actual_headers_legacy_receipts_and_read_noops_retain_public_types(self):
        for kind in("members","roles"):
            changes=self.store.db.total_changes;reply=self.directory(kind);self.assertEqual(reply.status_code,200,reply.text);self.assertEqual(reply.headers["cache-control"],"no-store");self.assertNotIn("set-cookie",reply.headers);self.assertEqual(self.store.db.total_changes,changes)
            for row in reply.json()[kind]:
                self.assertNotIn("directory_row_id",row);self.assertNotIn("email",row);self.assertNotIn("created",row);self.assertNotIn("password_hash",row)
            if kind=="roles":self.assertTrue(all(type(row["revoked"])is int for row in reply.json()[kind]))
        legacy=self.request("GET",self.base+"/roles").json();self.assertEqual(set(legacy),{"roles"})
        changed=self.request("POST",self.base+"/roles",json={"user_id":"viewer","role":"viewer","expected_version":1,"revoked":True});self.assertIs(changed.json()["role"]["revoked"],True)
        stale=self.request("POST",self.base+"/roles",json={"user_id":"viewer","role":"viewer","expected_version":1,"revoked":False});self.assertEqual(stale.status_code,409)
if __name__=="__main__":unittest.main()
