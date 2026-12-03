"""Deterministic source/static ZIP construction from already selected byte snapshots."""
import hashlib
import io
import json
import re
import stat
import unicodedata
import zipfile

SCOPE="source + independently built Web/extension static code, no live service or model"
REGISTRY="fixed-source-declarations-v1"
MANIFEST="CODE_BASELINE_MANIFEST.json"
_RESERVED=re.compile(r"(?:con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\..*)?",re.I)


class PackageBuildError(ValueError):
    def __init__(self,code="package_build_invalid"):
        self.code=code if type(code)is str and code in {"package_build_invalid","package_build_budget"}else"package_build_invalid"
        super().__init__(self.code)


def _safe_name(value):
    if (type(value)is not str or not value or len(value.encode("utf-8","strict"))>512
            or value.startswith("/") or any(c in value for c in "\\:")
            or any(unicodedata.category(c).startswith("C")for c in value)):
        raise PackageBuildError()
    parts=value.split("/")
    if len(parts)>16 or any(not part or part in {".",".."}or len(part.encode("utf-8"))>180
            or part.endswith(("."," "))or _RESERVED.fullmatch(part)
            or any(c in part for c in '<>"|?*')for part in parts):raise PackageBuildError()
    if unicodedata.normalize("NFC",value)!=value:raise PackageBuildError()
    return value.casefold()


def _canonical(value):
    return (json.dumps(value,ensure_ascii=False,sort_keys=True,indent=2,allow_nan=False)+"\n").encode("utf-8")


def zip_bytes(entries):
    if type(entries)is not dict or not 1<=len(entries)<=2000:raise PackageBuildError("package_build_budget")
    total=0;seen=set()
    for name,data in entries.items():
        try:key=_safe_name(name)
        except (UnicodeError,ValueError,TypeError):raise PackageBuildError()from None
        if key in seen or type(data)is not bytes:raise PackageBuildError()
        seen.add(key);total+=len(data)
        if len(data)>8*1024*1024 or total>64*1024*1024:raise PackageBuildError("package_build_budget")
    output=io.BytesIO()
    with zipfile.ZipFile(output,"w",compression=zipfile.ZIP_DEFLATED,compresslevel=7)as archive:
        for name in sorted(entries):
            info=zipfile.ZipInfo(name,date_time=(1980,1,1,0,0,0))
            info.create_system=3;info.external_attr=(stat.S_IFREG|0o644)<<16
            info.compress_type=zipfile.ZIP_DEFLATED;info.extra=b"";info.comment=b""
            archive.writestr(info,entries[name],compress_type=zipfile.ZIP_DEFLATED,compresslevel=7)
    value=output.getvalue()
    if len(value)>32*1024*1024:raise PackageBuildError("package_build_budget")
    return value


def build_source_archive(files,version):
    if type(version)is not str or not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+",version)or len(version)>64:raise PackageBuildError()
    if type(files)is not dict or not 1<=len(files)<=1999 or MANIFEST in files:raise PackageBuildError()
    required={"README.md","AGENTS.md","package.json","artifacts/dependency-inventory.json","artifacts/code-check/summary.json"}
    if not required<=files.keys():raise PackageBuildError()
    # Validate paths/types before constructing JSON, including casefold aliases of manifest.
    seen={MANIFEST.casefold()}
    for name,payload in files.items():
        try:key=_safe_name(name)
        except (UnicodeError,ValueError,TypeError):raise PackageBuildError()from None
        if key in seen or type(payload)is not bytes:raise PackageBuildError()
        seen.add(key)
    records=[{"path":name,"bytes":len(files[name]),"sha256":hashlib.sha256(files[name]).hexdigest()}for name in sorted(files)]
    pointers={key:{"path":name,"sha256":hashlib.sha256(files[name]).hexdigest()}for key,name in (
        ("dependencies","artifacts/dependency-inventory.json"),("code_check","artifacts/code-check/summary.json"))}
    manifest={"schema_version":2,"version":version+"-code-baseline","phase":"CODE BUILD ONLY",
              "production_ready":False,"native_compilation_verified":False,"runtime_acceptance_verified":False,
              "scope":SCOPE,"files":records,"provenance":{**pointers,"registry":REGISTRY}}
    payload=_canonical(manifest)
    if len(payload)>2*1024*1024:raise PackageBuildError("package_build_budget")
    return zip_bytes({**{"product/"+name:value for name,value in files.items()},"product/"+MANIFEST:payload})
