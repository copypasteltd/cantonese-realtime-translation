"""Workspace membership and per-session capabilities. No listeners, tokens or devices here."""
import time
from .store import uid

ROLE_SCOPES={
 'viewer':frozenset({'read'}),
 'collector':frozenset({'read','capture'}),
 'controller':frozenset({'read','control'}),
}

class AccessDenied(Exception):
 pass

class WorkspaceAccess:
 def __init__(self,store):
  self.store=store
  store.db.executescript('''
  CREATE TABLE IF NOT EXISTS memberships(tenant_id TEXT NOT NULL REFERENCES tenants(id),user_id TEXT NOT NULL REFERENCES users(id),role TEXT NOT NULL CHECK(role IN ('org_admin','member')),status TEXT NOT NULL CHECK(status IN ('active','removed')),version INTEGER NOT NULL DEFAULT 1,created REAL NOT NULL,PRIMARY KEY(tenant_id,user_id));
  CREATE TABLE IF NOT EXISTS session_roles(session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,user_id TEXT NOT NULL REFERENCES users(id),role TEXT NOT NULL CHECK(role IN ('viewer','collector','controller')),revoked INTEGER NOT NULL DEFAULT 0,version INTEGER NOT NULL DEFAULT 1,created REAL NOT NULL,PRIMARY KEY(session_id,user_id,role));
  CREATE TABLE IF NOT EXISTS access_audit(id TEXT PRIMARY KEY,tenant_id TEXT NOT NULL,actor_id TEXT NOT NULL,action TEXT NOT NULL,target_id TEXT NOT NULL,created REAL NOT NULL);
  ''')
  cols={r[1] for r in store.db.execute('PRAGMA table_info(auth_tokens)')}
  if 'active_tenant_id' not in cols:store.db.execute('ALTER TABLE auth_tokens ADD COLUMN active_tenant_id TEXT')
  with store.transaction() as db:
   db.execute("INSERT OR IGNORE INTO memberships(tenant_id,user_id,role,status,created) SELECT tenant_id,id,'org_admin','active',? FROM users",(time.time(),))
 def initialize_personal(self,user_id,tenant_id):
  with self.store.transaction() as db:
   db.execute("INSERT OR IGNORE INTO memberships(tenant_id,user_id,role,status,created) VALUES(?,?,'org_admin','active',?)",(tenant_id,user_id,time.time()))
 def active_member(self,user_id,tenant_id):
  return self.store.one("SELECT * FROM memberships WHERE tenant_id=? AND user_id=? AND status='active'",(tenant_id,user_id))
 def require_member(self,user_id,tenant_id):
  member=self.active_member(user_id,tenant_id)
  if not member:raise AccessDenied('membership_required')
  return member
 def require_admin(self,user_id,tenant_id):
  member=self.require_member(user_id,tenant_id)
  if member['role']!='org_admin':raise AccessDenied('workspace_admin_required')
  return member
 def can(self,user_id,tenant_id,session_id,scope):
  row=self.store.one('SELECT owner_id,tenant_id FROM sessions WHERE id=?',(session_id,))
  if not row or row['tenant_id']!=tenant_id or not self.active_member(user_id,tenant_id):return False
  if row['owner_id']==user_id:return True
  # Organization admin is deliberately NOT a content reader or collector.
  roles=self.store.all('SELECT role FROM session_roles WHERE session_id=? AND user_id=? AND revoked=0',(session_id,user_id))
  return any(scope in ROLE_SCOPES.get(r['role'],()) for r in roles)
 def require(self,user_id,tenant_id,session_id,scope):
  if not self.can(user_id,tenant_id,session_id,scope):raise AccessDenied('session_not_found')
  return self.store.one('SELECT * FROM sessions WHERE id=?',(session_id,))
 def audit(self,db,tenant_id,actor_id,action,target):
  db.execute('INSERT INTO access_audit VALUES(?,?,?,?,?,?)',(uid('aud'),tenant_id,actor_id,action,target,time.time()))
 def create_workspace(self,user_id,name):
  if not isinstance(name,str) or not name.strip() or len(name)>100:raise ValueError('invalid_workspace_name')
  tenant_id=uid('ten')
  with self.store.transaction() as db:
   if not db.execute('SELECT 1 FROM users WHERE id=?',(user_id,)).fetchone():raise AccessDenied('unknown_user')
   if db.execute("SELECT COUNT(*) FROM memberships WHERE user_id=? AND role='org_admin' AND status='active'",(user_id,)).fetchone()[0]>=20:raise ValueError('workspace_limit')
   db.execute('INSERT INTO tenants VALUES(?,?)',(tenant_id,name.strip()))
   db.execute("INSERT INTO memberships VALUES(?,?,'org_admin','active',1,?)",(tenant_id,user_id,time.time()))
   self.audit(db,tenant_id,user_id,'workspace.created',tenant_id)
  return {'id':tenant_id,'name':name.strip()}
 def list_workspaces(self,user_id):
  return self.store.all("SELECT t.id,t.name,m.role,m.version FROM tenants t JOIN memberships m ON m.tenant_id=t.id WHERE m.user_id=? AND m.status='active' ORDER BY m.created,t.id",(user_id,))
 def switch(self,auth_hash,user_id,tenant_id):
  with self.store.transaction() as db:
   self.require_member(user_id,tenant_id)
   auth=db.execute('SELECT user_id FROM auth_tokens WHERE hash=? AND expires>?',(auth_hash,time.time())).fetchone()
   if not auth or auth['user_id']!=user_id:raise AccessDenied('authentication_required')
   db.execute('UPDATE auth_tokens SET active_tenant_id=? WHERE hash=?',(tenant_id,auth_hash))
   self.audit(db,tenant_id,user_id,'workspace.switched',tenant_id)
 def set_member(self,actor_id,tenant_id,user_id,role,expected_version):
  if role not in ('org_admin','member','removed'):raise ValueError('invalid_member_role')
  with self.store.transaction() as db:
   self.require_admin(actor_id,tenant_id)
   if not db.execute('SELECT 1 FROM users WHERE id=?',(user_id,)).fetchone():raise ValueError('unknown_member')
   member=db.execute('SELECT * FROM memberships WHERE tenant_id=? AND user_id=?',(tenant_id,user_id)).fetchone()
   if (member['version'] if member else 0)!=expected_version:raise ValueError('version_conflict')
   if member and member['role']=='org_admin' and member['status']=='active' and role!='org_admin':
    count=db.execute("SELECT COUNT(*) FROM memberships WHERE tenant_id=? AND role='org_admin' AND status='active'",(tenant_id,)).fetchone()[0]
    if count<=1:raise ValueError('last_admin_required')
   version=expected_version+1;status='removed' if role=='removed' else 'active';stored_role='member' if role=='removed' else role
   db.execute('INSERT INTO memberships VALUES(?,?,?,?,?,?) ON CONFLICT(tenant_id,user_id) DO UPDATE SET role=excluded.role,status=excluded.status,version=excluded.version',(tenant_id,user_id,stored_role,status,version,time.time()))
   if role=='removed':
    db.execute('UPDATE session_roles SET revoked=1,version=version+1 WHERE user_id=? AND session_id IN (SELECT id FROM sessions WHERE tenant_id=?)',(user_id,tenant_id))
   self.audit(db,tenant_id,actor_id,'member.'+role,user_id)
  return {'user_id':user_id,'role':stored_role,'status':status,'version':version}
 def set_role(self,actor_id,tenant_id,session_id,user_id,role,expected_version,revoked=False):
  if role not in ROLE_SCOPES:raise ValueError('invalid_session_role')
  with self.store.transaction() as db:
   session=self.require(actor_id,tenant_id,session_id,'read')
   if session['owner_id']!=actor_id:raise AccessDenied('owner_required')
   self.require_member(user_id,tenant_id)
   if user_id==actor_id:raise ValueError('owner_role_implicit')
   old=db.execute('SELECT version FROM session_roles WHERE session_id=? AND user_id=? AND role=?',(session_id,user_id,role)).fetchone()
   if (old['version'] if old else 0)!=expected_version:raise ValueError('version_conflict')
   version=expected_version+1
   db.execute('INSERT INTO session_roles VALUES(?,?,?,?,?,?) ON CONFLICT(session_id,user_id,role) DO UPDATE SET revoked=excluded.revoked,version=excluded.version',(session_id,user_id,role,int(revoked),version,time.time()))
   self.audit(db,tenant_id,actor_id,'session_role.'+('revoked' if revoked else role),user_id)
  return {'user_id':user_id,'role':role,'revoked':bool(revoked),'version':version}
 def visible_sessions(self,user_id,tenant_id,limit=200):
  self.require_member(user_id,tenant_id)
  return self.store.all("SELECT DISTINCT s.id FROM sessions s LEFT JOIN session_roles r ON r.session_id=s.id AND r.user_id=? AND r.revoked=0 WHERE s.tenant_id=? AND (s.owner_id=? OR r.role IN ('viewer','collector','controller')) ORDER BY s.created DESC LIMIT ?",(user_id,tenant_id,user_id,limit))
 def track_allowed(self,auth,session):
  # Auth token stays bound to the original workspace, not a user-controlled payload.
  if not auth or not session:return False
  active_tenant=auth.get('active_tenant_id') or auth.get('tenant_id')
  return active_tenant==session['tenant_id'] and self.can(auth['user_id'],active_tenant,session['id'],'capture')
