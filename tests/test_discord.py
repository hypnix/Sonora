"""Discord status, against a fake Discord app (a local pipe this test serves), so nothing touches the real one."""
import ctypes
import json
import os
import struct
import threading
import time
import unittest
import unittest.mock
import uuid
from ctypes import wintypes

from helpers import storage

assert storage.DATA_DIR   # (imported for its setup: a temp data folder)
import discord_status  # noqa: E402

k32 = ctypes.windll.kernel32 if os.name == "nt" else None
if k32:
    k32.CreateNamedPipeW.restype = wintypes.HANDLE
    k32.CreateNamedPipeW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD,
                                     wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p]
    for fn in (k32.ReadFile, k32.WriteFile):
        fn.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
    k32.ConnectNamedPipe.argtypes = [wintypes.HANDLE, ctypes.c_void_p]
    k32.CloseHandle.argtypes = [wintypes.HANDLE]


class FakeDiscord:
    """Serves \\\\.\\pipe\\<name>-0 and runs `script(self)` once Sonora connects."""
    def __init__(self, script):
        self.name = f"sonora-test-{uuid.uuid4().hex[:8]}"
        self.pipe = k32.CreateNamedPipeW(rf"\\.\pipe\{self.name}-0", 3, 0, 1, 65536, 65536, 0, None)   # duplex, bytes
        self.script, self.log, self.error = script, [], None
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()

    def run(self):
        try:
            k32.ConnectNamedPipe(self.pipe, None)
            self.script(self)
        except Exception as e:
            self.error = e

    def read(self):
        head = self._read(8)
        op, n = struct.unpack("<II", head)
        msg = (op, json.loads(self._read(n)))
        self.log.append(msg)
        return msg

    def _read(self, n):
        buf, got = ctypes.create_string_buffer(n), wintypes.DWORD()
        if not k32.ReadFile(self.pipe, buf, n, ctypes.byref(got), None):
            raise OSError("closed")
        return buf.raw[:got.value]

    def send(self, op, payload):
        data = json.dumps(payload).encode()
        frame = struct.pack("<II", op, len(data)) + data
        k32.WriteFile(self.pipe, frame, len(frame), ctypes.byref(wintypes.DWORD()), None)

    def close(self):
        k32.CloseHandle(self.pipe)


@unittest.skipUnless(os.name == "nt", "Windows only")
class DiscordStatus(unittest.TestCase):
    def connect(self, fake, **kw):
        saved = discord_status.PIPE
        discord_status.PIPE = rf"\\.\pipe\{fake.name}-{{}}"
        self.addCleanup(setattr, discord_status, "PIPE", saved)
        self.addCleanup(fake.close)
        pipe = discord_status._Pipe("123456789012345678")
        self.addCleanup(pipe.close)
        return pipe

    def test_a_discord_that_never_answers_gives_up_instead_of_freezing(self):
        fake = FakeDiscord(lambda f: (f.read(), time.sleep(30)))   # reads the handshake, then says nothing
        with unittest.mock.patch.object(discord_status, "time", wraps=time) as t:
            real_time = time.time
            start = real_time()
            t.time.side_effect = lambda: real_time() + (8 if real_time() - start > 0.5 else 0)   # skip ahead past the 10 s limit
            with self.assertRaises(OSError) as err:
                self.connect(fake)
        self.assertIn("didn't answer", str(err.exception))

    def test_answers_pings_and_matches_replies_to_requests(self):
        def script(f):
            f.read()                                    # handshake
            f.send(1, {"cmd": "DISPATCH", "evt": "READY", "data": {}})
            op, req = f.read()                          # SET_ACTIVITY
            f.send(3, {"ping": 1})                      # a ping first: Sonora must answer it...
            f.read()                                    # ...with a pong
            f.send(1, {"cmd": "DISPATCH", "evt": "SOMETHING_ELSE", "nonce": None})   # unrelated message
            f.send(1, {"cmd": "SET_ACTIVITY", "evt": None, "nonce": req["nonce"], "data": None})   # the real answer
        fake = FakeDiscord(script)
        pipe = self.connect(fake)
        pipe.activity({"type": 2, "details": "Song", "state": "Artist"})
        fake.thread.join(5)
        self.assertIsNone(fake.error)
        self.assertEqual([op for op, _ in fake.log], [0, 1, 4])   # handshake, request, pong

    def test_a_turned_down_status_raises_so_the_simple_one_can_be_tried(self):
        def script(f):
            f.read()
            f.send(1, {"cmd": "DISPATCH", "evt": "READY", "data": {}})
            op, req = f.read()
            f.send(1, {"cmd": "SET_ACTIVITY", "evt": "ERROR", "nonce": req["nonce"], "data": {"code": 1000, "message": "Unknown Error"}})
        pipe = self.connect(FakeDiscord(script))
        with self.assertRaises(ValueError):
            pipe.activity(discord_status._activity({"title": "Song", "artist": "", "image": "", "album": "", "start": 0, "dur": 0}))

    def test_pings_are_answered_even_when_nothing_is_being_asked(self):
        def script(f):
            f.read()
            f.send(1, {"cmd": "DISPATCH", "evt": "READY", "data": {}})
            f.send(3, {"ping": 7})                      # Sonora isn't asking for anything right now
            f.read()                                    # but still has to answer
        fake = FakeDiscord(script)
        pipe = self.connect(fake)
        deadline = time.time() + 5
        while time.time() < deadline and len(fake.log) < 2:
            pipe.poll()
            time.sleep(0.05)
        self.assertEqual([op for op, _ in fake.log], [0, 4])   # handshake, then the pong

    def test_settings_are_read_through_sonoras_reader(self):
        calls = []
        saved = dict(discord_status._reader)
        self.addCleanup(discord_status._reader.update, saved)
        discord_status._reader["read"] = lambda path, default: calls.append(path.name) or {"discord": "true", "clientId": "1"}
        self.assertTrue(discord_status._enabled(storage.DATA_DIR / "browser_settings.json"))
        self.assertEqual(discord_status._client_id(storage.DATA_DIR), "1")
        self.assertEqual(calls, ["browser_settings.json", "discord.json"])

    def test_status_text_is_never_blank(self):
        act = discord_status._activity({"title": " ", "artist": "", "image": "http://x", "album": "", "start": 5, "dur": 0})
        self.assertEqual((act["details"], act["state"]), ("Unknown song", "Unknown artist"))
        self.assertNotIn("assets", act)        # only https covers
        self.assertNotIn("end", act["timestamps"])
        self.assertEqual(set(discord_status._activity({"title": "a", "artist": "b", "image": "", "album": "", "start": 5,
                                                       "dur": 9}, full=False)), {"type", "details", "state", "timestamps"})


if __name__ == "__main__":
    unittest.main()
