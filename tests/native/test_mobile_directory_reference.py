"""Independent generated mobile lifecycle oracle only. No native compiler/runtime."""
import copy
import random
import sys
import unittest
from pathlib import Path
HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:sys.path.insert(0, str(HERE))
from mobile_directory_reference import MobileDirectoryReference


def selected():
    return {"id":"session", "tenant_id":"workspace", "state":"live", "completed":False,
            "expires_at":1000, "permissions":{"read":True,"capture":True}, "provider_ready":True}


class MobileDirectoryReferenceTests(unittest.TestCase):
    def ready(self):
        value=MobileDirectoryReference();value.login("account")
        value.reconcile(value.ticket(),"workspace",{"workspace"})
        value.select_from_get(value.begin_session_select(),"session",selected())
        return value

    def test_switch_cancels_pending_permission_before_network_or_new_context(self):
        value=self.ready(); permission=value.permission_ticket()
        switch=value.switch_if_idle()
        self.assertFalse(value.permission_current(permission));self.assertFalse(value.known)
        value.reconcile(switch,"new-workspace",{"new-workspace"})
        self.assertFalse(value.start_upload_after_fresh_get(permission,selected(),now=1))
        self.assertFalse(value.active_source)

    def test_directory_change_is_forbidden_until_active_source_release_is_confirmed(self):
        value=self.ready();permission=value.permission_ticket()
        self.assertTrue(value.start_upload_after_fresh_get(permission,selected(),now=1))
        with self.assertRaisesRegex(ValueError,"release"):value.switch_if_idle()
        value.stop_source(released=False)
        with self.assertRaisesRegex(ValueError,"release"):value.switch_if_idle()
        value.release_confirmed=True
        self.assertTrue(value.current(value.switch_if_idle()))

    def test_generated_stale_permission_or_service_dispatch_never_starts_new_workspace(self):
        rng=random.Random(12013)
        for _ in range(200):
            value=self.ready();permission=value.permission_ticket()
            for __ in range(rng.randrange(1,8)):value.stop_source()
            switch=value.switch_if_idle();value.reconcile(switch,"workspace",{"workspace"})
            value.select_from_get(value.begin_session_select(),"session",selected())
            self.assertFalse(value.permission_current(permission))
            self.assertFalse(value.start_upload_after_fresh_get(permission,selected(),now=1))

    def test_list_hint_cannot_override_fresh_readonly_completed_or_expired_selection(self):
        for changes in ({"permissions":{"read":True,"capture":False}}, {"completed":True},
                        {"expires_at":1}, {"state":"draining"}, {"provider_ready":False}):
            value=self.ready();permission=value.permission_ticket();fresh=selected();fresh.update(changes)
            self.assertFalse(value.start_upload_after_fresh_get(permission,fresh,now=2))
            self.assertFalse(value.active_source)

    def test_unknown_scope_cannot_request_permission_and_invent_authorized_upload(self):
        value=self.ready();switch=value.switch_if_idle();permission=value.permission_ticket()
        self.assertFalse(value.start_upload_after_fresh_get(permission,selected(),now=1))
        value.reconcile_failed(switch)
        self.assertFalse(value.capture)

    def test_current_revocation_stops_capture_but_prior_identity_cannot_clear_replacement(self):
        value=self.ready();identity=value.ticket();permission=value.permission_ticket()
        self.assertTrue(value.start_upload_after_fresh_get(permission,selected(),now=1))
        self.assertTrue(value.confirmed_revocation(identity));self.assertFalse(value.active_source)
        self.assertIsNone(value.account);self.assertEqual(value.captions,[])
        value.login("replacement");value.reconcile(value.ticket(),"other",{"other"})
        self.assertFalse(value.confirmed_revocation(identity));self.assertEqual(value.workspace,"other")

    def test_reconciliation_does_not_auto_select_or_request_capture_even_when_target_changes(self):
        value=self.ready();switch=value.switch_if_idle()
        value.reconcile(switch,"server-active",{"server-active","requested"})
        self.assertEqual(value.workspace,"server-active");self.assertIsNone(value.selection)
        self.assertFalse(value.active_source);self.assertFalse(value.capture)

    def test_fresh_result_scope_mismatch_cannot_replace_old_authority_or_open_source(self):
        for change in ({"id":"foreign"},{"tenant_id":"foreign"}):
            value=self.ready();before=copy.deepcopy(value.selection);permission=value.permission_ticket()
            fresh=selected();fresh.update(change)
            self.assertFalse(value.start_upload_after_fresh_get(permission,fresh,now=1))
            self.assertEqual(value.selection,before);self.assertFalse(value.active_source)


if __name__=="__main__":unittest.main()
