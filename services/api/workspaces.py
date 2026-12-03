"""Workspace/member and session-role routes, installed by the API factory."""
import time
from typing import Literal
from fastapi import Request
from fastapi.responses import JSONResponse
from .management_pages import parse_directory_request,read_directory_page,require_directory_owner
from pydantic import BaseModel,ConfigDict,Field
from .access import AccessDenied

class StrictBody(BaseModel):
 model_config=ConfigDict(extra='forbid',strict=True)
class CreateWorkspace(StrictBody):
 name:str=Field(min_length=1,max_length=100)
class MembershipChange(StrictBody):
 user_id:str=Field(min_length=1,max_length=128)
 role:Literal['org_admin','member','removed']
 expected_version:int=Field(ge=0)
class SessionRole(StrictBody):
 user_id:str=Field(min_length=1,max_length=128)
 role:Literal['viewer','collector','controller']
 expected_version:int=Field(ge=0)
 revoked:bool=False

def install_workspaces(app,store,access,identity,owner,APIError,auth_result,manager):
 def execute(fn,*args):
  try:return fn(*args)
  except AccessDenied:raise APIError(404,'resource_not_found')
  except ValueError as e:
   code=str(e)
   if code=='version_conflict':raise APIError(409,code)
   raise APIError(422,code if code in {'invalid_workspace_name','workspace_limit','unknown_member','last_admin_required','owner_role_implicit','invalid_session_role'}else'invalid_request')
 @app.get('/v1/workspaces')
 async def list_workspaces(request:Request):
  user=identity(request)
  return {'workspaces':access.list_workspaces(user['user_id']),'active_tenant_id':user['tenant_id']}
 @app.post('/v1/workspaces',status_code=201)
 async def create(body:CreateWorkspace,request:Request):
  user=identity(request,True)
  return {'workspace':execute(access.create_workspace,user['user_id'],body.name)}
 @app.post('/v1/workspaces/{tenant_id}/select')
 async def select(tenant_id:str,request:Request):
  user=identity(request,True)
  execute(access.switch,user['hash'],user['user_id'],tenant_id)
  with store.transaction() as db:
   reserved = db.execute("SELECT DISTINCT session_id FROM tracks WHERE auth_hash=? AND state='created'", (user['hash'],)).fetchall()
   db.execute("UPDATE tracks SET state='ended',lease_generation=lease_generation+1 WHERE auth_hash=? AND state='created'", (user['hash'],))
   for row in reserved: manager.refresh_session(db,row['session_id'])
  # Switching identity scope closes only the presenting credential's existing writers.
  for context in list(manager.connections.values()):
   if context.track.get('auth_hash')==user['hash']:await manager.stop_admission(context,'workspace_changed')
  current=identity(request)
  return auth_result({**current,'id':current['user_id']},current['csrf'])
 @app.get('/v1/workspaces/{tenant_id}/members')
 async def members(tenant_id:str,request:Request):
  if request.scope.get('query_string',b''):
   with store.lock:
    db=store.db;db.execute('BEGIN')
    try:
     user=identity(request);execute(access.require_admin,user['user_id'],tenant_id)
     options=parse_directory_request(request.query_params.multi_items(),APIError)
     if options is None:raise APIError(422,'invalid_directory_query')
     result=read_directory_page(db,'members',tenant_id,None,options,APIError)
     return JSONResponse(result,headers={'Cache-Control':'no-store'})
    finally:db.execute('ROLLBACK')
  user=identity(request);execute(access.require_admin,user['user_id'],tenant_id)
  return {'members':store.all('SELECT m.user_id,m.role,m.status,m.version,u.display_name FROM memberships m JOIN users u ON u.id=m.user_id WHERE m.tenant_id=? ORDER BY m.created',(tenant_id,))}
 @app.post('/v1/workspaces/{tenant_id}/members')
 async def update_member(tenant_id:str,body:MembershipChange,request:Request):
  user=identity(request,True)
  member=execute(access.set_member,user['user_id'],tenant_id,body.user_id,body.role,body.expected_version)
  for context in list(manager.connections.values()):
   problem=manager.authorization_problem(store.one('SELECT * FROM tracks WHERE id=?',(context.track['id'],)),context)
   if problem:await manager.stop_admission(context,problem)
  return {'member':member}
 @app.get('/v1/sessions/{session_id}/roles')
 async def roles(session_id:str,request:Request):
  if request.scope.get('query_string',b''):
   with store.lock:
    db=store.db;db.execute('BEGIN')
    try:
     user=identity(request)
     session=require_directory_owner(db,user,session_id,APIError,now=time.time())
     options=parse_directory_request(request.query_params.multi_items(),APIError)
     if options is None:raise APIError(422,'invalid_directory_query')
     result=read_directory_page(db,'roles',session['tenant_id'],session_id,options,APIError)
     return JSONResponse(result,headers={'Cache-Control':'no-store'})
    finally:db.execute('ROLLBACK')
  owner(request,session_id)
  return {'roles':store.all('SELECT user_id,role,revoked,version FROM session_roles WHERE session_id=? ORDER BY created',(session_id,))}
 @app.post('/v1/sessions/{session_id}/roles')
 async def change_role(session_id:str,body:SessionRole,request:Request):
  user,_=owner(request,session_id,True)
  result=execute(access.set_role,user['user_id'],user['tenant_id'],session_id,body.user_id,body.role,body.expected_version,body.revoked)
  for context in list(manager.connections.values()):
   if context.track['session_id']==session_id:
    problem=manager.authorization_problem(store.one('SELECT * FROM tracks WHERE id=?',(context.track['id'],)),context)
    if problem:await manager.stop_admission(context,problem)
  return {'role':result}
