"""Mobile Start/directory reference, NOT Android/iOS execution."""
from directory_reference import DirectoryReference


class MobileDirectoryReference(DirectoryReference):
    def __init__(self):
        super().__init__()
        self.start_generation = 0
        self.active_source = False
        self.release_confirmed = True

    def permission_ticket(self):
        self.start_generation += 1
        return self.epoch, self.account, self.workspace, self.start_generation

    def permission_current(self, ticket):
        return ticket == (self.epoch, self.account, self.workspace, self.start_generation)

    def stop_source(self, *, released=True):
        self.start_generation += 1
        self.active_source = False
        self.release_confirmed = released
        self.capture = False

    def switch_if_idle(self):
        if self.active_source or not self.release_confirmed:
            raise ValueError("stop_and_release_first")
        # Pending permission has no active source, but is invalidated synchronously.
        self.start_generation += 1
        return self.begin_switch()

    def start_upload_after_fresh_get(self, permission, selected, *, now):
        if (not self.permission_current(permission) or not self.release_confirmed
                or self.active_source or not self.known):
            return False
        if (selected.get("id") != (self.selection or {}).get("id")
                or selected.get("tenant_id", self.workspace) != self.workspace
                or selected.get("permissions", {}).get("read") is not True):
            return False
        self.selection = dict(selected)
        if not self.may_capture(now=now) or selected.get("provider_ready") is not True:
            return False
        self.active_source = True
        self.capture = True
        return True

    def confirmed_revocation(self, ticket):
        if not super().confirmed_revocation(ticket):
            return False
        self.stop_source()
        return True
