"""Independent finite paging specification oracle, not execution of any client parser."""
from copy import deepcopy
import re

MAX_SAFE=9007199254740991
PAGE_KEYS={'version','page_size','machine_after','human_after','machine_next','human_next','machine_previous','human_previous'}


def cursor(value):
    if type(value)is not str or re.fullmatch(r'0|[1-9][0-9]{0,15}',value,flags=re.ASCII)is None or int(value)>MAX_SAFE:
        raise ValueError('invalid_cursor')
    return int(value)


def effective_baseline(value):
    latest=value.get('latest_human_edit')if 'history_page'in value else(value.get('human_edits')or[None])[-1]
    machine=value['machine']
    return {'edit_version':value['edit_version'],
            'source_text':latest['source_text']if latest and latest['source_text']is not None else machine['source_text'],
            'translated_text':latest['translated_text']if latest and latest['translated_text']is not None else(machine.get('translated_text')or'')}


def validate_page(value,sid,seg,request=None):
    if type(value)is not dict or value.get('session_id')!=sid or value.get('segment_id')!=seg:
        raise ValueError('scope')
    if value.get('machine',{}).get('segment_id')!=seg or value['machine'].get('id')!=seg:
        raise ValueError('machine_scope')
    page=value.get('history_page')
    if type(page)is not dict or set(page)!=PAGE_KEYS:raise ValueError('page_metadata')
    if type(page['version'])is not str or re.fullmatch('[a-f0-9]{64}',page['version'])is None:raise ValueError('pin')
    if type(page['page_size'])is not int or not 1<=page['page_size']<=20:raise ValueError('page_size')
    if request:
        if request.get('history_version')is not None and page['version']!=request['history_version']:raise ValueError('pin')
        for key in('page_size','machine_after','human_after'):
            if page[key]!=request.get(key,20 if key=='page_size'else'0'):raise ValueError('request_echo')
    version=value.get('edit_version');latest=value.get('latest_human_edit')
    if type(version)is not int or not 0<=version<=2147483647:raise ValueError('edit_version')
    if version==0:
        if latest is not None:raise ValueError('latest')
    elif type(latest)is not dict or latest.get('edit_version')!=version or latest.get('session_id')!=sid or latest.get('segment_id')!=seg:
        raise ValueError('latest')
    for kind,field in(('machine','history'),('human','human_edits')):
        after=cursor(page[kind+'_after']);rows=value.get(field)
        if type(rows)is not list or len(rows)>page['page_size']:raise ValueError('page_rows')
        ids=[];last_version=None
        for row in rows:
            row_id=row.get('id')
            if type(row_id)is not int or not after<row_id<=MAX_SAFE or ids and row_id<=ids[-1]:raise ValueError('row_order')
            if row.get('session_id')!=sid or row.get('segment_id')!=seg:raise ValueError('row_scope')
            ids.append(row_id)
            if kind=='human':
                actual=row.get('edit_version')
                if type(actual)is not int or not 1<=actual<=version or last_version is not None and actual!=last_version+1:
                    raise ValueError('human_order')
                if after==0 and last_version is None and actual!=1:raise ValueError('human_start')
                last_version=actual
        following=page[kind+'_next'];previous=page[kind+'_previous']
        if following is not None:
            next_id=cursor(following)
            if len(rows)!=page['page_size']or not ids or next_id!=ids[-1]:raise ValueError('next')
        if previous is not None:
            if not after or not cursor(previous)<after:raise ValueError('previous')
        elif after:raise ValueError('previous_missing')
    return deepcopy(value)


def keyset_page(rows,after='0',size=20):
    """Independent list-index oracle; server uses SQL keyset LIMIT lookahead."""
    previous=[r for r in rows if r['id']<=cursor(after)]
    rest=[r for r in rows if r['id']>cursor(after)]
    selected=rest[:size]
    return deepcopy(selected),str(selected[-1]['id'])if len(rest)>size else None,(None if not previous else str(previous[-size-1]['id'])if len(previous)>size else'0')


class HistoryPageReference:
    def __init__(self):
        self.identity=0;self.serial=0;self.session=None;self.segment=None;self.page=None;self.baseline=None;self.draft=None;self.requires_reload=False
    def select(self,session,segment):
        self.identity+=1;self.serial+=1;self.session=session;self.segment=segment;self.page=None;self.baseline=None;self.draft=None;self.requires_reload=False
    def ticket(self):return self.identity,self.serial,self.session,self.segment
    def load(self,value):
        parsed=validate_page(value,self.session,self.segment)
        self.serial+=1;self.page=parsed;self.baseline=effective_baseline(parsed);self.draft={**self.baseline,'reason':''};self.requires_reload=False
    def navigate(self,value,request,ticket=None):
        if ticket is not None and ticket!=self.ticket():return False
        if self.requires_reload or self.page is None:raise ValueError('reload_required')
        parsed=validate_page(value,self.session,self.segment,request)
        if parsed['history_page']['version']!=self.page['history_page']['version']or effective_baseline(parsed)!=self.baseline:
            raise ValueError('pin')
        self.page=parsed;return True
    def rejected(self,status,ticket=None):
        if ticket is not None and ticket!=self.ticket():return False
        if status==409:self.requires_reload=True;return True
        if status in(401,403,404,410):self.select(None,None);return True
        return False
