"""Finite desktop directory oracle. Python requirements model, not C#/Swift execution."""
from __future__ import annotations
import copy


class DirectoryReference:
    def __init__(self):
        self.epoch = 0
        self.serial = 0
        self.account = None
        self.workspace = None
        self.known = False
        self.sessions = []
        self.selection = None
        self.captions = []
        self.pending_creations = {}
        self.capture = False

    def login(self, account):
        self.epoch += 1; self.serial += 1
        self.account = account; self.workspace = None; self.known = False
        self.sessions = []; self.selection = None; self.captions = []
        self.pending_creations = {}; self.capture = False

    def ticket(self):
        self.serial += 1
        return self.epoch, self.serial, self.account, self.workspace

    def current(self, ticket, *, workspace=True):
        return (ticket[:3] == (self.epoch, self.serial, self.account)
                and (not workspace or ticket[3] == self.workspace))

    def begin_switch(self):
        if self.account is None:
            raise ValueError("login_required")
        # This transition happens before source drain or a network request.
        self.epoch += 1; self.serial += 1
        self.workspace = None; self.known = False
        self.sessions = []; self.selection = None; self.captions = []
        self.pending_creations = {}; self.capture = False
        return self.epoch, self.serial, self.account, None

    def reconcile(self, ticket, server_active, available):
        # Requested ID/POST result is deliberately not an input. Current GET wins.
        if not self.current(ticket, workspace=False):
            return False
        if server_active not in available:
            self.known = False; self.workspace = None
            return False
        self.workspace = server_active; self.known = True
        return True

    def reconcile_failed(self, ticket):
        if not self.current(ticket, workspace=False):
            return False
        self.known = False; self.workspace = None
        self.sessions = []; self.selection = None; self.captions = []
        self.pending_creations = {}; self.capture = False
        return True

    def receive_sessions(self, ticket, rows):
        if not self.current(ticket) or not self.known:
            return False
        # Metadata only: list responses must never cache body/history/live source.
        keys = ("id", "title", "state", "completed", "version", "permissions")
        self.sessions = [{key: copy.deepcopy(row[key]) for key in keys if key in row} for row in rows]
        return True

    def begin_session_select(self):
        if not self.known:
            raise ValueError("workspace_uncertain")
        self.serial += 1; self.selection = None; self.captions = []; self.pending_creations = {}; self.capture = False
        return self.epoch, self.serial, self.account, self.workspace

    def select_from_get(self, ticket, expected_id, snapshot):
        if not self.current(ticket) or not self.known:
            return False
        if snapshot.get("id") != expected_id or snapshot.get("permissions", {}).get("read") is not True:
            return False
        if "tenant_id" in snapshot and snapshot["tenant_id"] != self.workspace:
            return False
        self.selection = copy.deepcopy(snapshot)
        return True

    def may_capture(self, *, now):
        row = self.selection
        if not self.known or row is None or row.get("permissions", {}).get("capture") is not True:
            return False
        if row.get("completed") is not False or row.get("state") not in {"idle", "live"}:
            return False
        return "expires_at" in row and (row["expires_at"] is None or now < row["expires_at"])

    def confirmed_revocation(self, ticket):
        # Native API has already verified the original credential before reporting this.
        if ticket[0] != self.epoch or ticket[2] != self.account:
            return False
        self.login(None)
        return True
