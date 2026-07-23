"""Small standard-library HTTP dashboard for AI Code Factory."""

from __future__ import annotations

import argparse
import html
import json
from collections import deque
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

from ai_code_factory.contracts import WorkerRecord
from ai_code_factory.ui.terminal import (
    elapsed_seconds,
    format_duration,
    load_worker_records,
)


def _inside(path: Path, roots: tuple[Path, ...]) -> bool:
    try:
        resolved = path.expanduser().resolve(strict=True)
    except (FileNotFoundError, OSError):
        return False
    return any(resolved == root or resolved.is_relative_to(root) for root in roots)


def _tail(path: Path, lines: int = 80) -> str:
    with path.open(encoding="utf-8", errors="replace") as handle:
        return "".join(deque(handle, maxlen=lines))


def _result_summary(record: WorkerRecord) -> dict[str, Any]:
    path = Path(record.result_file).expanduser()
    if not path.is_file():
        return {"exists": False, "status": "missing", "commit": None}
    try:
        with path.open(encoding="utf-8") as handle:
            result = json.load(handle)
    except (OSError, json.JSONDecodeError):
        return {"exists": True, "status": "invalid", "commit": None}
    if not isinstance(result, dict):
        return {"exists": True, "status": "invalid", "commit": None}
    return {
        "exists": True,
        "status": result.get("status", "unknown"),
        "commit": result.get("candidate_commit"),
    }


def _record_json(record: WorkerRecord, roots: tuple[Path, ...]) -> dict[str, Any]:
    value = record.to_dict()
    value["elapsed_seconds"] = elapsed_seconds(record)
    value["result"] = _result_summary(record)
    log_path = Path(record.log_file)
    value["log_tail"] = _tail(log_path) if _inside(log_path, roots) else ""
    value["log_available"] = _inside(log_path, roots)
    return value


def _page(records: list[dict[str, Any]], refresh: int) -> bytes:
    cards: list[str] = []
    for record in records:
        result = record["result"]
        commit = result["commit"] or "-"
        log_tail = record["log_tail"] or "No log available."
        cards.append(
            f"""<article>
<h2>{html.escape(str(record['worker_id']))}
 <span class="status {html.escape(str(record['status']))}">{html.escape(str(record['status']))}</span></h2>
<dl><dt>Task</dt><dd>{html.escape(str(record['task_id']))}</dd>
<dt>Runtime</dt><dd>{html.escape(str(record['runtime']))}</dd>
<dt>PID</dt><dd>{html.escape(str(record['pid'] or '-'))}</dd>
<dt>Elapsed</dt><dd>{format_duration(record['elapsed_seconds'])}</dd>
<dt>Result</dt><dd>{html.escape(str(result['status']))}</dd>
<dt>Commit</dt><dd><code>{html.escape(str(commit))}</code></dd></dl>
<pre>{html.escape(log_tail)}</pre>
</article>"""
        )
    body = "\n".join(cards) or "<p>No workers found.</p>"
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="refresh" content="{refresh}">
<title>AI Code Factory</title>
<style>
body{{font:15px system-ui,sans-serif;margin:2rem;max-width:1100px;background:#f6f7f9;color:#172033}}
header{{display:flex;justify-content:space-between;align-items:baseline}}
article{{background:white;border:1px solid #dce1e8;border-radius:10px;padding:1rem;margin:1rem 0}}
h2{{margin-top:0}} .status{{font-size:.75em;padding:.2em .5em;border-radius:1em;background:#e6e9ee}}
.running,.completed{{background:#d8f3dc}} .failed,.timeout{{background:#ffd7d7}}
dl{{display:grid;grid-template-columns:6rem 1fr;gap:.35rem}}dt{{font-weight:600}}dd{{margin:0}}
pre{{background:#101521;color:#e7edf7;padding:1rem;overflow:auto;max-height:20rem}}
</style></head><body><header><h1>AI Code Factory</h1>
<a href="/api/workers">JSON API</a></header>{body}</body></html>""".encode()


def create_server(
    state_path: str | Path,
    *,
    host: str = "127.0.0.1",
    port: int = 8080,
    log_root: str | Path | None = None,
    refresh: int = 3,
) -> ThreadingHTTPServer:
    """Create a read-only dashboard server without starting its event loop."""

    state_path = Path(state_path).expanduser().resolve()
    state_dir = state_path if state_path.is_dir() else state_path.parent
    roots = (
        (Path(log_root).expanduser().resolve(),)
        if log_root
        else (state_dir,)
    )

    class Handler(BaseHTTPRequestHandler):
        def _send(self, status: HTTPStatus, content_type: str, body: bytes) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
            parsed = urlsplit(self.path)
            try:
                records = load_worker_records(state_path)
            except (OSError, ValueError, json.JSONDecodeError) as exc:
                body = json.dumps({"error": str(exc)}).encode()
                self._send(HTTPStatus.INTERNAL_SERVER_ERROR, "application/json", body)
                return
            values = [_record_json(record, roots) for record in records]
            if parsed.path == "/":
                self._send(HTTPStatus.OK, "text/html; charset=utf-8", _page(values, refresh))
            elif parsed.path == "/api/workers":
                body = json.dumps(
                    {"workers": values}, ensure_ascii=False, sort_keys=True
                ).encode()
                self._send(HTTPStatus.OK, "application/json; charset=utf-8", body)
            elif parsed.path == "/api/logs":
                worker_id = parse_qs(parsed.query).get("worker_id", [""])[0]
                match = next((item for item in values if item["worker_id"] == worker_id), None)
                if match is None:
                    self._send(HTTPStatus.NOT_FOUND, "application/json", b'{"error":"worker not found"}')
                elif not match["log_available"]:
                    self._send(HTTPStatus.FORBIDDEN, "application/json", b'{"error":"log path not allowed"}')
                else:
                    body = json.dumps({"worker_id": worker_id, "tail": match["log_tail"]}).encode()
                    self._send(HTTPStatus.OK, "application/json; charset=utf-8", body)
            else:
                self._send(HTTPStatus.NOT_FOUND, "text/plain; charset=utf-8", b"Not found\n")

        def log_message(self, format: str, *args: object) -> None:
            return

    return ThreadingHTTPServer((host, port), Handler)


def serve(
    state_path: str | Path,
    *,
    host: str = "127.0.0.1",
    port: int = 8080,
    log_root: str | Path | None = None,
    refresh: int = 3,
) -> None:
    """Serve the dashboard until interrupted."""

    server = create_server(
        state_path, host=host, port=port, log_root=log_root, refresh=refresh
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Serve the AI Code Factory dashboard")
    parser.add_argument("state", help="run directory or worker state JSON")
    parser.add_argument("--host", default="127.0.0.1", help="bind address")
    parser.add_argument("--port", type=int, default=8080, help="bind port")
    parser.add_argument("--log-root", help="only serve logs below this directory")
    parser.add_argument("--refresh", type=int, default=3, help="page refresh interval")
    args = parser.parse_args(argv)
    serve(
        args.state,
        host=args.host,
        port=args.port,
        log_root=args.log_root,
        refresh=args.refresh,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
