"""Run only this worker on its private fixed loopback endpoint."""
from __future__ import annotations


def main():
    import os
    if os.environ.get('CANTO_RUNTIME_AUTHORIZED') != '1':
        raise SystemExit('CODE BUILD ONLY: model services remain stopped until explicit user authorization.')
    import logging
    import uvicorn
    # Disable request logging: query strings, audio, transcripts and keys never belong in logs.
    logging.getLogger("httpx").setLevel(logging.CRITICAL)
    logging.getLogger("httpcore").setLevel(logging.CRITICAL)
    uvicorn.run("inference_worker.app:app", host="127.0.0.1", port=18931,
                workers=1, access_log=False, log_level="warning")


if __name__ == "__main__":
    main()
