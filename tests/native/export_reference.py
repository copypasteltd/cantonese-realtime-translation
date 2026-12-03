"""Independent finite export lifecycle requirement model, NOT C#/Swift execution."""
from dataclasses import dataclass
import hashlib

MIMES={"txt":"text/plain","json":"application/json","srt":"application/x-subrip","vtt":"text/vtt"}


@dataclass(frozen=True)
class ExportTicket:
    identity:int
    serial:int
    workspace:str
    session:str


class ExportReference:
    def __init__(self):
        self.identity=0;self.serial=0;self.workspace=None;self.session=None
        self.authority=None;self.payload=None;self.result_version=None;self.local_hash=None
        self.receipt=None;self.saved=[];self.busy_owner=None

    def replace(self,workspace,session,authority):
        self.identity+=1;self.cancel();self.workspace=workspace;self.session=session;self.authority=authority

    def cancel(self):
        self.serial+=1;self.payload=None;self.result_version=None;self.local_hash=None;self.receipt=None;self.busy_owner=None

    def permitted(self,now):
        value=self.authority or {}
        return (self.workspace is not None and self.session is not None
                and value.get('read')is True and value.get('export')is True
                and 'expires_at'in value and (value['expires_at']is None or value['expires_at']>now))

    def begin(self,format,edition,now):
        if format not in MIMES or edition not in {'machine','reviewed'}or not self.permitted(now):raise ValueError('export_denied')
        self.cancel();ticket=ExportTicket(self.identity,self.serial,self.workspace,self.session)
        self.busy_owner=ticket;return ticket

    def current(self,ticket):
        return ticket==ExportTicket(self.identity,self.serial,self.workspace,self.session)

    def response(self,ticket,status,body,*,mime,version,now,format):
        # Identity/selected scope first. Current401 authority precedes render cancellation.
        identity=(ticket.identity,ticket.workspace,ticket.session)==(self.identity,self.workspace,self.session)
        if not identity:return False
        if status==401:
            self.replace(None,None,None);return False
        if not self.current(ticket):return False
        if status in (403,404,410):
            self.cancel();self.session=None
            if status==403:self.workspace=None
            return False
        if status!=200 or not self.permitted(now):return False
        if (type(body)is not bytes or len(body)>8*1024*1024 or mime!=MIMES.get(format)
                or type(version)is not str or len(version)!=64 or any(c not in '0123456789abcdef'for c in version)):
            return False
        body.decode('utf-8','strict')
        self.payload=body;self.result_version=version;self.local_hash=hashlib.sha256(body).hexdigest();self.receipt=ticket
        return True

    def commit(self,ticket,*,confirmed,exists,local_regular_path,now):
        if not confirmed:return False
        if not(self.current(ticket)and self.receipt==ticket and self.permitted(now)
               and self.payload is not None and not exists and local_regular_path):return False
        # One synchronous conceptual commit: no intervening identity await.
        self.saved.append((self.local_hash,len(self.payload),self.result_version));self.cancel();return True

    def release(self,ticket):
        if self.busy_owner==ticket:self.busy_owner=None
