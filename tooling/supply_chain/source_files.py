"""Bounded regular-file reads under an explicit source root; no discovery/execution."""
from pathlib import Path
import os
import re
import stat
import unicodedata

MAX_SOURCE_BYTES = 8 * 1024 * 1024
_RESERVED = re.compile(r"(?:con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\..*)?", re.I)


class SourceInputError(ValueError):
    def __init__(self, code="source_input_invalid"):
        self.code = code if type(code) is str and code in {"source_input_invalid", "source_input_unsafe", "source_input_changed", "source_input_budget"} else "source_input_invalid"
        super().__init__(self.code)


def _linked(info):
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info,"st_file_attributes",0) & 0x400)


def _metadata(info):
    return (info.st_dev,info.st_ino,info.st_mode,info.st_nlink,info.st_size,info.st_mtime_ns,info.st_ctime_ns,getattr(info,"st_file_attributes",0))


def _same_handle(a,b):
    left,right=list(_metadata(a)),list(_metadata(b))
    if os.name=="nt":
        # Cross-API-only exceptions; full same-source pre/post metadata remains checked.
        mask=stat.S_IXUSR|stat.S_IXGRP|stat.S_IXOTH
        left[2]&=~mask;right[2]&=~mask
        return left[:6]+left[7:]==right[:6]+right[7:]
    return left==right


def _chain(path):
    current=Path(path.anchor);paths=[current]
    for part in path.parts[1:]:
        current=current/part;paths.append(current)
    facts=[]
    for index,value in enumerate(paths):
        info=os.lstat(value)
        if _linked(info) or not (stat.S_ISREG(info.st_mode) if index==len(paths)-1 else stat.S_ISDIR(info.st_mode)):
            raise SourceInputError("source_input_unsafe")
        facts.append(info)
    return facts


def read_regular_bytes(root,relative,*,max_bytes=MAX_SOURCE_BYTES):
    """No URI/includes/globs. Parent and file links are refused before opening."""
    try:
        if type(max_bytes)is not int or not 1<=max_bytes<=MAX_SOURCE_BYTES:
            raise SourceInputError("source_input_budget")
        root=Path(root)
        if (not root.is_absolute() or str(root).startswith(("\\\\","//")) or ".." in root.parts
                or type(relative)is not str or not relative or len(relative.encode("utf-8"))>512
                or any(unicodedata.category(c).startswith("C") for c in relative)
                or any(c in relative for c in "\\:") or relative.startswith("/")
                or any(part in {"",".",".."} or part.endswith(("."," ")) or _RESERVED.fullmatch(part)
                    or any(c in part for c in '<>"|?*') for part in relative.split("/"))):
            raise SourceInputError("source_input_unsafe")
        target=root.joinpath(*relative.split("/"))
        before=_chain(target)
        if before[-1].st_size>max_bytes:raise SourceInputError("source_input_budget")
        fd=os.open(target,os.O_RDONLY|getattr(os,"O_BINARY",0)|getattr(os,"O_NOFOLLOW",0)|getattr(os,"O_NONBLOCK",0))
        try:
            opened=os.fstat(fd)
            if not stat.S_ISREG(opened.st_mode) or _linked(opened) or not _same_handle(before[-1],opened):
                raise SourceInputError("source_input_changed")
            if opened.st_size>max_bytes:raise SourceInputError("source_input_budget")
            with os.fdopen(fd,"rb",closefd=False)as stream:payload=stream.read(max_bytes+1)
            after_fd=os.fstat(fd)
        finally:os.close(fd)
        after=_chain(target)
        if (len(after)!=len(before) or _metadata(opened)!=_metadata(after_fd)
                or _metadata(before[-1])!=_metadata(after[-1]) or not _same_handle(after[-1],after_fd)
                or any((a.st_dev,a.st_ino,a.st_mode,getattr(a,"st_file_attributes",0))!=(b.st_dev,b.st_ino,b.st_mode,getattr(b,"st_file_attributes",0))for a,b in zip(before,after))
                or len(payload)!=opened.st_size):raise SourceInputError("source_input_changed")
        if len(payload)>max_bytes:raise SourceInputError("source_input_budget")
        return payload
    except SourceInputError:raise
    except (ValueError,TypeError,OSError,UnicodeError,OverflowError):raise SourceInputError()from None
