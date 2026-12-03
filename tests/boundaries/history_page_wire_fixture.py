"""Emit synthetic memory/no-socket history pages, never launch any service or model."""
import importlib.util
import json
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
spec=importlib.util.spec_from_file_location('history_page_wire_fixture_memory',ROOT/'tests/api/test_history_pages.py')
fixture=importlib.util.module_from_spec(spec);spec.loader.exec_module(fixture)
case=fixture.HistoryPagesTests()
case.setUp()
try:
    case.many(245)
    first=case.page().json();pin=first['history_page']['version']
    requests=[{'page_size':20,'machine_after':'0','human_after':'0'}]
    pages=[first]
    next_request={'page_size':20,'machine_after':first['history_page']['machine_next'],'human_after':'0','history_version':pin}
    requests.append(next_request);pages.append(case.page(**next_request).json())
    next_request={**next_request,'human_after':first['history_page']['human_next']}
    requests.append(next_request);pages.append(case.page(**next_request).json())
    latest=first['latest_human_edit']
    last_machine=case.store.one("SELECT MAX(id)AS n FROM transcript_history WHERE session_id='session'AND segment_id='one'")['n']
    terminal={'page_size':20,'machine_after':str(last_machine),'human_after':str(latest['id']),'history_version':pin}
    requests.append(terminal);pages.append(case.page(**terminal).json())
    legacy=case.request('GET',case.base+'/segments/one/history').json()
    # Large legacy is intentionally rejected by modern bounded clients; small legacy still works.
    case.store.execute("INSERT INTO segments VALUES('small','session','track',0,1,'fixture small',NULL,1,1,1,'fixture-profile','pending')")
    small=case.request('GET',case.base+'/segments/small/history').json()
    print(json.dumps({'pages':pages,'requests':requests,'legacy_large':legacy,'legacy_small':small},ensure_ascii=False,separators=(',',':')))
finally:
    case.doCleanups()
