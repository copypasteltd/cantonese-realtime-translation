"""Static code checks only: AST/JSON/XML/plist syntax; never imports product services."""
from pathlib import Path
import ast,json,plistlib,sys,os,xml.etree.ElementTree as ET
from native_literal_check import check_literals
ROOT=Path(__file__).resolve().parents[1]
IGNORE={'.git','.venv','.runtime','.data','__pycache__','dist','build','bin','obj','.gradle','.build','node_modules','evaluation-data','evaluation-inputs','corpora','.wheelhouse'}
issues=[];counts={'python':0,'json':0,'xml':0,'plist':0,'native_literal_only':0}
def sources():
    for current,dirs,files in os.walk(ROOT):
        dirs[:]=[x for x in dirs if x.lower() not in IGNORE]
        for name in files:yield Path(current)/name
for p in sources():
    try:
        if p.suffix=='.py':ast.parse(p.read_text(encoding='utf-8-sig'),filename=str(p));counts['python']+=1
        elif p.suffix in {'.cs','.swift','.kt'}:
            for issue in check_literals(p.read_text(encoding='utf-8-sig'),p.suffix):issues.append({'path':str(p.relative_to(ROOT)),**issue})
            counts['native_literal_only']+=1
        elif p.suffix=='.json':json.loads(p.read_text(encoding='utf-8-sig'));counts['json']+=1
        elif p.suffix in {'.xml','.xaml','.csproj','.manifest'}:ET.fromstring(p.read_text(encoding='utf-8-sig'));counts['xml']+=1
        elif p.suffix in {'.plist','.entitlements'}:plistlib.loads(p.read_bytes());counts['plist']+=1
    except Exception as e:issues.append({'path':str(p.relative_to(ROOT)),'error':str(e)})
print(json.dumps({'checks':'AST/structured files plus narrow native quoted-literal scan only; NOT native parsing/compilation or runtime initialization','counts':counts,'issues':issues},ensure_ascii=False,indent=2))
raise SystemExit(bool(issues))
