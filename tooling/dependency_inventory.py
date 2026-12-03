"""Inventory fixed repository declarations only. Never installs or imports dependencies."""
from pathlib import Path
import argparse
import json
import os
import sys
import tempfile

ROOT=Path(__file__).resolve().parents[1]
if str(ROOT)not in sys.path:sys.path.insert(0,str(ROOT))
from tooling.supply_chain.source_files import SourceInputError,read_regular_bytes

OUTPUT="artifacts/dependency-inventory.json"


def canonical_bytes(value):
    return (json.dumps(value,ensure_ascii=False,sort_keys=True,indent=2,allow_nan=False)+"\n").encode("utf-8")


def build_inventory(root):
    from tooling.supply_chain.declarations import MANIFEST_PATHS,inventory_documents
    documents={};total=0
    for name in MANIFEST_PATHS:
        raw=read_regular_bytes(root,name,max_bytes=128*1024);total+=len(raw)
        if total>1024*1024:raise SourceInputError("source_input_budget")
        try:documents[name]=raw.decode("utf-8","strict")
        except UnicodeError:raise SourceInputError()from None
    return inventory_documents(documents)


def write_inventory(root,value):
    root=Path(root);directory=root/"artifacts"
    if not root.is_absolute() or str(root).startswith(("\\\\","//")):
        raise SourceInputError("source_input_unsafe")
    for parent in (directory,*directory.parents):
        info=parent.lstat()
        if not parent.is_dir() or parent.is_symlink() or (getattr(info,"st_file_attributes",0)&0x400):
            raise SourceInputError("source_input_unsafe")
    if not directory.is_dir() or directory.is_symlink() or (hasattr(directory,"is_junction")and directory.is_junction()):
        raise SourceInputError("source_input_unsafe")
    target=directory/"dependency-inventory.json"
    # Existing output must also be a stable, regular, nonlinked file.
    if target.exists() or target.is_symlink():read_regular_bytes(root,OUTPUT)
    fd,name=tempfile.mkstemp(prefix=".dependency-inventory-",suffix=".tmp",dir=directory)
    try:
        with os.fdopen(fd,"wb")as stream:
            stream.write(canonical_bytes(value));stream.flush();os.fsync(stream.fileno())
        os.replace(name,target)
    finally:
        try:os.unlink(name)
        except FileNotFoundError:pass


class _Arguments(argparse.ArgumentParser):
    def error(self,message):raise SourceInputError()


def main(argv=None):
    try:
        parser=_Arguments(description="Declared dependency inventory only; no installs, runtime or security/license audit.",allow_abbrev=False)
        parser.add_argument("--check",action="store_true",help="Check existing inventory against fixed source declarations")
        args=parser.parse_args(argv)
        value=build_inventory(ROOT)
        if args.check:
            if read_regular_bytes(ROOT,OUTPUT)!=canonical_bytes(value):raise SourceInputError("source_input_changed")
        else:write_inventory(ROOT,value)
        print(json.dumps({"kind":value["kind"],"source_files":len(value["files"]),"declared_components":len(value["components"]),
                          "conflicts":len(value["conflicts"]),"diagnostics":len(value["diagnostics"]),
                          "mode":"check"if args.check else"generate","product_acceptance":"not_evaluated",
                          "security_or_license_audit":False},sort_keys=True))
        return 0
    except Exception as failure:
        allowed={"source_input_invalid","source_input_unsafe","source_input_changed","source_input_budget",
                 "declaration_invalid","declaration_budget","declaration_path"}
        code=getattr(failure,"code",None)
        if type(code)is not str or code not in allowed:code="dependency_inventory_invalid"
        print(json.dumps({"error":code,"product_acceptance":"not_evaluated"}),file=sys.stderr);return 2


if __name__=="__main__":raise SystemExit(main())
