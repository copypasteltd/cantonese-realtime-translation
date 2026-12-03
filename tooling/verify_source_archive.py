"""Read one selected local ZIP as data. Never extracts, executes or downloads."""
from pathlib import Path
import argparse
import json
import os
import stat
import sys

ROOT=Path(__file__).resolve().parents[1]
if str(ROOT)not in sys.path:sys.path.insert(0,str(ROOT))
from tooling.supply_chain.source_files import SourceInputError,read_regular_bytes


def read_archive(path):
    path=Path(path)
    if (not path.is_absolute() or str(path).startswith(("\\\\","//"))
            or path.suffix.lower()!=".zip" or ".."in path.parts
            or any(ord(c)<32 for c in str(path))
            or any(":"in part for part in path.parts[1:])):
        raise SourceInputError("source_input_unsafe")
    # Archive budget is32MiB, larger than a source file. Validate/read bounded chunks
    # through the same checked chain/descriptor contract without unbounded read_bytes.
    from tooling.supply_chain.source_files import _chain,_metadata,_same_handle,_linked
    before=_chain(path)
    if before[-1].st_size>32*1024*1024:raise SourceInputError("source_input_budget")
    fd=os.open(path,os.O_RDONLY|getattr(os,"O_BINARY",0)|getattr(os,"O_NOFOLLOW",0)|getattr(os,"O_NONBLOCK",0))
    try:
        opened=os.fstat(fd)
        if _linked(opened)or not stat.S_ISREG(opened.st_mode)or not _same_handle(before[-1],opened):raise SourceInputError("source_input_changed")
        if opened.st_size>32*1024*1024:raise SourceInputError("source_input_budget")
        with os.fdopen(fd,"rb",closefd=False)as stream:raw=stream.read(32*1024*1024+1)
        after_fd=os.fstat(fd)
    finally:os.close(fd)
    after=_chain(path)
    if (_metadata(opened)!=_metadata(after_fd)or len(before)!=len(after)
            or _metadata(before[-1])!=_metadata(after[-1])or not _same_handle(after[-1],after_fd)
            or any((a.st_dev,a.st_ino,a.st_mode,getattr(a,"st_file_attributes",0))!=(b.st_dev,b.st_ino,b.st_mode,getattr(b,"st_file_attributes",0))for a,b in zip(before,after))
            or len(raw)!=opened.st_size):raise SourceInputError("source_input_changed")
    if len(raw)>32*1024*1024:raise SourceInputError("source_input_budget")
    return raw


class _Arguments(argparse.ArgumentParser):
    def error(self,message):raise SourceInputError()


def main(argv=None):
    try:
        parser=_Arguments(description="Source archive content integrity only; no extraction/authenticity/release claim.",allow_abbrev=False)
        parser.add_argument("--archive",required=True)
        parser.add_argument("--sha256",help="Optional independently retained expected archive digest")
        args=parser.parse_args(argv)
        from tooling.supply_chain.verify import verify_archive_bytes
        result=verify_archive_bytes(read_archive(args.archive),args.sha256)
        print(json.dumps(result,sort_keys=True,indent=2));return 0
    except Exception as failure:
        allowed={"source_input_invalid","source_input_unsafe","source_input_changed","source_input_budget",
                 "package_invalid","package_budget","package_digest","package_path","package_manifest","package_content","package_evidence"}
        code=getattr(failure,"code",None)
        if type(code)is not str or code not in allowed:code="package_invalid"
        print(json.dumps({"error":code,"product_acceptance":"not_evaluated"}),file=sys.stderr);return 2


if __name__=="__main__":raise SystemExit(main())
