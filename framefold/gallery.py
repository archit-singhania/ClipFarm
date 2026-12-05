"""Read-only loopback gallery with byte ranges for native video seeking."""
import argparse
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import re
import signal

from .storage import ROOT


class GalleryHandler(SimpleHTTPRequestHandler):
    def send_head(self):
        self.remaining = None
        port = self.server.server_port
        if self.headers.get("Host") not in {f"127.0.0.1:{port}", f"localhost:{port}"}:
            self.send_error(403, "Open the local gallery address.")
            return None
        root = Path(self.directory).resolve()
        path = Path(self.translate_path(self.path)).resolve()
        if path.is_dir():
            path /= "index.html"
        if not path.is_relative_to(root):
            self.send_error(404)
            return None
        relative = path.relative_to(root)
        if (any(part.startswith(".") for part in relative.parts)
                or path.name.startswith(("batch-state", "verification-progress"))
                or not path.is_file()):
            self.send_error(404)
            return None
        try:
            stream = path.open("rb")
        except OSError:
            self.send_error(404)
            return None
        size = path.stat().st_size
        start, end, status = 0, size-1, 200
        header = self.headers.get("Range")
        if header:
            match = re.fullmatch(r"bytes=(\d*)-(\d*)", header.strip(), re.I)
            valid = match and (match[1] or match[2]) and size > 0
            if valid:
                if match[1]:
                    start = int(match[1])
                    end = min(size-1, int(match[2])) if match[2] else size-1
                    valid = 0 <= start <= end < size
                else:
                    suffix = int(match[2])
                    valid = suffix > 0
                    start = max(0, size-suffix)
            if not valid:
                stream.close()
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return None
            status = 206
        self.send_response(status)
        self.send_header("Content-Type", self.guess_type(str(path)))
        self.send_header("Content-Length", str(max(0, end-start+1)))
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Last-Modified", self.date_time_string(path.stat().st_mtime))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        if status == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.end_headers()
        stream.seek(start)
        self.remaining = max(0, end-start+1)
        return stream

    def copyfile(self, source, outputfile):
        try:
            while self.remaining:
                chunk = source.read(min(65536, self.remaining))
                if not chunk:
                    break
                outputfile.write(chunk)
                self.remaining -= len(chunk)
        except (BrokenPipeError, ConnectionResetError):
            pass  # A media player can abandon a range when the viewer seeks.


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8877)
    parser.add_argument("--directory", type=Path, default=ROOT / "exports/cartoon-100")
    args = parser.parse_args()
    directory = args.directory.resolve()
    if not (directory / "index.html").is_file():
        parser.error("Choose a finished gallery containing index.html.")
    previous = signal.getsignal(signal.SIGTERM)
    def stop(signum, frame):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, stop)
    try:
        with ThreadingHTTPServer(("127.0.0.1", args.port), partial(GalleryHandler, directory=str(directory))) as server:
            print(f"ClipFarm gallery · http://127.0.0.1:{server.server_port}", flush=True)
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass
    finally:
        signal.signal(signal.SIGTERM, previous)


if __name__ == "__main__":
    main()
