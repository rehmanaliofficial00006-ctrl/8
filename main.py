#!/usr/bin/env python3
from music_search import search_youtube
import asyncio
import threading
import time
import os
import random
import shutil
import tempfile
import socket
import struct
import subprocess
import sys
from collections import deque
from bot_config import TRACK, read_accounts
from typing import Dict, Optional, Tuple, List

from urllib.parse import urlparse
from flask import Flask, request, jsonify
from ReQAPI import (
    AES_CBC128, pb_encode, FreeFireAPI, ProtoBuf,
    OB56_KEY, OB56_IV, OB_VERSION, UNITY_VERSION, UNITY_USER_AGENT,
)
from GPackGEN import GPackGEN

import requests

APP_ID = "FFD58FB4F76F648C2A5E21EBCFA3AAE81B4C9B7D97"
VOICE_DISPATCHERS = [("148.222.67.12", 6674), ("148.222.82.60", 6674)]
VOICE_UUID = "549d9699-0c7f-4b19-89c5-4f5b56ea9708"
UDP_TOKEN = 0x6050BE7E
UDP_HELLO_K = bytes.fromhex("e4060000")
UDP_SILENCE = b"\x48"


def _voice_device_id(region: str = "BD") -> str:
    reg = str(region or "BD").upper()
    return f"{APP_ID}{reg}"


def _vi(n: int) -> bytes:
    o = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        o.append(b | (0x80 if n else 0))
        if not n:
            return bytes(o)


def _vs(f: int, v) -> bytes:
    b = v.encode() if isinstance(v, str) else v
    return _vi((f << 3) | 2) + _vi(len(b)) + b


def _vn(f: int, v: int) -> bytes:
    return _vi(f << 3) + _vi(int(v))


def _voice_inner(cmd_type: int, device_id: str) -> bytes:
    return (
        _vn(1, cmd_type) + _vn(2, 11) + _vn(3, 1) + _vs(4, "samsung") + _vs(5, "14")
        + _vn(6, 562135118) + _vs(7, "armeabi-v7a") + _vs(8, "") + _vs(9, VOICE_UUID)
        + _vs(10, device_id[:42]) + _vs(11, "voice") + _vs(12, "SM-E135F")
        + _vn(13, 1) + _vs(14, "exynos850")
    )


def built_voice_server_packet(chat_id: str, region: str = "BD") -> bytes:
    device_id = _voice_device_id(region)
    inner = _voice_inner(17, device_id)
    body = _vs(1, f"{device_id}_{chat_id}") + _vs(2, inner) + _vn(3, 2) + _vs(4, "ie")
    return struct.pack(">I", len(body)) + body


def built_voice_auth_packet(chat_id: str, uid: int, region: str = "BD") -> bytes:
    device_id = _voice_device_id(region)
    inner = _voice_inner(7, device_id)
    body = (
        _vs(1, inner) + _vs(2, f"{device_id}_{chat_id}") + _vn(4, 5) + _vn(5, 1) + _vn(6, 1104)
        + _vn(7, 0) + _vn(8, 0) + _vn(10, 1) + _vs(11, str(uid)) + _vn(12, 0) + _vn(14, 0) + _vn(16, 1)
    )
    return struct.pack(">I", len(body)) + body


def built_voice_ping_packet(session: int, region: str = "BD") -> bytes:
    device_id = _voice_device_id(region)
    inner = _voice_inner(9, device_id)
    body = _vs(1, inner) + _vn(2, int(session))
    return struct.pack(">I", len(body)) + body


def built_voice_bin_packet(session: int, uid: int, chat_id: str, server_ip: str, port: int, stamp: int, region: str = "BD") -> bytes:
    device_id = _voice_device_id(region)
    s16 = lambda x: (lambda b: struct.pack(">H", len(b)) + b)(x.encode() if isinstance(x, str) else x)
    body = (
        bytes.fromhex("feffff7f04b50001")
        + s16(VOICE_UUID)
        + s16(device_id[:42])
        + s16(device_id[42:] + "_" + str(chat_id))
        + s16(str(uid))
        + b"\x00\x00\x00\x00"
        + struct.pack(">H", int(session))
        + s16("0.0.0.0")
        + s16(server_ip)
        + b"\x00\x00"
        + struct.pack(">H", int(port))
        + struct.pack(">I", stamp & 0xFFFFFFFF)
        + b"\x00\x00\x00\x00"
    )
    return struct.pack(">I", len(body)) + body


def built_voice_type30_packet(session: int, chat_id: str, value: int = 1073121296, region: str = "BD") -> bytes:
    device_id = _voice_device_id(region)
    inner = _voice_inner(0x1E, device_id)
    body = _vs(1, inner) + _vn(2, int(session)) + _vs(3, f"{device_id}_{chat_id}") + _vn(4, int(value))
    return struct.pack(">I", len(body)) + body


def built_voice_join_batch(session: int, uid: int, chat_id: str, region: str = "BD") -> bytes:
    device_id = _voice_device_id(region)
    frame = lambda b: struct.pack(">I", len(b)) + b
    session = int(session)
    pkt_a = frame(_vs(1, _voice_inner(0x18, device_id)) + _vn(2, session) + _vs(3, str(uid)) + _vn(4, 0) + _vn(5, 0))
    pkt_b = frame(_vs(1, _voice_inner(0x18, device_id)) + _vn(2, session) + _vs(3, str(uid)) + _vn(4, 1) + _vn(5, 0))
    pkt_c = frame(
        _vs(1, _voice_inner(0x23, device_id)) + _vn(2, session) + _vs(3, f"{device_id}_{chat_id}")
        + _vn(4, 0) + _vn(5, 2**64 - 1) + _vn(6, 1)
    )
    return pkt_a + pkt_b + pkt_c


def built_voice_all_packet(session: int, chat_id: str, region: str = "BD") -> bytes:
    device_id = _voice_device_id(region)
    body = _vs(1, _voice_inner(0x37, device_id)) + _vn(2, int(session)) + _vs(3, f"{device_id}_{chat_id}") + _vs(4, "all")
    return struct.pack(">I", len(body)) + body


def built_udp_hello(session: int, token: int = UDP_TOKEN) -> bytes:
    return bytes([0x71, 0, 0, 0]) + UDP_HELLO_K + struct.pack(">II", token, int(session))


def built_udp_audio(seq: int, ts: int, session: int, opus_frame: bytes, ssrc: int) -> bytes:
    return b"\x41\x6f" + struct.pack(">HIII", seq & 0xFFFF, ts & 0xFFFFFFFF, ssrc & 0xFFFFFFFF, int(session)) + opus_frame


async def opus_frames_from_file(path: str, bitrate: str = "24k") -> List[bytes]:
    if not os.path.exists(path):
        print(f"[AUDIO] File not found: {path}")
        return []
    if not shutil.which("ffmpeg"):
        print("[AUDIO] Install FFmpeg with libopus and add it to PATH.")
        return []
    proc = await asyncio.create_subprocess_exec(
        "ffmpeg", "-loglevel", "error", "-i", path, "-vn", "-ac", "1", "-ar", "48000",
        "-c:a", "libopus", "-application", "voip", "-frame_duration", "20",
        "-b:a", bitrate, "-cutoff", "8000", "-f", "ogg", "pipe:1",
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
    )
    data, err = await proc.communicate()
    if proc.returncode != 0 or not data:
        print(f"[AUDIO] ffmpeg failed: {err.decode(errors='ignore')[:200]}")
        return []
    pk, cur, p = [], b"", 0
    while p + 27 <= len(data) and data[p:p + 4] == b"OggS":
        n = data[p + 26]
        seg = data[p + 27:p + 27 + n]
        q = p + 27 + n
        for l in seg:
            cur += data[q:q + l]
            q += l
            if l < 255:
                pk.append(cur)
                cur = b""
        p = q
    return pk[2:]


def _clean_track_title(raw: str, max_len: int = 26) -> str:
    """Shorten YouTube titles cleanly for Free Fire's narrow in-game chat box."""
    import re
    s = str(raw or "Unknown").strip()
    s = re.sub(r'["\'`]+', "", s)
    s = re.sub(r'\([^)]*(?:official|lyric|audio|video|hd|4k|8k|full\s*song|slowed|reverb|status)[^)]*\)', '', s, flags=re.I)
    s = re.sub(r'\[[^\]]*(?:official|lyric|audio|video|hd|4k|8k|full\s*song)[^\]]*\]', '', s, flags=re.I)
    if "|" in s:
        parts = [p.strip() for p in s.split("|") if p.strip()]
        ascii_parts = [p for p in parts if any("a" <= c.lower() <= "z" for c in p)]
        s = ascii_parts[0] if ascii_parts else parts[0]
    s = re.sub(r'\s+', ' ', s).strip(" -|/,.")
    if len(s) > max_len:
        cut = s[:max_len].rstrip(" -|/,(")
        if " " in cut and len(cut) > 12:
            cut = cut.rsplit(" ", 1)[0]
        s = cut.rstrip(" -|/,(")
    return s or "Track"


class VoiceUDP:
    def __init__(self, ip: str, port: int, session: int, idle_silence: bool = True):
        self.ip, self.port, self.session = ip, int(port), int(session)
        self.idle_silence = idle_silence
        self.ssrc = random.getrandbits(32)
        self.start_ts = random.randint(0x10000000, 0x3FFFFFFF)
        self.ts = self.start_ts
        self.seq = random.getrandbits(16)
        self.transport = None
        self.task = None
        self.hello_ev = asyncio.Event()
        self.rx_count = 0
        self.queue = deque()
        self.stats = {}
        self.is_running = False

    def _rx(self, data: bytes):
        self.rx_count += 1
        if data[:1] == b"\x71":
            self.hello_ev.set()
            print(f"[UDP] RX hello echo OK ({len(data)}B)")
            return
        if len(data) >= 16 and data[0] == 0x41:
            ssrc, sess = struct.unpack(">II", data[8:16])
            if ssrc == self.ssrc or sess == self.session:
                return
            payload = data[16:]
            st = self.stats.setdefault(sess, [0, 0])
            st[0] += 1
            if len(payload) > 1:
                st[1] += 1
                if st[1] == 1:
                    print(f"[UDP] First SPEECH frame from session={sess} ssrc={ssrc:08x} ({len(payload)}B)")

    async def hello(self, tries: int = 3, wait: float = 1.0) -> bool:
        outer = self
        class _Proto(asyncio.DatagramProtocol):
            def datagram_received(self, data, addr):
                outer._rx(data)
        loop = asyncio.get_running_loop()
        self.transport, _ = await loop.create_datagram_endpoint(_Proto, remote_addr=(self.ip, self.port))
        for _ in range(tries):
            pkt = built_udp_hello(self.session)
            self.transport.sendto(pkt)
            print(f"[UDP] TX hello -> {self.ip}:{self.port}")
            try:
                await asyncio.wait_for(self.hello_ev.wait(), wait)
                return True
            except asyncio.TimeoutError:
                pass
        print("[UDP] Warning: hello echo timeout (UDP may still work)")
        return False

    def start_stream(self):
        if self.task is None:
            self.is_running = True
            self.task = asyncio.create_task(self._run())

    async def _run(self):
        nxt = time.monotonic()
        speech_tx = 0
        try:
            while self.is_running:
                if self.queue:
                    frame = self.queue.popleft()
                    speech_tx += 1
                    if speech_tx % 250 == 1:
                        print(f"[UDP] TX speech frame #{speech_tx} ({len(frame)}B, q={len(self.queue)})")
                else:
                    frame = UDP_SILENCE if self.idle_silence else None
                if frame is not None and self.transport is not None:
                    self.transport.sendto(built_udp_audio(self.seq, self.ts, self.session, frame, self.ssrc))
                    self.seq = (self.seq + 1) & 0xFFFF
                self.ts = (self.ts + 960) & 0xFFFFFFFF
                nxt += 0.02
                d = nxt - time.monotonic()
                if d > 0:
                    await asyncio.sleep(d)
                else:
                    nxt = time.monotonic()
        except asyncio.CancelledError:
            pass
        finally:
            self.is_running = False

    def stop_audio(self):
        self.queue.clear()

    async def stop(self):
        self.is_running = False
        self.queue.clear()
        if self.task:
            self.task.cancel()
            try: await self.task
            except Exception: pass
            self.task = None
        if self.transport:
            self.transport.close()
            self.transport = None


async def send_voice_server(chat_id: str, region: str = "BD", timeout: float = 8.0) -> Optional[Dict]:
    def _decode(body: bytes):
        def _rv(d, p):
            r = s = 0
            while p < len(d):
                b = d[p]; p += 1
                r |= (b & 0x7F) << s
                if not (b & 0x80): return r, p
                s += 7
            raise ValueError("truncated varint")
        out, p = {}, 0
        while p < len(body):
            t, p = _rv(body, p)
            fn, wt = t >> 3, t & 7
            if wt == 0:
                v, p = _rv(body, p)
            elif wt == 2:
                l, p = _rv(body, p)
                v = body[p:p + l]; p += l
                try:
                    x = v.decode()
                    v = x if x.isprintable() else v
                except Exception:
                    pass
            else:
                raise ValueError(f"unsupported wire type {wt}")
            out[fn] = v
        return out

    pkt = built_voice_server_packet(chat_id, region)
    for host, port in VOICE_DISPATCHERS:
        writer = None
        try:
            print(f"[VOICE] Connecting dispatcher {host}:{port} | room={region}_{chat_id}")
            reader, writer = await asyncio.wait_for(asyncio.open_connection(host, int(port)), timeout)
            writer.write(pkt[:4]); await writer.drain()
            writer.write(pkt[4:]); await writer.drain()
            hdr = await asyncio.wait_for(reader.readexactly(4), timeout)
            n = struct.unpack(">I", hdr)[0]
            if n == 0 or n > 65535:
                continue
            body = await asyncio.wait_for(reader.readexactly(n), timeout)
            res = _decode(body)
            ip, prt = res.get(1), res.get(2)
            if isinstance(ip, str) and isinstance(prt, int):
                print(f"[VOICE] Redirect -> {ip}:{prt}")
                return res
        except Exception as e:
            print(f"[VOICE] Dispatcher {host}:{port} error: {e}")
        finally:
            if writer:
                writer.close()
                try: await writer.wait_closed()
                except Exception: pass
    return None


async def run_voice_session(bot, ip: str, port: int, chat_id: str, uid: int, audio_file: str = TRACK, cleanup: bool = False, timeout: float = 8.0):
    region = str(getattr(bot, "region", "BD") or "BD").upper()

    def _rv(d, p):
        r = s = 0
        while p < len(d):
            b = d[p]; p += 1
            r |= (b & 0x7F) << s
            if not (b & 0x80): return r, p
            s += 7
        raise ValueError("truncated varint")

    def _decode(body):
        out, p = {}, 0
        while p < len(body):
            t, p = _rv(body, p)
            fn, wt = t >> 3, t & 7
            if wt == 0:
                v, p = _rv(body, p)
            elif wt == 2:
                l, p = _rv(body, p)
                raw = body[p:p + l]; p += l
                if not raw:
                    v = ""
                else:
                    try:
                        x = raw.decode()
                        if x.isprintable(): v = x
                        else: raise ValueError
                    except Exception:
                        try:
                            n = _decode(raw)
                            v = n if n else raw.hex()
                        except Exception:
                            v = raw.hex()
            else:
                raise ValueError(f"unsupported wire type {wt}")
            if fn in out:
                if not isinstance(out[fn], list):
                    out[fn] = [out[fn]]
                out[fn].append(v)
            else:
                out[fn] = v
        return out

    def _decode_bin(b):
        p = 8
        def s16():
            nonlocal p
            l = struct.unpack(">H", b[p:p + 2])[0]; p += 2
            v = b[p:p + l].decode(errors="ignore"); p += l
            return v
        d = {"type": "BIN", "uuid": s16(), "device42": s16(), "dev_chat": s16(), "uid": s16()}
        p += 4; d["session"] = struct.unpack(">H", b[p:p + 2])[0]; p += 2
        d["local_ip"] = s16(); d["server_ip"] = s16()
        p += 2; d["port"] = struct.unpack(">H", b[p:p + 2])[0]; p += 2
        d["stamp"] = struct.unpack(">I", b[p:p + 4])[0]
        return d

    async def rx(reader, t=None):
        t = t or timeout
        hdr = await asyncio.wait_for(reader.readexactly(4), t)
        n = struct.unpack(">I", hdr)[0]
        if n == 0 or n > 65535:
            raise ValueError(f"bad response length: {n}")
        body = await asyncio.wait_for(reader.readexactly(n), t)
        return _decode_bin(body) if body[:4] == b"\xfe\xff\xff\x7f" else _decode(body)

    async def tx(writer, pkt, name):
        writer.write(pkt[:4]); await writer.drain()
        writer.write(pkt[4:]); await writer.drain()
        print(f"[VOICE2] TX {name} ({len(pkt)}B)")

    now_stamp = lambda: int(time.time() * 1000) & 0xFFFFFFFF

    writer = None
    pump_task = None
    ping_task = None
    udp = None
    events = []

    try:
        print(f"[VOICE2] Connecting {ip}:{port} | chat_id={chat_id} | uid={uid}")
        reader, writer = await asyncio.wait_for(asyncio.open_connection(ip, int(port)), timeout)

        await tx(writer, built_voice_auth_packet(chat_id, uid, region), "AUTH(type 7)")
        auth = await rx(reader)
        st_obj = auth.get(1) if isinstance(auth.get(1), dict) else {}
        auth_status = st_obj.get(2)
        session = auth.get(3)
        udp_port = auth.get(2)
        if not isinstance(session, int) or not isinstance(udp_port, int):
            print("[VOICE2] Invalid AUTH response")
            return
        print(f"[VOICE2] status={auth_status} session={session} udp_port={udp_port}")

        async def pump():
            try:
                while True:
                    ev = await rx(reader, 30)
                    events.append(ev)
                    if isinstance(ev, dict):
                        if ev.get("type") == "BIN":
                            print(f"[VOICE2] RX Peer BIN uid={ev.get('uid')} sess={ev.get('session')} dev={ev.get('dev_chat')}")
                        else:
                            f1 = ev.get(1) if isinstance(ev.get(1), dict) else ev.get(1)
                            print(f"[VOICE2] RX TCP cmd={f1} keys={list(ev.keys())}")
            except (asyncio.CancelledError, asyncio.IncompleteReadError, asyncio.TimeoutError):
                pass
            except Exception as e:
                print(f"[VOICE2] Reader error: {e}")

        pump_task = asyncio.create_task(pump())

        def seen(typ):
            return any(isinstance(e, dict) and isinstance(e.get(1), dict) and e[1].get(1) == typ for e in events)

        async def wait_type(typ, t):
            end = time.time() + t
            while time.time() < end:
                if seen(typ): return True
                await asyncio.sleep(0.05)
            return False

        await tx(writer, built_voice_ping_packet(session, region), "PING(type 9)")
        await asyncio.sleep(0.1)
        await tx(writer, built_voice_bin_packet(session, uid, chat_id, ip, int(port), now_stamp(), region), "BIN(#8)")

        udp = VoiceUDP(ip, udp_port, session, idle_silence=True)
        await udp.hello()
        await asyncio.sleep(1.5)

        burst = (
            built_voice_type30_packet(session, chat_id, value=udp.start_ts, region=region)
            + built_voice_join_batch(session, uid, chat_id, region)
            + built_voice_all_packet(session, chat_id, region)
        )
        await tx(writer, burst, "0x1e + JOIN x3 + ALL")

        udp.start_stream()
        bot._active_voice_client = udp

        ok_1f = await wait_type(0x1F, 4.0)
        ok_24 = await wait_type(0x24, 4.0)
        ok_38 = await wait_type(0x38, 4.0)
        print(f"[VOICE2] Ready acks: 0x1f={ok_1f} 0x24={ok_24} 0x38={ok_38}")
        await tx(writer, built_voice_bin_packet(session, uid, chat_id, ip, int(port), now_stamp(), region), "BIN(#13)")

        if audio_file:
            await bot._play_file_into_udp(audio_file, cleanup=cleanup)

        print("[VOICE2] Voice active! Keep-alive PING running (5s).")

        async def ping_loop():
            try:
                while not writer.is_closing():
                    await asyncio.sleep(5)
                    await tx(writer, built_voice_ping_packet(session, region), "PING(type 9)")
            except asyncio.CancelledError:
                pass
            except Exception as e:
                print(f"[VOICE2] Ping error: {e}")

        ping_task = asyncio.create_task(ping_loop())
        while not pump_task.done():
            await asyncio.sleep(1)
        print("[VOICE2] Voice TCP connection closed by server.")

    except asyncio.CancelledError:
        pass
    except Exception as e:
        print(f"[VOICE2] Error: {e}")
    finally:
        if ping_task:
            ping_task.cancel()
        if udp:
            if bot._active_voice_client is udp:
                bot._active_voice_client = None
            await udp.stop()
        if pump_task:
            pump_task.cancel()
        if writer:
            writer.close()
            try: await writer.wait_closed()
            except Exception: pass
        bot.busy = False


def trigger_music_pipeline(bot, gvoice_room_id, gvoice_squad_id, audio_file=TRACK, cleanup=False):
    async def _run():
        region = str(getattr(bot, "region", "BD") or "BD").upper()
        chat_id = str(gvoice_room_id)
        for _pfx in ("VN_", "BB_", "IDC1_", f"{region}_"):
            if chat_id.startswith(_pfx):
                chat_id = chat_id[len(_pfx):]
                break
        res = await send_voice_server(chat_id, region)
        if not res or not isinstance(res.get(1), str) or not isinstance(res.get(2), int):
            print("[VOICE] Failed to get voice server redirect")
            bot.busy = False
            return
        await bot._stop_voice_session()
        bot._voice_task = asyncio.create_task(
            run_voice_session(bot, res[1], res[2], chat_id, bot.account_uid, audio_file=audio_file, cleanup=cleanup)
        )

    if bot._main_loop and bot._main_loop.is_running():
        asyncio.run_coroutine_threadsafe(_run(), bot._main_loop)
    else:
        asyncio.create_task(_run())

def normalize_keys(d):
    if isinstance(d, dict):
        return {str(k): normalize_keys(v) for k, v in d.items()}
    if isinstance(d, list):
        return [normalize_keys(i) for i in d]
    return d

def parse_results(parsed_results):
    result_dict = {}
    for result in parsed_results:
        if result.field not in result_dict:
            result_dict[result.field] = []
        field_data = {}
        if result.wire_type in ["varint", "string", "bytes"]:
            field_data = result.data
        elif result.wire_type == "length_delimited":
            field_data = parse_results(result.data.results)
        result_dict[result.field].append(field_data)
    return {
        key: value[0] if len(value) == 1 else value for key, value in result_dict.items()
    }

def try_parse_voice_info(data: bytes):
    """Online reader puts a five-byte header before each payload."""

    def find_squad_and_room(data_dict):
        if isinstance(data_dict, dict):
            if "5" in data_dict and isinstance(data_dict["5"], dict):
                f5 = data_dict["5"]
                s_id = f5.get("1") or data_dict.get("1")
                for field in ("17", "14", "31", "33", "16", "20"):
                    room = f5.get(field)
                    if s_id and isinstance(room, (int, str)) and room:
                        raw = str(room)
                        if raw.isascii() and (raw.isdecimal() or "_" in raw):
                            return s_id, raw
            for k, v in data_dict.items():
                res = find_squad_and_room(v)
                if res[0] is not None: return res
        elif isinstance(data_dict, list):
            for item in data_dict:
                res = find_squad_and_room(item)
                if res[0] is not None: return res
        return None, None

    from protobuf_decoder.protobuf_decoder import Parser
    try:
        decoded = normalize_keys(parse_results(Parser().parse(data[5:].hex())))
        squad, room = find_squad_and_room(decoded)
        if squad and room:
            return squad, room
    except Exception:
        pass
    try:
        return find_squad_and_room(ProtoBuf(data[5:]).protobuf())
    except Exception:
        return None, None


async def host_and_invite_once(bot, team_code: str, stay_in_team: bool = False):
    bot.run_count = getattr(bot, 'run_count', 0) + 1
    uid = bot.uid

    try:
        if not bot.online_writer or bot.online_writer.is_closing():
            return False, "Connection writer closed"
        if not bot.is_online:
            return False, "Bot is offline"

        while not bot.packet_queue.empty():
            try: bot.packet_queue.get_nowait()
            except: break

        # JOIN TEAMCODE
        join_pkt = bot.pgen.join_squad(team_code)
        bot.online_writer.write(join_pkt)
        await bot.online_writer.drain()

        print(f"[{uid}] Join sent for team {team_code}, waiting for response (5s)...")
        loop = asyncio.get_running_loop()
        deadline = loop.time() + 5
        while True:
            remaining = deadline - loop.time()
            if remaining <= 0:
                return False, "No voice room in join response"
            try:
                packet = await asyncio.wait_for(bot.packet_queue.get(), remaining)
            except asyncio.TimeoutError:
                return False, "Join response timeout"
            squad, room = try_parse_voice_info(packet)
            if squad and room:
                break

        bot.current_room_id = room
        bot.current_squad_id = squad
        bot.current_squad_owner = squad
        await bot._subscribe_team_chat(squad, room)
        trigger_music_pipeline(bot, room, squad)

        if not stay_in_team:
            await asyncio.sleep(0.5)
            leave_pkt = bot.pgen.leave_squad(bot.account_uid or 1)
            bot.online_writer.write(leave_pkt)
            await bot.online_writer.drain()
            print(f"[{uid}] Left squad (web-API mode)")

        return True, f"Joined team {team_code}"

    except Exception as e:
        return False, str(e)

#BotInstance
class BotInstance:
    def __init__(self, uid: str, password: str):
        self.uid = uid
        self.password = password
        self.key = None
        self.iv = None
        self.token = None
        self.jwt_token = None
        self.base_url = None
        self.account_uid = None
        self.region = None
        self.region_code = 25
        self.auto_accept_friend = True
        self._accepted_friends = set()
        self.online_writer = None
        self.online_reader = None
        self.chat_writer = None
        self.chat_reader = None
        self.keepalive_task = None
        self.chat_keepalive_task = None
        self.reconnect_task = None
        self._read_task = None
        self._chat_read_task = None
        self._active_voice_client = None
        self._voice_task = None
        self.is_online = False
        self.busy = False
        self.cooldown_until = 0
        self.lock = asyncio.Lock()
        self._stop_reconnect = False
        self.packet_queue = asyncio.Queue(maxsize=128)
        self.run_count = 0
        self.pgen = None
        self._main_loop = None
        self.music_playlist = []
        self.temp_search_results = []
        self.playlist_chat_id = None
        self.current_room_id = None
        self.current_squad_id = None
        self.current_squad_owner = None
        self.current_team_chat_id = None
        self._last_invite_owner = None

    def _send_online_packet_threadsafe(self, pkt: bytes):
        if self._main_loop and self.online_writer and not self.online_writer.is_closing():
            async def _tx():
                try:
                    if self.online_writer and not self.online_writer.is_closing():
                        self.online_writer.write(pkt)
                        await self.online_writer.drain()
                except Exception:
                    pass
            asyncio.run_coroutine_threadsafe(_tx(), self._main_loop)

    async def _stop_voice_session(self):
        if self._active_voice_client is not None:
            try:
                await self._active_voice_client.stop()
            except Exception:
                pass
            self._active_voice_client = None
        if self._voice_task and not self._voice_task.done():
            self._voice_task.cancel()
            try:
                await asyncio.wait_for(asyncio.shield(self._voice_task), timeout=2.0)
            except Exception:
                pass
        self._voice_task = None

    async def _safe_close_connection(self):
        await self._stop_voice_session()
        for t in (self._read_task, self._chat_read_task, self.keepalive_task, self.chat_keepalive_task):
            if t and not t.done():
                t.cancel()
                try: await asyncio.wait_for(asyncio.shield(t), timeout=2.0)
                except: pass
        self._read_task = None
        self._chat_read_task = None
        self.keepalive_task = None
        self.chat_keepalive_task = None
        for w in (self.online_writer, self.chat_writer):
            if w and not w.is_closing():
                try:
                    w.close()
                    await asyncio.wait_for(w.wait_closed(), timeout=3.0)
                except: pass
        self.online_writer = None
        self.online_reader = None
        self.chat_writer = None
        self.chat_reader = None

    async def login_and_connect(self):
        self._main_loop = asyncio.get_running_loop()
        await self._safe_close_connection()

        def _do_auth():
            api = FreeFireAPI()
            return api.get(f"{self.uid}:{self.password}")

        login_result = await asyncio.get_event_loop().run_in_executor(None, _do_auth)
        if isinstance(login_result, dict) and "error" in login_result:
            self._stop_reconnect = True
            raise Exception(f"Account flagged/banned ({login_result['error']}) - reconnect stopped")
        if not login_result or login_result == "account not found":
            raise Exception("FreeFireAPI auth failed")

        self.account_uid = login_result["UserAccountUID"]
        self.jwt_token = login_result["UserAuthToken"]
        base_url = (login_result.get("BaseUrl") or "https://clientbp.ppmainecoonghj.com").strip()
        if base_url and not base_url.startswith(("http://", "https://")):
            base_url = "https://" + base_url
        self.base_url = base_url.rstrip("/")
        self.region = login_result["LockRegion"]
        self.region_code = int(login_result.get("RegionCode") or 25)
        online_ip   = login_result["GameServerAddress"]["onlineip"]
        online_port = login_result["GameServerAddress"]["onlineport"]
                
        auth_packet = bytes(login_result["UserAuthPacket"])
        logindata   = login_result["logindata"]

        jsdata = {
            "iv": login_result["iv"],
            "key": login_result["key"],
            "LockRegion": self.region,
            "UserNickName": login_result["UserNickName"],
            "ClientVersion": login_result["ClientVersion"],
        }
        self.pgen = GPackGEN(logindata, jsdata)

        reader, writer = await asyncio.open_connection(online_ip, int(online_port))
        writer.write(auth_packet)
        await writer.drain()
        ka_init = bytes.fromhex(f"02{self.region_code:02X}")
        writer.write(ka_init)
        await writer.drain()
        self.online_reader = reader
        self.online_writer = writer
        await asyncio.sleep(3.0)
        self.is_online = True
        print(f"[{self.uid[:8]}] TCP connected ✅")

        self._read_task     = asyncio.create_task(self._read_responses())
        self.keepalive_task = asyncio.create_task(self._delayed_keep_alive())

        chat_ip = login_result["GameServerAddress"].get("chatip")
        chat_port = login_result["GameServerAddress"].get("chatport")
        chat_auth_packet = bytes(login_result.get("UserChatAuthPacket") or b"")
        if chat_ip and chat_port and chat_auth_packet:
            try:
                c_reader, c_writer = await asyncio.open_connection(chat_ip, int(chat_port))
                c_writer.write(chat_auth_packet)
                await c_writer.drain()
                c_writer.write(ka_init)
                await c_writer.drain()
                self.chat_reader = c_reader
                self.chat_writer = c_writer
                self._chat_read_task = asyncio.create_task(self._read_chat_responses())
                self.chat_keepalive_task = asyncio.create_task(self._chat_keep_alive())
                print(f"[{self.uid[:8]}] CHAT connected ✅ ({chat_ip}:{chat_port})")
            except Exception as ce:
                print(f"[{self.uid[:8]}] CHAT connect skipped: {ce}")

    async def _delayed_keep_alive(self):
        ka_pkt = bytes.fromhex(f"02{self.region_code:02X}")
        while self.is_online:
            try:
                if self.online_writer and not self.online_writer.is_closing():
                    self.online_writer.write(ka_pkt)
                    await asyncio.wait_for(self.online_writer.drain(), timeout=3.0)
                await asyncio.sleep(3)
            except asyncio.CancelledError:
                break
            except Exception as e:
                print(f"[{self.uid[:8]}] KeepAlive error: {e}")
                self.is_online = False
                break

    async def _confirm_friend_request(self, target_uid: int):
        if not self.jwt_token or not self.base_url or not self.account_uid:
            return False
        if target_uid in self._accepted_friends:
            return True
        url = f"{self.base_url}/ConfirmFriendRequest"
        payload = AES_CBC128(
            pb_encode({1: int(target_uid), 2: int(self.account_uid)}),
            OB56_KEY,
            OB56_IV,
        )
        headers = {
            "Accept": "*/*",
            "Accept-Encoding": "deflate, gzip",
            "Authorization": f"Bearer {self.jwt_token}",
            "Content-Type": "application/x-www-form-urlencoded",
            "Host": urlparse(self.base_url).netloc,
            "ReleaseVersion": OB_VERSION,
            "User-Agent": UNITY_USER_AGENT,
            "X-GA": "v1 1",
            "X-GA-SV": str(int(time.time())),
            "X-Unity-Version": UNITY_VERSION,
        }

        def _post():
            return requests.post(url, data=payload, headers=headers, timeout=8)

        try:
            resp = await asyncio.get_event_loop().run_in_executor(None, _post)
            if resp.status_code == 200:
                self._accepted_friends.add(target_uid)
                nick = ""
                try:
                    info = ProtoBuf(resp.content).protobuf()
                    nick = info.get("3") or ""
                except Exception:
                    pass
                print(f"[{self.uid[:8]}] [FRIEND ACCEPT] uid={target_uid} ({nick}) OK")
                return True
            print(f"[{self.uid[:8]}] [FRIEND ACCEPT] uid={target_uid} HTTP {resp.status_code}")
            return False
        except Exception as e:
            print(f"[{self.uid[:8]}] [FRIEND ACCEPT ERROR] uid={target_uid}: {e}")
            return False

    def _handle_incoming_friend_packet(self, payload: bytes) -> bool:
        """Detect incoming 0600 friend request packets and trigger auto-accept."""
        if not self.auto_accept_friend or not payload:
            return False
        try:
            decoded = ProtoBuf(payload).protobuf()
        except Exception:
            return False
        if not isinstance(decoded, dict):
            return False
        f1 = decoded.get("1")
        f2 = decoded.get("2")
        f4 = decoded.get("4")
        f5 = decoded.get("5")
        if (
            f1 == int(self.account_uid)
            and f2 == 6
            and f4 == 1
            and isinstance(f5, dict)
        ):
            target_uid = f5.get("1")
            f12 = f5.get("12")
            if (
                isinstance(target_uid, int)
                and target_uid > 0
                and target_uid != int(self.account_uid)
                and f12 == 8
            ):
                print(f"[{self.uid[:8]}] [ONLINE] Friend request from uid={target_uid} -> auto-accepting...")
                asyncio.create_task(self._confirm_friend_request(target_uid))
                return True
        return False

    async def _send_chat_reply(self, chat_id: int, chat_type: int, text: str):
        if not self.chat_writer or self.chat_writer.is_closing() or not self.pgen:
            return
        try:
            pkt = self.pgen.send_chat(chat_id, chat_type, text)
            self.chat_writer.write(pkt)
            await self.chat_writer.drain()
        except Exception as e:
            print(f"[{self.uid[:8]}] [CHAT SEND ERROR] {e}")

    async def _subscribe_team_chat(self, owner_uid: int, raw_team_id: str):
        if not self.chat_writer or self.chat_writer.is_closing() or not self.pgen or not raw_team_id:
            return
        try:
            pkt = self.pgen.auth_team_chat(owner_uid, raw_team_id)
            self.chat_writer.write(pkt)
            await self.chat_writer.drain()
            self.current_team_chat_id = str(raw_team_id)
            print(f"[{self.uid[:8]}] [CHAT] Team chat subscribed (owner={owner_uid} team={raw_team_id})")
        except Exception as e:
            print(f"[{self.uid[:8]}] [TEAM CHAT AUTH ERROR] {e}")

    async def _play_file_into_udp(self, audio_file: str, cleanup: bool = False):
        try:
            frames = await opus_frames_from_file(audio_file)
        finally:
            if cleanup and os.path.exists(audio_file):
                try:
                    os.remove(audio_file)
                    parent_dir = os.path.dirname(audio_file)
                    if os.path.basename(parent_dir).startswith("musicff_"):
                        os.rmdir(parent_dir)
                except Exception:
                    pass
        if not frames:
            print(f"[{self.uid[:8]}] [AUDIO] No Opus frames produced for {audio_file}")
            return False
        udp = self._active_voice_client
        if udp is None or not getattr(udp, "is_running", False):
            return False
        udp.queue.clear()
        udp.queue.extend(frames)
        print(f"[{self.uid[:8]}] [AUDIO] Queued {len(frames)} frames ({len(frames)*0.02:.1f}s)")
        return True

    async def _download_and_play_youtube(self, url: str, title: str, reply_id: int, chat_type: int):
        tmp_dir = tempfile.mkdtemp(prefix="musicff_")
        out_tmpl = os.path.join(tmp_dir, "track.%(ext)s")
        target_mp3 = os.path.join(tmp_dir, "track.mp3")
        try:
            proc = await asyncio.create_subprocess_exec(
                sys.executable, "-m", "yt_dlp", "--js-runtimes", "node", "-x", "--audio-format", "mp3", "--audio-quality", "0",
                "-o", out_tmpl, "--no-playlist", url,
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
            )
            _, stderr = await proc.communicate()
            if proc.returncode != 0 or not os.path.exists(target_mp3):
                err_txt = stderr.decode("utf-8", errors="ignore")[:120]
                print(f"[{self.uid[:8]}] [YT DOWNLOAD ERROR] {err_txt}")
                await self._send_chat_reply(reply_id, chat_type, "[FF0000]Download failed! Try another song.")
                shutil.rmtree(tmp_dir, ignore_errors=True)
                return

            if self._active_voice_client is not None and getattr(self._active_voice_client, "is_running", False):
                ok = await self._play_file_into_udp(target_mp3, cleanup=True)
                msg = f"[00FF00]Now playing: [00FFFF]{_clean_track_title(title, 28)}" if ok else "[FF0000]Audio encode failed."
                await self._send_chat_reply(reply_id, chat_type, msg)
            elif self.current_room_id:
                self.busy = True
                trigger_music_pipeline(self, self.current_room_id, self.current_squad_id, audio_file=target_mp3, cleanup=True)
                await self._send_chat_reply(reply_id, chat_type, f"[00FF00]Now playing: [00FFFF]{_clean_track_title(title, 28)}")
            else:
                shutil.rmtree(tmp_dir, ignore_errors=True)
                await self._send_chat_reply(reply_id, chat_type, "[FFFF00]Saved to playlist! Invite bot or use /join <teamcode> to play.")
        except Exception as e:
            print(f"[{self.uid[:8]}] [YT PLAY ERROR] {e}")
            shutil.rmtree(tmp_dir, ignore_errors=True)
            await self._send_chat_reply(reply_id, chat_type, "[FF0000]Playback error! Please try again.")

    async def _chat_join_cmd(self, team_code: str, reply_id: int, chat_type: int):
        ok, msg = await self.run_host_bot(team_code, stay_in_team=True)
        reply = f"[00FF00]Joined team {team_code}. Connecting to voice…" if ok else f"[FF0000]Join failed: {msg}"
        await self._send_chat_reply(reply_id, chat_type, reply)

    async def _handle_chat_packet(self, payload: bytes):
        if not payload:
            return
        try:
            decoded = ProtoBuf(payload).protobuf()
        except Exception:
            return
        if not isinstance(decoded, dict):
            return
        f5 = decoded.get("5")
        if not isinstance(f5, dict):
            return
        sender_uid = f5.get("1")
        chat_id = f5.get("2")
        chat_type = f5.get("3") or 0
        message = f5.get("4")
        if not isinstance(sender_uid, int) or sender_uid <= 0 or sender_uid == int(self.account_uid or 0):
            return
        if isinstance(message, bytes):
            message = message.decode("utf-8", errors="ignore")
        if not isinstance(message, str) or not message.strip():
            return
        cmd = message.strip()
        reply_id = sender_uid if chat_type == 2 else (chat_id or self.current_squad_owner or sender_uid)
        low = cmd.lower()
        if low in ("/help", "/cmds"):
            await self._send_chat_reply(
                reply_id, chat_type,
                "[FFFF00]DOCK Music Bot Commands:\n"
                "[00FF00]/join <teamcode> - Join team\n"
                "[00FF00]/search <song> - Search YouTube\n"
                "[00FF00]/play <song name> - Play first match\n"
                "[00FF00]/play [num] - Play / show playlist\n"
                "[00FF00]/remove <num> - Remove song\n"
                "[00FF00]/stop - Stop music\n"
                "[00FF00]/leave - Leave team\n"
                "[00FF00]/status - Bot status"
            )
        elif low.startswith("/join"):
            tc = "".join(ch for ch in cmd[5:] if ch.isdigit())
            if not tc:
                await self._send_chat_reply(reply_id, chat_type, "[FF0000]Usage: /join <teamcode>")
                return
            await self._send_chat_reply(reply_id, chat_type, f"[00FFFF]Joining team {tc}...")
            asyncio.create_task(self._chat_join_cmd(tc, reply_id, chat_type))
        elif low.startswith("/search "):
            query = cmd[8:].strip()
            if not query:
                await self._send_chat_reply(reply_id, chat_type, "[FFFF00]Usage: /search <song name>")
                return
            await self._send_chat_reply(reply_id, chat_type, f"[00FFFF]Searching: {query}...")
            results = await search_youtube(query)
            self.temp_search_results = results
            if not results:
                await self._send_chat_reply(reply_id, chat_type, "[FF0000]No results found.")
                return
            self.playlist_chat_id = reply_id
            lines = [f"[FFFF00]Search: {query}"]
            for i, r in enumerate(results):
                clean_t = _clean_track_title(r["title"], max_len=24)
                dur = r.get("duration") or "?"
                lines.append(f"[FFFFFF]{i+1}. [00FFFF]{clean_t} [AAAAAA]({dur})")
            lines.append("[00FF00]Reply 1-5 to play")
            await self._send_chat_reply(reply_id, chat_type, "\n".join(lines))
        elif low == "/search":
            await self._send_chat_reply(reply_id, chat_type, "[FFFF00]Usage: /search <song name>")
        elif cmd in ("1", "2", "3", "4", "5") and self.temp_search_results:
            if self.playlist_chat_id in (None, chat_id, reply_id, sender_uid):
                idx = int(cmd) - 1
                if 0 <= idx < len(self.temp_search_results):
                    selected = self.temp_search_results[idx]
                    self.music_playlist.append(selected)
                    self.temp_search_results.clear()
                    self.playlist_chat_id = None
                    clean_t = _clean_track_title(selected["title"], max_len=28)
                    await self._send_chat_reply(reply_id, chat_type, f"[00FF00]Loading: [00FFFF]{clean_t}")
                    asyncio.create_task(self._download_and_play_youtube(selected["url"], clean_t, reply_id, chat_type))
                else:
                    await self._send_chat_reply(reply_id, chat_type, "[FF0000]Invalid selection number.")
        elif low.startswith("/play "):
            arg = cmd[6:].strip()
            if arg.isdigit():
                idx = int(arg) - 1
                if 0 <= idx < len(self.music_playlist):
                    selected = self.music_playlist[idx]
                else:
                    await self._send_chat_reply(reply_id, chat_type, f"[FF0000]Invalid number! Total: {len(self.music_playlist)}")
                    return
            else:
                await self._send_chat_reply(reply_id, chat_type, f"[00FFFF]Searching: {arg}...")
                matches = await search_youtube(arg, limit=1)
                if not matches:
                    await self._send_chat_reply(reply_id, chat_type, "[FF0000]No song found. Try a title and artist.")
                    return
                selected = matches[0]
                self.music_playlist.append(selected)
            clean_t = _clean_track_title(selected["title"], max_len=28)
            await self._send_chat_reply(reply_id, chat_type, f"[00FF00]Loading: [00FFFF]{clean_t}")
            asyncio.create_task(self._download_and_play_youtube(selected["url"], clean_t, reply_id, chat_type))
        elif low == "/play":
            if not self.music_playlist:
                if self.current_room_id:
                    if self._active_voice_client is not None and getattr(self._active_voice_client, "is_running", False):
                        if not await self._play_file_into_udp(TRACK, cleanup=False):
                            await self._send_chat_reply(reply_id, chat_type, "[FF0000]Default audio failed. Check FFmpeg and s1.mp3.")
                            return
                    else:
                        self.busy = True
                        trigger_music_pipeline(self, self.current_room_id, self.current_squad_id, audio_file=TRACK)
                    await self._send_chat_reply(reply_id, chat_type, "[00FF00]Now playing: [00FFFF]Default Track")
                else:
                    await self._send_chat_reply(reply_id, chat_type, "[FFFF00]Playlist empty! Use /search <song>")
            else:
                lines = ["[FFFF00]Playlist:"]
                for i, s in enumerate(self.music_playlist[:8]):
                    clean_t = _clean_track_title(s["title"], max_len=24)
                    lines.append(f"[FFFFFF]{i+1}. [00FFFF]{clean_t}")
                lines.append("[00FF00]/play <num> | /remove <num>")
                await self._send_chat_reply(reply_id, chat_type, "\n".join(lines))
        elif low.startswith("/remove "):
            arg = cmd[8:].strip()
            if arg.isdigit():
                idx = int(arg) - 1
                if 0 <= idx < len(self.music_playlist):
                    rem = self.music_playlist.pop(idx)
                    await self._send_chat_reply(reply_id, chat_type, f"[00FF00]Removed: {rem['title'][:40]}")
                else:
                    await self._send_chat_reply(reply_id, chat_type, f"[FF0000]Invalid number! Total: {len(self.music_playlist)}")
            else:
                await self._send_chat_reply(reply_id, chat_type, "[FF0000]Usage: /remove <number>")
        elif low == "/leave":
            await self._stop_voice_session()
            self.busy = False
            self.current_room_id = None
            self.current_squad_id = None
            self.current_team_chat_id = None
            if self.online_writer and not self.online_writer.is_closing() and self.pgen:
                self.online_writer.write(self.pgen.leave_squad(self.account_uid or 1))
                await self.online_writer.drain()
            await self._send_chat_reply(reply_id, chat_type, "[00FF00]Left team.")
        elif low == "/stop":
            if self._active_voice_client is not None and getattr(self._active_voice_client, "queue", None):
                self._active_voice_client.stop_audio()
                await self._send_chat_reply(reply_id, chat_type, "[FF0000]Music stopped.")
            else:
                await self._send_chat_reply(reply_id, chat_type, "[FFFF00]Nothing is playing.")
        elif low == "/status":
            st = "Playing" if (self._active_voice_client and self._active_voice_client.queue) else ("Busy" if self.busy else "Ready")
            await self._send_chat_reply(reply_id, chat_type, f"[00FF00]Bot Online ({st}) | Playlist: {len(self.music_playlist)} | Region: {self.region}")
        elif cmd.startswith("/"):
            await self._send_chat_reply(reply_id, chat_type, "[FF0000]Unknown command! Use /help")

    async def _chat_keep_alive(self):
        ka_pkt = bytes.fromhex(f"02{self.region_code:02X}")
        while self.is_online and self.chat_writer and not self.chat_writer.is_closing():
            try:
                await asyncio.sleep(10)
                if self.chat_writer and not self.chat_writer.is_closing():
                    self.chat_writer.write(ka_pkt)
                    await asyncio.wait_for(self.chat_writer.drain(), timeout=3.0)
            except asyncio.CancelledError:
                break
            except Exception:
                break

    async def _read_chat_responses(self):
        try:
            while self.is_online and self.chat_reader:
                try:
                    header = await self.chat_reader.readexactly(5)
                    length = int.from_bytes(header[1:5], "big")
                    if length > 5_000_000:
                        break
                    body = await self.chat_reader.readexactly(length) if length else b""
                    if header[:2] == b"\x12\x00":
                        await self._handle_chat_packet(body)
                except asyncio.IncompleteReadError:
                    break
                except asyncio.CancelledError:
                    raise
                except Exception:
                    break
        except asyncio.CancelledError:
            pass

    def _handle_incoming_squad_packet(self, payload: bytes) -> bool:
        """Auto-accept incoming 0500 squad invites and play music when invited."""
        if not payload or not self.pgen:
            return False
        try:
            decoded = ProtoBuf(payload).protobuf()
        except Exception:
            return False
        if not isinstance(decoded, dict):
            return False
        f2 = decoded.get("2")
        f4 = decoded.get("4")
        f5 = decoded.get("5")
        if f2 == 5 and f4 == 3 and isinstance(f5, dict):
            owner_uid = f5.get("1")
            group_id = f5.get("8")
            if owner_uid and group_id:
                self._last_invite_owner = owner_uid
                print(f"[{self.uid[:8]}] [ONLINE] Squad invite from uid={owner_uid} group={group_id} -> accepting...")
                async def _accept():
                    try:
                        if self.online_writer and not self.online_writer.is_closing():
                            self.online_writer.write(self.pgen.accept_squad(owner_uid, group_id))
                            await self.online_writer.drain()
                    except Exception as e:
                        print(f"[{self.uid[:8]}] [INVITE ACCEPT ERROR] {e}")
                asyncio.create_task(_accept())
                return True
        if not self.busy and f2 == 5 and f4 != 3 and isinstance(f5, dict):
            sq = f5.get("1")
            owner_uid = self._last_invite_owner or sq or self.account_uid
            print(f"[{self.uid[:8]}] [TEAM F5] f4={f4} fields={ {k: f5.get(k) for k in ('1','14','16','17','31','33') if f5.get(k) is not None} }")
            for rk in ("17", "14", "31", "33"):
                rv = f5.get(rk)
                if rv:
                    raw_team_id = str(rv)
                    rv_str = raw_team_id
                    for _pfx in ("VN_", "BB_", "IDC1_"):
                        if rv_str.startswith(_pfx):
                            rv_str = rv_str[len(_pfx):]
                            break
                    if rv_str.isdigit() or "_" in rv_str:
                        print(f"[{self.uid[:8]}] [INVITE] Joined squad -> room={rv_str} (playing music)")
                        self.current_room_id = rv_str
                        self.current_squad_id = sq
                        self.current_squad_owner = owner_uid
                        asyncio.create_task(self._subscribe_team_chat(owner_uid, raw_team_id))
                        self.busy = True
                        trigger_music_pipeline(self, rv_str, sq)
                        return True
        return False

    async def _read_responses(self):
        try:
            while self.is_online:
                try:
                    header = await self.online_reader.readexactly(5)
                    length = int.from_bytes(header[1:5], "big")
                    if length > 5_000_000:
                        self.is_online = False
                        break
                    body = await self.online_reader.readexactly(length) if length else b""
                    if header[:2] == b"\x06\x00" and self._handle_incoming_friend_packet(body):
                        continue
                    if header[:2] == b"\x05\x00" and self._handle_incoming_squad_packet(body):
                        continue
                    if self.packet_queue.full():
                        self.packet_queue.get_nowait()
                    self.packet_queue.put_nowait(header + body)
                except asyncio.IncompleteReadError:
                    self.is_online = False
                    break
                except asyncio.CancelledError:
                    raise
                except Exception:
                    self.is_online = False
                    break
        except asyncio.CancelledError:
            pass

    async def _reconnect_loop(self):
        backoff = 15
        while not self._stop_reconnect:
            if not self.is_online and not self.busy:
                await asyncio.sleep(backoff)
                if self.busy or self._stop_reconnect or self.is_online:
                    continue
                try:
                    await self.login_and_connect()
                    backoff = 15
                except Exception as e:
                    print(f"[{self.uid[:8]}] Reconnect failed: {e} (retry in {backoff}s)")
                    backoff = min(backoff * 2, 120)
            await asyncio.sleep(5)

    async def start(self):
        try:
            await self.login_and_connect()
        except Exception as exc:
            self.is_online = False
            print(f"[Manager] Initial connection failed ({type(exc).__name__})")
            if self._stop_reconnect:
                print("[Manager] Account rejected. Reconnect disabled.")
                return
            print("[Manager] Retrying in 15 seconds.")
        self.reconnect_task = asyncio.create_task(self._reconnect_loop())

    async def close(self):
        self._stop_reconnect = True
        self.is_online = False
        if self.keepalive_task: self.keepalive_task.cancel()
        if self.reconnect_task: self.reconnect_task.cancel()
        await self._safe_close_connection()

    def is_available(self) -> bool:
        # 10-minute safety timeout
        if self.busy and hasattr(self, '_busy_start_time') and time.time() - self._busy_start_time > 600:
            self.busy = False
        return self.is_online and not self.busy and time.time() >= self.cooldown_until

    async def run_host_bot(self, team_code: str, stay_in_team: bool = False) -> Tuple[bool, str]:
        async with self.lock:
            if self.busy: return False, "Bot is busy playing music in another team"
            self.busy = True
            self._busy_start_time = time.time()
        try:
            success, msg = await host_and_invite_once(self, team_code, stay_in_team=stay_in_team)
            if not success:
                self.busy = False
            return success, msg
        except Exception as e:
            self.busy = False
            return False, str(e)


#AccountManager
class AccountManager:
    def __init__(self, accounts_file: Optional[str] = None):
        self.bots: List[BotInstance] = []
        self._rr_index = 0  # round-robin index
        self.load_accounts(accounts_file)

    def load_accounts(self, filename):
        for uid, password in read_accounts(filename):
            self.bots.append(BotInstance(uid, password))

    async def start_all(self):
        tasks = [bot.start() for bot in self.bots]
        await asyncio.gather(*tasks)
        online = sum(1 for b in self.bots if b.is_online)
        print(f"[Manager] {online}/{len(self.bots)} bot online")

    async def get_available_bot(self) -> Optional[BotInstance]:
        n = len(self.bots)
        for i in range(n):
            bot = self.bots[(self._rr_index + i) % n]
            if bot.is_available():
                self._rr_index = (self._rr_index + i + 1) % n
                return bot
        return None

    def status(self) -> Dict:
        total   = len(self.bots)
        online  = sum(1 for b in self.bots if b.is_online)
        busy    = sum(1 for b in self.bots if b.busy)
        free    = sum(1 for b in self.bots if b.is_available())
        return {"total": total, "online": online, "busy": busy, "free": free}

    async def invite_and_host(self, team_code: str) -> Dict:
        bot = await self.get_available_bot()
        if not bot:
            st = self.status()
            if st["online"] == 0:
                return {"success": False, "message": "No bots online"}
            return {
                "success": False,
                "message": f"All bots busy ({st['busy']}/{st['online']} active)"
            }
        success, msg = await bot.run_host_bot(team_code)
        return {"success": success, "message": msg}


#Flask API.
app = Flask(__name__)
manager = None
loop = None

def run_async(coro):
    future = asyncio.run_coroutine_threadsafe(coro, loop)
    return future.result()

@app.route('/join', methods=['GET'])
def join_endpoint():
    team_code = request.args.get('tc')
    if not team_code or not team_code.isdigit():
        return jsonify({"success": False, "message": "Missing or invalid tc parameter"}), 400
    result = run_async(manager.invite_and_host(team_code))
    return jsonify(result)

@app.route('/status', methods=['GET'])
def status_endpoint():
    return jsonify(manager.status())

def start_flask():
    app.run(host=os.getenv('BOT_HOST', '127.0.0.1'), port=8080, debug=False, use_reloader=False)


if __name__ == "__main__":
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    manager = AccountManager()
    if not manager.bots:
        raise SystemExit("Add a UID:password line to accounts.txt next to main.py")
    loop.run_until_complete(manager.start_all())
    threading.Thread(target=start_flask, daemon=True).start()
    try:
        loop.run_forever()
    except KeyboardInterrupt:
        for bot in manager.bots:
            loop.run_until_complete(bot.close())
