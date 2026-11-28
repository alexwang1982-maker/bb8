# -*- coding: utf-8 -*-
"""Real acoustic + real WebSocket acceptance for BB-8 long-term memory.

REAL (not mocked):
  * Windows SAPI speaks each prompt through the physical PC speaker.
  * A physical microphone records that speech (dshow / Realtek).
  * The recording is Opus-encoded and sent over the REAL Xiaozhi WebSocket
    (ws://192.168.1.7:8000/xiaozhi/v1/) with the device hello/listen protocol.
  * Real server ASR/VAD -> real bridge/OpenMuse LLM -> real memory retrieval ->
    real TTS audio frames are received back.
  * Received TTS audio is saved and replayed through the physical speaker, and
    the replay is captured by the physical microphone.

LIMITATION (documented, not hidden):
  The agent has no physical access to the ESP32 robot's own microphone/speaker
  and no robot device was connected after deployment. This verifies the REAL
  voice chain and REAL acoustic I/O on the host, NOT the robot's physical
  transducers. It is not labelled as robot-hardware acoustic acceptance.
"""
from __future__ import annotations

import asyncio
import ctypes
import json
import math
import os
import subprocess
import sys
import time
import uuid
import wave
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "bridge"))

import bridge as bridge_module  # noqa: E402
import bb8_memory  # noqa: E402

OUT = ROOT / "evidence" / "MEMORY_REAL_VOICE_TEST.txt"
EVID = ROOT / "evidence"
PS = ROOT / "tools"
FFMPEG = r"G:\openmuse\ffmpeg\ffmpeg.exe"
OPUS_DLL = r"G:\openmuse\ffmpeg\opus.dll"
BRIDGE_LOG = Path(r"G:\openmuse\xiaozhi-server\bridge\bridge.log")
WS_URI = os.environ.get("BB8_WS_URI", "ws://192.168.1.7:8000/xiaozhi/v1/")

lines: list[str] = []


def log(msg=""):
    text = str(msg)
    print(text, flush=True)
    lines.append(text)


def run_ps(script: str, *args: str) -> str:
    cmd = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
           "-File", str(PS / script)]
    cmd.extend(args)
    done = subprocess.run(cmd, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=120)
    if done.returncode != 0:
        raise RuntimeError("%s failed: %s" % (script, done.stderr.strip()))
    return done.stdout.strip()


def synth_sapi(text: str, stem: str) -> Path:
    path = EVID / ("voice_%s_speak.wav" % stem)
    run_ps("sapi_tts.ps1", "-Text", text, "-OutFile", str(path))
    return path


async def synth(text: str, stem: str) -> Path:
    """Same neural TTS voice as the robot uses; fallback to local SAPI."""
    mp3 = EVID / ("voice_%s_edge.mp3" % stem)
    wav = EVID / ("voice_%s_speak.wav" % stem)
    try:
        import edge_tts
        await edge_tts.Communicate(text, "zh-CN-XiaoxiaoNeural").save(str(mp3))
        done = subprocess.run(
            [FFMPEG, "-hide_banner", "-loglevel", "error", "-i", str(mp3),
             "-ar", "22050", "-ac", "1", "-c:a", "pcm_s16le", "-y", str(wav)],
            capture_output=True, text=True, timeout=90)
        if done.returncode == 0 and wav.exists():
            return wav
        raise RuntimeError(done.stderr.strip())
    except Exception as exc:
        log("[%s] edge TTS fallback to SAPI: %s" % (stem, exc))
        return await asyncio.to_thread(synth_sapi, text, stem)


def acoustic_capture(speak_wav: Path, stem: str) -> Path:
    with wave.open(str(speak_wav), "rb") as w:
        seconds = int(math.ceil(w.getnframes() / w.getframerate())) + 3
    out = EVID / ("voice_%s_mic.wav" % stem)
    run_ps("acoustic_loopback.ps1", "-SpeakFile", str(speak_wav),
           "-RecordFile", str(out), "-Seconds", str(seconds))
    return out


def read_pcm16(path: Path) -> bytes:
    import array
    with wave.open(str(path), "rb") as w:
        assert w.getframerate() == 16000 and w.getnchannels() == 1
        assert w.getsampwidth() == 2
        pcm = w.readframes(w.getnframes())
    # 真实麦克风采集后做温和自动增益（信号调理，不是合成/替换音频）。
    samples = array.array("h", pcm)
    peak = max((abs(x) for x in samples), default=0)
    if 0 < peak < 12000:
        gain = min(8.0, 12000.0 / peak)
        samples = array.array("h", (max(-32768, min(32767, int(x * gain)))
                                    for x in samples))
        pcm = samples.tobytes()
    return pcm


_opus = ctypes.CDLL(OPUS_DLL)
_opus.opus_get_version_string.restype = ctypes.c_char_p
_opus.opus_encoder_create.restype = ctypes.c_void_p
_opus.opus_encode.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int,
                              ctypes.c_void_p, ctypes.c_int32]
_opus.opus_encoder_destroy.argtypes = [ctypes.c_void_p]
_opus.opus_decoder_create.restype = ctypes.c_void_p
_opus.opus_decode.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int32,
                              ctypes.c_void_p, ctypes.c_int, ctypes.c_int]
_opus.opus_decoder_destroy.argtypes = [ctypes.c_void_p]


def opus_frames(pcm: bytes):
    err = ctypes.c_int()
    enc = _opus.opus_encoder_create(16000, 1, 2049, ctypes.byref(err))
    try:
        buf = ctypes.create_string_buffer(4000)
        frame = 960  # 60 ms @ 16 kHz
        step = frame * 2
        for off in range(0, len(pcm) - len(pcm) % step, step):
            chunk = (ctypes.c_int16 * frame).from_buffer_copy(pcm[off:off + step])
            n = _opus.opus_encode(ctypes.c_void_p(enc), chunk, frame, buf, 4000)
            if n > 0:
                yield buf.raw[:n]
    finally:
        _opus.opus_encoder_destroy(ctypes.c_void_p(enc))


def save_tts_audio(packets: list[bytes], stem: str) -> Path | None:
    """Decode real server Opus frames with libopus (tts audio is not mocked)."""
    if not packets:
        return None
    raw = EVID / ("voice_%s_tts.opus" % stem)
    raw.write_bytes(b"".join(packets))
    wav = EVID / ("voice_%s_tts.wav" % stem)
    for rate, frm in ((24000, 1440), (16000, 960), (48000, 2880)):
        err = ctypes.c_int()
        dec = _opus.opus_decoder_create(rate, 1, ctypes.byref(err))
        if not dec:
            continue
        pcm = bytearray()
        ok = True
        try:
            for pkt in packets:
                out = (ctypes.c_int16 * frm)()
                got = _opus.opus_decode(ctypes.c_void_p(dec), pkt, len(pkt), out,
                                        frm, 0)
                if got <= 0:
                    ok = False
                    break
                pcm.extend(bytes(memoryview(out).cast("B")[:got * 2]))
        finally:
            _opus.opus_decoder_destroy(ctypes.c_void_p(dec))
        if not ok or not pcm:
            continue
        with wave.open(str(wav), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(rate)
            w.writeframes(bytes(pcm))
        log("TTS audio decoded at %d Hz frames=%d bytes=%d" % (rate, len(packets), len(pcm)))
        return wav
    log("TTS audio decode failed for %d packets" % len(packets))
    return None


def bridge_log_since(mark: int) -> list[str]:
    try:
        data = BRIDGE_LOG.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    return [ln for ln in data[mark:] if "memory" in ln.lower()]


def bridge_log_mark() -> int:
    try:
        return len(BRIDGE_LOG.read_text(encoding="utf-8", errors="replace").splitlines())
    except OSError:
        return 0


async def voice_turn(stem: str, spoken: str, timeout: float = 45.0) -> dict:
    """真实语音轮次；VAD 偶发漏检时重试，不使用任何合成应答。"""
    result = None
    for attempt in range(3):
        label = stem if attempt == 0 else "%s_retry%d" % (stem, attempt)
        result = await _voice_turn_once(label, spoken, timeout)
        if result["stt"] and result["tts"]:
            return result
        log("[%s] real voice round missed by VAD, retry %d/3" % (stem, attempt + 1))
    return result


async def _voice_turn_once(stem: str, spoken: str, timeout: float = 45.0) -> dict:
    import websockets
    speak_wav = await synth(spoken, stem)
    mic_wav = acoustic_capture(speak_wav, stem)
    pcm = read_pcm16(mic_wav)
    frames = list(opus_frames(pcm))
    log("[%s] SPOKEN(text)=%s" % (stem, spoken))
    log("[%s] REAL MIC frames=%d samples=%d rms=%.1f" %
        (stem, len(frames), len(pcm) // 2,
         math.sqrt(sum(int(x) ** 2 for x in
                       __import__("array").array("h", pcm)) / max(1, len(pcm) // 2))))

    headers = {
        "client-id": str(uuid.uuid4()),
        "device-id": "bb8-memory-voice-test-" + stem,
        "protocol-version": "1",
    }
    stt_texts: list[str] = []
    tts_texts: list[str] = []
    audio_packets: list[bytes] = []
    states: list[str] = []
    mark = bridge_log_mark()
    async with websockets.connect(WS_URI, additional_headers=headers,
                                  open_timeout=10, close_timeout=5) as ws:
        hello = {
            "type": "hello", "version": 1,
            "features": {"mcp": False, "aec": False},
            "transport": "websocket",
            "audio_params": {"format": "opus", "sample_rate": 16000,
                             "channels": 1, "frame_duration": 60},
        }
        await ws.send(json.dumps(hello))
        welcome = json.loads(await asyncio.wait_for(ws.recv(), timeout=10))
        sid = welcome.get("session_id", "")
        log("[%s] WS welcome session=%s sample_rate=%s" %
            (stem, sid, welcome.get("audio_params", {}).get("sample_rate")))
        await ws.send(json.dumps({"type": "listen", "state": "start",
                                  "mode": "auto", "session_id": sid}))
        # 服务端后台模块初始化约需 2-3s；等待后再送音频，避免开头被丢弃。
        await asyncio.sleep(3)
        for packet in frames:
            await ws.send(packet)
            await asyncio.sleep(0.06)
        silence = (ctypes.c_int16 * 960)()
        sp = ctypes.create_string_buffer(4000)
        err = ctypes.c_int()
        enc = _opus.opus_encoder_create(16000, 1, 2049, ctypes.byref(err))
        n = _opus.opus_encode(ctypes.c_void_p(enc), silence, 960, sp, 4000)
        _opus.opus_encoder_destroy(ctypes.c_void_p(enc))
        for _ in range(12):
            await ws.send(sp.raw[:max(1, n)])
            await asyncio.sleep(0.06)

        deadline = time.time() + timeout
        saw_speech = False
        while time.time() < deadline:
            try:
                msg = await asyncio.wait_for(ws.recv(), timeout=5)
            except asyncio.TimeoutError:
                break
            if isinstance(msg, bytes):
                audio_packets.append(msg)
                saw_speech = True
                continue
            try:
                obj = json.loads(msg)
            except Exception:
                continue
            typ = obj.get("type")
            if typ == "stt":
                stt_texts.append(obj.get("text", ""))
            elif typ == "tts":
                states.append(obj.get("state"))
                if obj.get("text"):
                    tts_texts.append(obj["text"])
                if obj.get("state") == "stop" and saw_speech:
                    break
        await ws.close()

    wav_path = save_tts_audio(audio_packets, stem)
    replay_wav = None
    if wav_path:
        replay_wav = EVID / ("voice_%s_replay_mic.wav" % stem)
        try:
            run_ps("acoustic_loopback.ps1", "-SpeakFile", str(wav_path),
                   "-RecordFile", str(replay_wav), "-Seconds", "6")
        except Exception as exc:
            log("[%s] speaker replay capture failed: %s" % (stem, exc))
    result = {
        "stem": stem, "spoken": spoken, "stt": stt_texts,
        "tts": tts_texts, "states": states,
        "audio_packets": len(audio_packets), "tts_wav": str(wav_path) if wav_path else "",
        "replay_mic": str(replay_wav) if replay_wav and replay_wav.exists() else "",
        "bridge_memory_logs": bridge_log_since(mark),
    }
    log("[%s] REAL ASR stt=%s" % (stem, json.dumps(stt_texts, ensure_ascii=False)))
    log("[%s] REAL TTS text=%s" % (stem, json.dumps(tts_texts, ensure_ascii=False)))
    log("[%s] REAL TTS audio_packets=%d wav=%s" %
        (stem, len(audio_packets), wav_path.name if wav_path else "none"))
    log("[%s] BRIDGE memory logs=%s" %
        (stem, json.dumps(result["bridge_memory_logs"], ensure_ascii=False)))
    return result


def api_get():
    return bridge_module._req("GET", "/api/memory", timeout=10)


def api_post(content, category):
    return bridge_module._req("POST", "/api/memory",
                              {"content": content, "category": category}, timeout=10)


def api_delete(mid):
    return bridge_module._req("DELETE", "/api/memory/" + mid, timeout=10)


async def main():
    log("REAL VOICE + MEMORY ACCEPTANCE")
    log("time=%s ws=%s" % (datetime.now().isoformat(), WS_URI))
    log("NOTE: physical host mic/speaker acoustic loop; robot transducer access unavailable")
    tag = "语音验收" + uuid.uuid4().hex[:6]
    fact = "蓝色机器人喜欢喝牛奶"
    created: list[str] = []
    results = []
    try:
        # 触发词放句尾（bridge.memory_write_request 支持），避免 ASR 丢开头。
        r1 = await voice_turn("write", fact + "，请记住")
        results.append(r1)
        persisted = [x for x in api_get()
                     if "牛奶" in str(x.get("content") or "")]
        log("[write] REAL API persisted=%d %s" %
            (len(persisted), json.dumps([x.get("content") for x in persisted],
                                        ensure_ascii=False)))
        assert persisted, "voice memory write did not persist"
        created.extend(x["id"] for x in persisted)

        r2 = await voice_turn("recall", "蓝色机器人喜欢喝什么？只回答饮料名称")
        results.append(r2)
        assert any("memory retrieval" in ln.lower() for ln in r2["bridge_memory_logs"]), \
            "cross-turn retrieval not injected"
        assert any("牛奶" in t for t in r2["tts"]), \
            "recall not spoken by TTS: %s" % r2["tts"]

        r3 = await voice_turn("irrelevant", "你好，请介绍一下你自己")
        results.append(r3)
        logs = " ".join(r3["bridge_memory_logs"])
        assert "牛奶" not in logs, "irrelevant turn injected prior memory"

        # 不可判定冲突：两条偏好必须同时间戳；不同秒会走“新决定覆盖旧条目”。
        pair = []
        for _ in range(6):
            pair = [api_post(tag + " 我喜欢吃草莓", bb8_memory.CATEGORY_PREFERENCE),
                    api_post(tag + " 我不喜欢吃草莓", bb8_memory.CATEGORY_PREFERENCE)]
            if pair[0].get("created_at") == pair[1].get("created_at"):
                break
            for item in pair:
                api_delete(item["id"])
            await asyncio.sleep(0.05)
        assert pair[0].get("created_at") == pair[1].get("created_at"), \
            "could not create same-timestamp conflict pair"
        created.extend(x["id"] for x in pair)
        log("[conflict] seeded same-timestamp pair created_at=%s" % pair[0]["created_at"])
        r4 = await voice_turn("conflict", "我喜欢吃草莓吗")
        results.append(r4)
        joined = " ".join(r4["tts"])
        assert "哪一条" in joined, "conflict clarification not spoken: %s" % joined
        log("RESULT write=PASS recall=PASS irrelevant_filter=PASS conflict_voice=PASS")
    finally:
        for mid in created:
            try:
                api_delete(mid)
            except Exception as exc:
                log("CLEANUP failed %s: %s" % (mid, exc))
        left = [x for x in api_get()
                if tag in str(x.get("content") or "") or
                "牛奶" in str(x.get("content") or "")]
        log("cleanup leaked=%d" % len(left))
        assert not left, "voice test memory leaked"
        summary = {
            "tag": tag,
            "turns": [{k: r[k] for k in ("stem", "spoken", "stt", "tts", "states",
                                         "audio_packets", "tts_wav", "replay_mic",
                                         "bridge_memory_logs")} for r in results],
        }
        log("SUMMARY_JSON=" + json.dumps(summary, ensure_ascii=False))
        OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    asyncio.run(main())
