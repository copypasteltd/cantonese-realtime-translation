"""Finite keyset history pages. Caller holds an authorized read-only DB snapshot.
No application/store/model import, background work, retained snapshot or token state.
"""
import hashlib
import json
import re

MAX_ROW_ID=9007199254740991
MAX_PAGE_SIZE=20
MAX_PAGE_BYTES=8*1024*1024
_DECIMAL=re.compile(r"(?:0|[1-9][0-9]{0,15})\Z",re.ASCII)
_VERSION=re.compile(r"[a-f0-9]{64}\Z",re.ASCII)


def _cursor(value,fail):
    if type(value)is not str or _DECIMAL.fullmatch(value)is None:
        raise fail(422,'invalid_history_cursor')
    number=int(value)
    if number>MAX_ROW_ID:raise fail(422,'invalid_history_cursor')
    return number


def parse_history_request(page_size,machine_after,human_after,history_version,fail):
    if page_size is None:
        if any(value is not None for value in(machine_after,human_after,history_version)):
            raise fail(422,'history_page_size_required')
        return None
    if type(page_size)is not str or re.fullmatch(r'[1-9][0-9]*',page_size,flags=re.ASCII)is None or len(page_size)>2:
        raise fail(422,'invalid_history_page_size')
    size=int(page_size)
    if not 1<=size<=MAX_PAGE_SIZE:raise fail(422,'invalid_history_page_size')
    machine=_cursor('0'if machine_after is None else machine_after,fail)
    human=_cursor('0'if human_after is None else human_after,fail)
    if history_version is not None and(type(history_version)is not str or _VERSION.fullmatch(history_version)is None):
        raise fail(422,'invalid_history_version')
    if (machine or human)and history_version is None:raise fail(422,'history_version_required')
    return size,machine,human,history_version


def _row_id(value,fail):
    if type(value)is not int or not 0<=value<=MAX_ROW_ID:
        raise fail(413,'history_identifier_range')
    return value


def _machine(row):
    value=dict(row);value['segment_id']=value.get('segment_id',value['id'])
    value['is_final']=bool(value['is_final']);return value


def _collection(db,table,sid,seg,after,size,fail,*,machine):
    # Table is selected by internal constants only. All external values are parameters.
    if table not in('transcript_history','human_edits'):raise ValueError('invalid internal history table')
    if after and db.execute('SELECT 1 FROM '+table+' WHERE session_id=? AND segment_id=? AND id=?',(sid,seg,after)).fetchone()is None:
        raise fail(422,'history_cursor_not_found')
    rows=db.execute('SELECT * FROM '+table+' WHERE session_id=? AND segment_id=? AND id>? ORDER BY id LIMIT ?',
                    (sid,seg,after,size+1)).fetchall()
    for row in rows:_row_id(row['id'],fail)
    selected=rows[:size]
    following=str(selected[-1]['id'])if len(rows)>size else None
    previous=None
    if after:
        preceding=db.execute('SELECT id FROM '+table+' WHERE session_id=? AND segment_id=? AND id<=? ORDER BY id DESC LIMIT ?',
                             (sid,seg,after,size+1)).fetchall()
        for row in preceding:_row_id(row['id'],fail)
        previous=str(preceding[-1]['id'])if len(preceding)>size else'0'
    return ([_machine(row)if machine else dict(row)for row in selected],following,previous)


def read_history_page(db,current,sid,seg,options,fail):
    size,machine_after,human_after,requested_version=options
    current=_machine(current)
    high_machine=_row_id(db.execute('SELECT COALESCE(MAX(id),0)AS n FROM transcript_history WHERE session_id=? AND segment_id=?',(sid,seg)).fetchone()['n'],fail)
    latest=db.execute('SELECT * FROM human_edits WHERE session_id=? AND segment_id=? ORDER BY edit_version DESC LIMIT 1',(sid,seg)).fetchone()
    high_human=_row_id(db.execute('SELECT COALESCE(MAX(id),0)AS n FROM human_edits WHERE session_id=? AND segment_id=?',(sid,seg)).fetchone()['n'],fail)
    latest=dict(latest)if latest is not None else None
    if latest is not None:
        _row_id(latest['id'],fail)
        if type(latest['edit_version'])is not int or not 1<=latest['edit_version']<=2147483647:
            raise fail(413,'history_identifier_range')
    # No full-history digest: immutable append-only rows plus their high-water marks
    # and latest/current values bind this segment at one exact read snapshot.
    canonical=json.dumps({'session_id':sid,'segment_id':seg,'machine':current,
                          'machine_high_id':high_machine,'human_high_id':high_human,'latest_human_edit':latest},
                         ensure_ascii=False,sort_keys=True,separators=(',',':')).encode('utf-8')
    version=hashlib.sha256(canonical).hexdigest()
    if requested_version is not None and requested_version!=version:
        raise fail(409,'history_version_conflict')
    machine_rows,machine_next,machine_previous=_collection(db,'transcript_history',sid,seg,machine_after,size,fail,machine=True)
    human_rows,human_next,human_previous=_collection(db,'human_edits',sid,seg,human_after,size,fail,machine=False)
    result={'session_id':sid,'segment_id':seg,'machine':current,'history':machine_rows,'human_edits':human_rows,
            'edit_version':latest['edit_version']if latest else 0,'latest_human_edit':latest,
            'history_page':{'version':version,'page_size':size,'machine_after':str(machine_after),'human_after':str(human_after),
                            'machine_next':machine_next,'human_next':human_next,'machine_previous':machine_previous,'human_previous':human_previous}}
    payload=json.dumps(result,ensure_ascii=False,separators=(',',':')).encode('utf-8')
    if len(payload)>MAX_PAGE_BYTES:raise fail(413,'history_page_too_large')
    return result
