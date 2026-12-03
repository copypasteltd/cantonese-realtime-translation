"""Pure exact-lock/offline-wheel planning. No filesystem, imports or package resolution."""
import hashlib
import re

LOCKS=("requirements.lock","requirements-inference.lock")
_NAME=re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}\Z")
_VERSION=re.compile(r"[0-9]{1,6}(?:\.[0-9]{1,6}){0,5}\Z")
_SHA=re.compile(r"[a-f0-9]{64}\Z")
_MAX_WHEEL=512*1024*1024


class InstallPlanError(ValueError):
    def __init__(self,code="install_plan_invalid"):
        allowed={"install_plan_invalid","install_lock_invalid","install_lock_conflict","install_manifest_invalid","install_manifest_pending","install_manifest_stale","install_artifacts_incomplete","install_target_mismatch","install_budget"}
        self.code=code if type(code)is str and code in allowed else"install_plan_invalid"
        super().__init__(self.code)


def normalized_name(value):
    if type(value)is not str or not _NAME.fullmatch(value):raise InstallPlanError()
    return re.sub(r"[-_.]+","-",value).lower()


def _lock(text,path):
    if type(text)is not str or len(text.encode('utf-8'))>128*1024:raise InstallPlanError('install_budget')
    result={}
    for index,line in enumerate(text.splitlines(),1):
        if path==LOCKS[1]and index==1 and line=='-r requirements.lock':continue
        if not line.strip()or line.startswith('#'):continue
        match=re.fullmatch(r"([A-Za-z0-9][A-Za-z0-9._-]{0,127})==([0-9.]{1,64})",line)
        if not match or not _VERSION.fullmatch(match[2]):raise InstallPlanError('install_lock_invalid')
        name=normalized_name(match[1])
        if name in result:raise InstallPlanError('install_lock_conflict')
        result[name]=match[2]
    if not result or len(result)>256:raise InstallPlanError('install_lock_invalid')
    if path==LOCKS[1]and not text.startswith('-r requirements.lock\n')and not text.startswith('-r requirements.lock\r\n'):
        raise InstallPlanError('install_lock_invalid')
    return result


def exact_packages(documents,profile):
    if type(documents)is not dict or set(documents)!=set(LOCKS)or type(profile)is not str or profile not in {'control','inference'}:raise InstallPlanError()
    base=_lock(documents[LOCKS[0]],LOCKS[0]);inference=_lock(documents[LOCKS[1]],LOCKS[1])
    for name,version in inference.items():
        if name in base and base[name]!=version:raise InstallPlanError('install_lock_conflict')
    return dict(sorted((base if profile=='control'else{**base,**inference}).items()))


def _wheel_name(name,version,filename):
    if type(filename)is not str or len(filename)>240 or any(c in filename for c in '/\\:')or not filename.endswith('.whl'):return False
    parts=filename[:-4].split('-')
    if len(parts)not in (5,6):return False
    distribution,declared=parts[:2]
    if not re.fullmatch(r'[A-Za-z0-9_]+',distribution)or normalized_name(distribution)!=name or declared!=version:return False
    if len(parts)==6 and not re.fullmatch(r'[0-9][A-Za-z0-9_]*',parts[2]):return False
    python,abi,platform=parts[-3:]
    if platform=='any':return python in {'py3','py2.py3'}and abi=='none'
    return platform=='win_amd64'and python=='cp312'and abi in {'cp312','abi3','none'}


def validate_manifest(document,documents,profile):
    packages=exact_packages(documents,profile)
    if type(document)is not dict or set(document)!={'schema_version','approval','target','lock_sha256','wheels'}:raise InstallPlanError('install_manifest_invalid')
    if type(document['schema_version'])is not int or document['schema_version']!=1:raise InstallPlanError('install_manifest_invalid')
    if document['approval']!='operator-reviewed':raise InstallPlanError('install_manifest_pending')
    if type(document['target'])is not dict or document['target']!={'os':'windows','arch':'amd64','python':'cp312'}:raise InstallPlanError('install_target_mismatch')
    pins=document['lock_sha256']
    if type(pins)is not dict or set(pins)!=set(LOCKS):raise InstallPlanError('install_manifest_invalid')
    for path in LOCKS:
        pin=pins[path]
        if type(pin)is not str or not _SHA.fullmatch(pin)or pin!=hashlib.sha256(documents[path].encode('utf-8')).hexdigest():raise InstallPlanError('install_manifest_stale')
    rows=document['wheels']
    if type(rows)is not list or not 1<=len(rows)<=256:raise InstallPlanError('install_manifest_invalid')
    wheels={};filenames=set();total=0
    for row in rows:
        if type(row)is not dict or set(row)!={'name','version','filename','bytes','sha256'}:raise InstallPlanError('install_manifest_invalid')
        try:name=normalized_name(row['name'])
        except InstallPlanError:raise InstallPlanError('install_manifest_invalid')from None
        if name!=row['name']or name in wheels or type(row['version'])is not str or not _VERSION.fullmatch(row['version']):raise InstallPlanError('install_manifest_invalid')
        if not _wheel_name(name,row['version'],row['filename'])or row['filename'].casefold()in filenames:raise InstallPlanError('install_manifest_invalid')
        if type(row['bytes'])is not int or not 1<=row['bytes']<=_MAX_WHEEL:raise InstallPlanError('install_budget')
        if type(row['sha256'])is not str or not _SHA.fullmatch(row['sha256'])or row['sha256']=='0'*64:raise InstallPlanError('install_manifest_invalid')
        filenames.add(row['filename'].casefold());total+=row['bytes']
        if total>2*1024*1024*1024:raise InstallPlanError('install_budget')
        wheels[name]=dict(row)
    # Exactly the selected lock set. No optional extras/implicit downloads or transitive resolver.
    if set(wheels)!=set(packages)or any(wheels[name]['version']!=version for name,version in packages.items()):raise InstallPlanError('install_artifacts_incomplete')
    return [wheels[name]for name in sorted(wheels)]


def plan(documents,profile='control',manifest=None):
    packages=exact_packages(documents,profile)
    wheels=validate_manifest(manifest,documents,profile)if manifest is not None else[]
    return {'schema_version':1,'phase':'offline-install-plan','profile':profile,
            'target':{'os':'windows','arch':'amd64','python':'cp312'},
            'lock_sha256':{p:hashlib.sha256(documents[p].encode('utf-8')).hexdigest()for p in LOCKS},
            'packages':[{'name':n,'version':v}for n,v in packages.items()],
            'artifact_manifest_validated':bool(wheels),'artifact_bytes_verified':False,
            'install_ready':False,'missing':['installation_authorization','verified_local_wheel_bytes']+([]if wheels else['operator_reviewed_artifact_manifest']),
            'network_fallback':False,'dependency_resolution':False,'license_verified':False,'vulnerabilities_checked':False,
            'product_acceptance':'not_evaluated'}


def hashed_requirements(wheels):
    if type(wheels)is not list or not wheels:raise InstallPlanError('install_artifacts_incomplete')
    # Call only on validate_manifest output; independently constrain printable fields.
    lines=[]
    for row in wheels:
        name=normalized_name(row.get('name'))
        version=row.get('version');digest=row.get('sha256')
        if type(version)is not str or not _VERSION.fullmatch(version)or type(digest)is not str or not _SHA.fullmatch(digest):raise InstallPlanError('install_manifest_invalid')
        lines.append(name+'=='+version+' --hash=sha256:'+digest)
    return '\n'.join(sorted(lines))+'\n'
