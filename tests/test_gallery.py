from functools import partial
from http.server import ThreadingHTTPServer
from pathlib import Path
import tempfile
import threading
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from framefold.gallery import GalleryHandler


class QuietGallery(GalleryHandler):
    def log_message(self, *args):
        pass


class GalleryRanges(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory()
        cls.root = Path(cls.temporary.name)/"gallery"
        cls.root.mkdir()
        cls.data = bytes(range(64))
        (cls.root/"clip.mp4").write_bytes(cls.data)
        (cls.root/"index.html").write_text("<h1>Gallery</h1>")
        (cls.root/"empty.txt").touch()
        (cls.root/".hidden").write_text("private")
        (cls.root/"batch-state.json").write_text("private")
        (cls.root.parent/"outside").write_text("private")
        (cls.root/"linked.txt").symlink_to(cls.root.parent/"outside")
        cls.server = ThreadingHTTPServer(("127.0.0.1",0), partial(QuietGallery, directory=str(cls.root)))
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = f"http://127.0.0.1:{cls.server.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join()
        cls.temporary.cleanup()

    def fetch(self, path="/clip.mp4", headers=None, method="GET"):
        with urlopen(Request(self.base+path, headers=headers or {}, method=method), timeout=5) as response:
            return response.status, response.headers, response.read()

    def test_full_file_and_head(self):
        status, headers, body = self.fetch()
        self.assertEqual((status,body),(200,self.data))
        self.assertEqual(headers["Accept-Ranges"], "bytes")
        self.assertEqual(self.fetch(method="HEAD")[2],b"")
        self.assertEqual(self.fetch(method="HEAD")[1]["Content-Length"],"64")

    def test_bounded_range_is_exact(self):
        status, headers, body = self.fetch(headers={"Range":"bytes=10-19"})
        self.assertEqual((status,body),(206,self.data[10:20]))
        self.assertEqual(headers["Content-Range"],"bytes 10-19/64")
        self.assertEqual(headers["Content-Length"],"10")

    def test_open_and_suffix_ranges(self):
        self.assertEqual(self.fetch(headers={"Range":"bytes=60-"})[2],self.data[60:])
        self.assertEqual(self.fetch(headers={"Range":"bytes=-8"})[2],self.data[-8:])
        self.assertEqual(self.fetch(headers={"Range":"bytes=-100"})[2],self.data)

    def test_range_end_is_clamped(self):
        status, headers, body = self.fetch(headers={"Range":"bytes=60-100"})
        self.assertEqual((status,body),(206,self.data[60:]))
        self.assertEqual(headers["Content-Range"],"bytes 60-63/64")

    def test_invalid_and_unsatisfiable_ranges(self):
        for value in ("bytes=64-", "bytes=20-10", "bytes=-0", "bytes=-", "bytes=0-2,4-6", "invalid"):
            with self.subTest(value=value), self.assertRaises(HTTPError) as failure:
                self.fetch(headers={"Range":value})
            self.assertEqual(failure.exception.code,416)
            self.assertEqual(failure.exception.headers["Content-Range"],"bytes */64")

    def test_range_head_has_no_body(self):
        status, headers, body = self.fetch(headers={"Range":"bytes=10-19"},method="HEAD")
        self.assertEqual((status,headers["Content-Length"],body),(206,"10",b""))

    def test_empty_file(self):
        self.assertEqual(self.fetch("/empty.txt")[2],b"")
        with self.assertRaises(HTTPError) as failure:
            self.fetch("/empty.txt",{"Range":"bytes=0-0"})
        self.assertEqual(failure.exception.code,416)

    def test_gallery_index_and_private_paths(self):
        self.assertIn(b"Gallery",self.fetch("/")[2])
        for path in ("/.hidden","/batch-state.json","/linked.txt","/../outside"):
            with self.subTest(path=path),self.assertRaises(HTTPError) as failure:
                self.fetch(path)
            self.assertEqual(failure.exception.code,404)

    def test_foreign_host_and_mutations_rejected(self):
        with self.assertRaises(HTTPError) as failure:
            self.fetch(headers={"Host":"unrelated.example"})
        self.assertEqual(failure.exception.code,403)
        with self.assertRaises(HTTPError) as failure:
            self.fetch(method="POST")
        self.assertEqual(failure.exception.code,501)


if __name__ == "__main__":
    unittest.main()
