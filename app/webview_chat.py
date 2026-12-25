"""WebView2-backed chat window bridge (incremental migration)."""
from __future__ import annotations

import threading
import time
from pathlib import Path

from .chat_log import ChatSessionLog
from .config import CHAT_HISTORY_MESSAGES, MAX_INPUT_CHARS
from .tts import StreamSpeechChunker
from .webview_assets import inject_canonical_assets

WINDOW_ID = "chat"
GREETING = "嗨~我是大肥鱼，你的桌面宠物！"


class WebChatWindow:
    """The WebView2 chat window (the legacy Tk chat window was removed)."""

    def __init__(self, app) -> None:
        self.app = app
        self.win = app.root
        self.session_log: ChatSessionLog | None = None
        self._opened = False
        self._ready = False
        self._busy = False
        self._document: dict | None = None
        self._screenshot: dict | None = None
        self._typing = False
        self._pending_text = ""
        self._last_message_has_image = False
        self._last_sticker_path = ""
        self._mic_active = False
        self._speech_input = None
        self._mic_available = False
        self._mic_probe_job = None
        self._mic_probe_busy = False
        self._mic_probe_generation = 0
        self._mic_base = ""
        self._mic_committed = ""
        self._mic_partial = ""
        self._mic_resume_after_reply = False
        self._mic_resume_job = None
        self._speech_token = None
        self._speaking_text = ""
        # Early speech while an LLM response is still streaming.  This is
        # intentionally separate from _speech_token: finishing the LLM stream
        # hands the TTS handle to the worker but audio playback may continue.
        self._speech_stream = None
        self._speech_buffer = None
        self._speech_raw_text = ""
        self._speech_attempted = False
        self._speech_suppressed = False
        self._speech_response_seq = 0

    # --------------------------------------------------------------- window
    @property
    def visible(self) -> bool:
        return bool(self._opened)

    def open(self) -> None:
        if self._opened:
            try:
                self.app.webui.host.focus(WINDOW_ID)
            except Exception:
                pass
            return
        try:
            from .win32_api import work_area
            wa = work_area()
            w, h = 470, 734
            x = int(wa[0] + max(20, (wa[2] - w) // 2))
            y = int(wa[1] + max(20, (wa[3] - h) // 2))
        except Exception:
            x, y = 200, 60
        self._opened = bool(self.app.webui.open(
            WINDOW_ID, "chat-live.html", x=x, y=y, width=470, height=734,
            title="大肥鱼~鲸鲸", frameless=True, show_in_taskbar=True,
            shadow=True, close_on_blur=False,
            min_width=380, min_height=520,
            on_event=self._on_event))
        if not self._opened:
            try:
                self.app._log("chat: WebView2 window failed to open")
            except Exception:
                pass

    def close(self) -> None:
        self._stop_mic_watch()
        self._cancel_mic_resume()
        self._finish_voice("closed")
        self._opened = False
        self._ready = False
        self._busy = False
        self._typing = False
        if self.session_log is not None:
            try:
                self.session_log.close()
            except Exception:
                pass
            self.session_log = None
        try:
            self.app.webui.close(WINDOW_ID)
        except Exception:
            pass

    def begin_session(self) -> None:
        if self.session_log is not None:
            return
        try:
            self.session_log = ChatSessionLog()
        except Exception:
            self.session_log = None
            return
        try:
            if not self.app.history.recent(CHAT_HISTORY_MESSAGES):
                self._log_message("pet", GREETING)
        except Exception:
            pass

    def _on_event(self, event: dict) -> None:
        kind = event.get("event")
        if kind == "closed":
            self._stop_mic_watch()
            self._cancel_mic_resume()
            self._finish_voice("closed")
            self._opened = False
            self._ready = False
            self._busy = False
            self._typing = False
            if self.session_log is not None:
                try:
                    self.session_log.close()
                except Exception:
                    pass
                self.session_log = None
            return
        if kind != "message":
            return
        payload = event.get("payload")
        if not isinstance(payload, dict):
            return
        typ = payload.get("type")
        if typ == "chat-ready":
            self._ready = True
            inject_canonical_assets(self.app.webui, WINDOW_ID)
            self._send_history()
            self._send_attachment()
            self._send({"type": "chat-busy", "value": self._busy})
            if self._speech_token is not None and self._speaking_text:
                self._send_speaking(self._speaking_text, True)
            self._start_mic_watch()
        elif typ == "chat-send":
            self._on_send(str(payload.get("text") or ""))
        elif typ == "chat-parse":
            self._on_parse(str(payload.get("kind") or ""))
        elif typ == "chat-replay":
            self.replay_voice(str(payload.get("text") or ""))
        elif typ == "chat-stop-speech":
            self._stop_speech()
        elif typ == "chat-voice-toggle":
            self._toggle_voice(str(payload.get("value") or ""))
        elif typ == "chat-attachment-remove":
            self._release_document_pages()
            self._document = None
            self._screenshot = None
            self._send_attachment()
        elif typ == "chat-clear":
            self._clear_history()
        elif typ == "chat-delete":
            self._delete_history_message(str(payload.get("id") or ""))
        elif typ == "chat-settings":
            try:
                self.app.open_settings()
            except Exception:
                pass

    def _send(self, payload: dict) -> None:
        if not self._opened:
            return
        self.app.webui.post(WINDOW_ID, payload)

    def _log_message(self, who: str, text: str) -> None:
        if self.session_log is not None:
            try:
                self.session_log.append(who, text)
            except Exception:
                pass

    # ------------------------------------------------------------- history
    def _asset_url(self, path) -> str:
        if not path:
            return ""
        try:
            return str(self.app.webui.asset_url(path) or "")
        except Exception:
            return ""

    def _history_payload(self) -> list[dict]:
        result: list[dict] = []
        try:
            entries = list(self.app.history.recent(CHAT_HISTORY_MESSAGES))
        except Exception:
            entries = []
        for entry in entries:
            try:
                text = str(entry.get("text", "") or "")
                image = str(entry.get("image", "") or "")
            except Exception:
                continue
            url = ""
            if image and Path(image).is_file():
                url = self._asset_url(image)
            if not text.strip() and not url:
                continue
            role = "pet" if entry.get("role") in ("pet", "assistant") else "user"
            result.append({"id": str(id(entry)), "role": role,
                           "text": text, "image": url})
        return result

    def _send_history(self) -> None:
        messages = self._history_payload()
        if not messages:
            messages = [{"role": "pet", "text": GREETING, "image": ""}]
        if messages:
            last = messages[-1]
            self._last_message_has_image = bool(last.get("image"))
        else:
            self._last_message_has_image = False
        self._send({"type": "chat-history", "messages": messages})

    def _append_message(self, role: str, text: str, image_path="",
                        record: bool = True) -> None:
        image = str(image_path or "")
        url = self._asset_url(image) if image and Path(image).is_file() else ""
        entry = None
        if record:
            try:
                entry = self.app.history.append(role, text, image=image)
                self.app.history.save()
            except Exception:
                pass
            self._log_message(role, text or (
                f"[表情] {Path(image).name if image else ''}"))
        self._last_message_has_image = bool(url)
        if url and role == "pet":
            try:
                self._last_sticker_path = str(Path(image).resolve())
            except Exception:
                self._last_sticker_path = image
        payload = {"type": "chat-message", "role": role,
                   "text": text, "image": url}
        if entry is not None:
            payload["id"] = str(id(entry))
        self._send(payload)

    def _history_entry_id(self, role: str, text: str) -> str:
        wanted = "pet" if role in ("pet", "assistant") else "user"
        try:
            for entry in reversed(self.app.history.messages):
                entry_role = ("pet" if entry.get("role") in ("pet", "assistant")
                              else "user")
                if entry_role == wanted and str(entry.get("text", "")) == str(text):
                    return str(id(entry))
        except Exception:
            pass
        return ""

    def _delete_history_message(self, entry_id: str) -> None:
        try:
            for entry in reversed(self.app.history.messages):
                if str(id(entry)) == str(entry_id):
                    if self.app.history.remove(entry):
                        self.app.history.save()
                        self._send_history()
                        self._toast("已删除这条消息")
                    return
        except Exception:
            pass
        self._toast("这条消息已不在历史记录中")

    def _clear_history(self) -> None:
        try:
            self.app.history.clear()
            self.app.history.save()
        except Exception:
            pass
        self._last_message_has_image = False
        self._last_sticker_path = ""
        self._send_history()

    # ------------------------------------------------------------- send flow
    def send(self, text: str | None = None) -> None:
        # The WebView page drives sending; this keeps the legacy method safe.
        if text is not None:
            self._on_send(text)

    def _on_send(self, raw_text: str) -> None:
        if self._busy:
            return
        text = str(raw_text or "").strip()
        if len(text) > MAX_INPUT_CHARS:
            text = text[:MAX_INPUT_CHARS]
        doc = self._document
        shot = self._screenshot
        if doc is not None and not doc.get("ready"):
            self._toast("文档读取中，请稍候…" if not doc.get("error")
                        else "文档读取失败，请移除后重试")
            return
        if doc is None and shot is None and not text:
            return
        was_dictating = self._mic_active
        if was_dictating:
            self._mic_resume_after_reply = True
            self._cancel_mic_resume()
        self._finish_voice("send" if was_dictating else "user")
        self._send({"type": "chat-input-clear"})
        if shot is not None:
            instruction = text or ("请详细查看这张截图，提取其中的文字、图标、"
                                   "图表和关键数据，并用中文解释。")
            shot_name = str(shot.get("name") or "截图")
            label = str(shot.get("label") or "截图")
            title = "图片解析" if label == "图片" else "截图学习"
            self._screenshot = None
            self._append_message("user",
                                 f"【{title}】{shot_name}\n{instruction}")
            self._send_attachment()
            self._set_busy(True)
            self._send_typing()
            self.app.request_vision_analysis(
                instruction, str(shot.get("path") or ""), self)
            return
        if doc is not None:
            instruction = text or ("请总结这份文档的核心内容、关键结论和重要信息。")
            doc_name = str(doc.get("name") or "文档")
            label = str(doc.get("label") or "文档")
            title = "PDF解析" if label == "PDF" else "文档学习"
            self._document = None
            self._append_message("user",
                                 f"【{title}】{doc_name}\n{instruction}")
            self._send_attachment()
            self._set_busy(True)
            self._send_typing()
            self.app.request_document_summary(instruction, doc, self)
            return
        self._append_message("user", text)
        self._set_busy(True)
        self._send_typing()
        self.app.request_chat(text, self)

    def _send_typing(self) -> None:
        self._typing = True
        self._pending_text = ""
        self._send({"type": "chat-typing"})

    def _set_busy(self, value: bool) -> None:
        self._busy = bool(value)
        self._send({"type": "chat-busy", "value": self._busy})

    # ------------------------------------------------------ early TTS streaming
    # CosyVoice2 / MeloTTS / Piper have a noticeable fixed per-call cost.
    # Waiting for the whole LLM reply before starting TTS compounds that
    # delay.  These helpers cut already-generated sentences out of the stream
    # and let the voice worker start playing while the rest of the reply is
    # still coming.

    def _stream_speech_allowed(self) -> bool:
        if self._speech_suppressed:
            return False
        try:
            voice = getattr(self.app, "voice", None)
            return bool(voice is not None and voice.streaming_enabled())
        except Exception:
            return False

    def _begin_stream_speech(self) -> bool:
        try:
            voice = getattr(self.app, "voice", None)
            if voice is None or not voice.streaming_enabled():
                return False
        except Exception:
            return False
        if self._speech_stream is not None:
            return True
        previous = self._speaking_text
        had_previous = self._speech_token is not None
        token = object()
        self._speech_token = token
        self._speaking_text = self._speech_raw_text
        if had_previous:
            # begin_stream() below stops the old utterance; drop its replay
            # highlight now instead of waiting for a stale callback.
            try:
                self._send_speaking(previous, False)
            except Exception:
                pass
        handle = None
        response_seq = self._speech_response_seq
        try:
            handle = self.app.start_speech_stream(
                on_done=lambda: self._on_stream_speech_done(token, response_seq))
        except Exception:
            handle = None
        if handle is None:
            if self._speech_token is token:
                self._speech_token = None
                self._speaking_text = ""
            return False
        self._speech_stream = handle
        return True

    def _queue_stream_pieces(self, pieces) -> None:
        for piece in pieces or ():
            if self._speech_suppressed:
                return
            if self._speech_stream is None:
                if self._speech_attempted:
                    return
                if not self._begin_stream_speech():
                    self._speech_attempted = True
                    return
                self._speech_attempted = True
            try:
                self._speech_stream.feed(piece)
            except Exception:
                self._abort_stream_speech()
                return

    def _feed_stream_speech(self, full: str, previous: str) -> None:
        if previous == "":
            # First delta of a new streamed answer.  Per-response state is
            # reset here; an actively playing older utterance (if any) is
            # stopped when this answer starts its own playback.
            self._speech_attempted = False
            self._speech_suppressed = False
            self._speech_raw_text = ""
            self._speech_buffer = None
            self._speech_response_seq += 1
            if self._speech_stream is not None:
                self._abort_stream_speech()
            if self._stream_speech_allowed():
                self._speech_buffer = StreamSpeechChunker()
        buffer = self._speech_buffer
        if buffer is None:
            return
        delta = full[len(previous):] if full.startswith(previous) else full
        if not delta:
            return
        self._speech_raw_text += delta
        self._queue_stream_pieces(buffer.feed(delta))

    def _abort_stream_speech(self) -> None:
        stream, self._speech_stream = self._speech_stream, None
        self._speech_buffer = None
        self._speech_raw_text = ""
        if stream is None:
            return
        try:
            self.app.stop_speech()
        except Exception:
            pass
        if self._speech_token is not None:
            old = self._speaking_text
            self._speech_token = None
            self._speaking_text = ""
            try:
                self._send_speaking(old, False)
            except Exception:
                pass
        try:
            self._schedule_mic_resume()
        except Exception:
            pass

    def _on_stream_speech_done(self, token, response_seq: int) -> None:
        def apply() -> None:
            if token is not self._speech_token:
                return
            text = self._speaking_text
            self._speech_token = None
            self._speaking_text = ""
            if response_seq == self._speech_response_seq:
                # If this callback fires before the reply is finalized, the
                # streaming attempt is over but the text stream is not; the
                # final speak_reply() call will then fall back to normal
                # speech.
                self._speech_stream = None
                self._speech_buffer = None
                self._speech_raw_text = ""
            # An old reply's audio can finish while a new reply is already
            # streaming its text.  Its stale callback must not tear down the
            # new reply's chunker/buffer.
            self._send_speaking(text, False)
            # If the worker failed before the reply was finalised, a normal
            # fallback utterance will run later.  Don't resume dictation
            # before that final utterance has finished.
            if not self._busy:
                self._schedule_mic_resume()
        try:
            self.app.post(apply)
        except Exception:
            pass

    def _finalize_stream_speech(self, final_text: str) -> None:
        stream = self._speech_stream
        buffer = self._speech_buffer
        if stream is None:
            return
        if not final_text.strip():
            self._abort_stream_speech()
            return
        raw = self._speech_raw_text
        pieces: list[str] = []
        # The final reply is stripped and may have a follow-up question
        # appended by the app.  Compare against the stripped streamed text so
        # trailing newlines do not hide that extra tail.
        prefix = raw.strip()
        if final_text.startswith(prefix):
            suffix = final_text[len(prefix):]
        else:
            suffix = ""
        if suffix and buffer is not None:
            self._speech_raw_text = prefix + suffix
            pieces.extend(buffer.feed(suffix))
        if buffer is not None:
            pieces.extend(buffer.flush())
        for piece in pieces:
            try:
                stream.feed(piece)
            except Exception:
                self._abort_stream_speech()
                return
        # From here on the session is finalised; finish() will end playback
        # once all queued pieces have been spoken.
        self._speech_stream = None
        self._speech_buffer = None
        self._speaking_text = final_text
        self._send_speaking(final_text, True)
        try:
            stream.finish()
        except Exception:
            self._abort_stream_speech()

    def stream_update(self, text: str) -> None:
        if not self._opened:
            return
        full = str(text or "")
        previous = self._pending_text
        self._pending_text = full
        self._send({"type": "chat-stream", "text": self._pending_text})
        self._feed_stream_speech(full, previous)

    def stream_done(self, text: str, error: str | None = None) -> None:
        final_text = text or "（吐了个泡泡）"
        if error:
            final_text = "呜…" + str(error)
            # Do not let audio that started during the stream keep playing
            # for a failed response (and do not re-speak it at the end).
            self._abort_stream_speech()
            self._speech_suppressed = False
        self._log_message("pet", final_text)
        self._typing = False
        payload = {"type": "chat-message", "role": "pet", "text": final_text}
        entry_id = self._history_entry_id("pet", final_text)
        if entry_id:
            payload["id"] = entry_id
        self._send(payload)
        self._set_busy(False)
        self._pending_text = ""
        if error and self._mic_resume_after_reply:
            # No spoken reply will follow a stream error; restore dictation
            # after the same grace period as a normal spoken reply.
            self._schedule_mic_resume()

    def _send_speaking(self, text: str, playing: bool) -> None:
        self._send({"type": "chat-speaking", "playing": bool(playing),
                    "text": str(text or "")})

    def _start_speech(self, text: str) -> None:
        text = str(text or "")
        if not text.strip():
            return
        if self._speech_stream is not None:
            # Explicit replay / direct speech replaces an early stream.
            self._abort_stream_speech()
            self._speech_attempted = True
        token = object()
        self._speech_token = token
        self._speaking_text = text
        self._send_speaking(text, True)
        try:
            self.app.speak_text(
                text, on_done=lambda: self._on_speech_done(token, text))
        except Exception:
            self._on_speech_done(token, text)

    def speak_reply(self, text: str) -> None:
        text = str(text or "")
        if self._speech_suppressed:
            # The user pressed stop while this reply was still streaming.
            self._abort_stream_speech()
            self._speech_attempted = True
            self._speech_suppressed = False
            return
        if self._speech_stream is not None:
            # Early sentence audio was already started from stream_update();
            # feed the last piece and let the worker finish instead of
            # starting a second, full-length utterance.
            self._finalize_stream_speech(text)
            return
        self._start_speech(text)

    def replay_voice(self, text: str, row=None) -> None:
        text = str(text or "")
        if self._speech_token is not None and text == self._speaking_text:
            self._stop_speech()
            return
        self._start_speech(text)

    def _stop_speech(self) -> None:
        stream_active = self._speech_stream is not None
        early_speech_in_progress = bool(
            self._speech_attempted or self._speech_buffer is not None)
        text = self._speaking_text
        self._speech_token = None
        self._speaking_text = ""
        self._speech_stream = None
        self._speech_buffer = None
        self._speech_raw_text = ""
        if self._busy and (stream_active or early_speech_in_progress):
            self._speech_suppressed = True
        try:
            self.app.stop_speech()
        except Exception:
            pass
        self._send_speaking(text, False)
        try:
            self._schedule_mic_resume()
        except Exception:
            pass

    def _on_speech_done(self, token=None, text: str = "") -> None:
        """Called by the TTS worker; marshal before touching Tk timers."""
        def apply() -> None:
            if token is not None and token is not self._speech_token:
                return
            if token is not None:
                self._speech_token = None
                self._speaking_text = ""
            self._send_speaking(text, False)
            self._schedule_mic_resume()
        try:
            self.app.post(apply)
        except Exception:
            pass

    def refresh_status(self) -> None:
        pass

    def set_status(self, text: str) -> None:
        self._toast(str(text or ""))

    def after_scroll(self) -> None:
        self._send({"type": "chat-scroll"})

    def scroll_to_row(self, row=None) -> None:
        self._send({"type": "chat-scroll"})

    # --------------------------------------------------------- assistant bits
    def _finish_assistant(self, text: str, error: str | None = None,
                          *, speak: bool = False) -> None:
        final_text = text or ""
        if error:
            final_text = "呜…" + str(error)
        if error or not speak:
            # Abort any early streamed audio before showing an error or a
            # non-spoken assistant result.
            self._abort_stream_speech()
            self._speech_suppressed = False
        if final_text:
            self._log_message("pet", final_text)
        self._typing = False
        payload = {"type": "chat-message", "role": "pet", "text": final_text}
        if final_text and not error:
            try:
                from .text_pages import split_summary_pages
                pages = split_summary_pages(final_text)
                if len(pages) > 1:
                    payload["pages"] = pages
            except Exception:
                pass
        entry_id = self._history_entry_id("pet", final_text)
        if entry_id:
            payload["id"] = entry_id
        self._send(payload)
        self._set_busy(False)
        self._pending_text = ""
        if speak and final_text and not error:
            self.speak_reply(final_text)

    def vision_analysis_done(self, summary: str, error: str | None = None) -> None:
        self._finish_assistant(summary, error, speak=bool(summary and not error))

    def document_summary_done(self, summary: str, error: str | None = None) -> None:
        self._finish_assistant(summary, error, speak=bool(summary and not error))

    def generated_image_done(self, path="", text: str = "",
                             error: str | None = None,
                             sticker: bool = False) -> None:
        if self._typing:
            self._typing = False
        self._set_busy(False)
        if error:
            message = str(error)
            self._append_message("pet", message, record=True)
            self.speak_reply(message)
            return
        caption = str(text or "画好了。")
        self.post_meme(path, caption)
        if sticker:
            try:
                seconds = float(self.app.cfg.get("appearance.meme_seconds", 4.0))
            except Exception:
                seconds = 4.0
            try:
                self.app._meme.play(path, seconds)
                self.app._present(force=True)
            except Exception:
                pass
        self.speak_reply(caption)

    def post_meme(self, path, text: str = "") -> None:
        self._append_message("pet", text, image_path=path, record=True)

    def post_learning(self, text: str) -> None:
        self._append_message("pet", text, record=True)
        self.speak_reply(text)

    def post_pet(self, text: str) -> None:
        if str(text or "").strip():
            self._append_message("pet", text, record=True)

    def sticker_space_available(self) -> bool:
        return not self._last_message_has_image

    def last_sticker_path(self) -> str:
        return self._last_sticker_path

    # ------------------------------------------------------------ attachments
    def _attachment_payload(self) -> dict:
        if self._document is not None:
            doc = self._document
            return {"kind": "doc",
                    "name": str(doc.get("name") or ""),
                    "label": str(doc.get("label") or "文档"),
                    "ready": bool(doc.get("ready")),
                    "error": str(doc.get("error") or ""),
                    "pages": len(doc.get("images") or []),
                    "visual": bool(doc.get("images"))}
        if self._screenshot is not None:
            shot = self._screenshot
            return {"kind": "image",
                    "name": str(shot.get("name") or "截图"),
                    "label": str(shot.get("label") or "截图"),
                    "ready": True, "error": "",
                    "preview": self._asset_url(shot.get("path") or "")}
        return {"kind": "none"}

    def _send_attachment(self) -> None:
        self._send({"type": "chat-attachment", **self._attachment_payload()})

    def attach_document(self, path: str, token: str = "",
                        label: str = "文档") -> None:
        if self._busy:
            return
        self._release_document_pages()
        self._screenshot = None
        self._document = {
            "path": path, "name": Path(path).name, "label": label,
            "kind": "", "text": "", "ready": False, "error": "",
            "token": token, "images": [],
        }
        self._send_attachment()

    def document_attached(self, path: str, text: str, kind: str,
                          token: str = "") -> None:
        doc = self._document
        if not doc or doc.get("path") != path:
            return
        if token and doc.get("token") and token != doc.get("token"):
            return
        doc.update({"text": text, "kind": kind, "ready": True, "error": ""})
        self._send_attachment()

    def document_pages_attached(self, path: str, pages, kind: str,
                                token: str = "") -> None:
        """A scan-only PDF: attach rendered page images for vision analysis."""
        doc = self._document
        if not doc or doc.get("path") != path:
            try:
                self.app.study.release_pdf_page_images(pages)
            except Exception:
                pass
            return
        if token and doc.get("token") and token != doc.get("token"):
            try:
                self.app.study.release_pdf_page_images(pages)
            except Exception:
                pass
            return
        doc.update({"text": "", "images": [str(item) for item in pages or []],
                    "kind": kind, "ready": True, "error": ""})
        self._send_attachment()

    def _release_document_pages(self, doc=None) -> None:
        item = self._document if doc is None else doc
        if not isinstance(item, dict):
            return
        pages = item.get("images") or []
        if not pages:
            return
        try:
            self.app.study.release_pdf_page_images(pages)
        except Exception:
            pass
        item["images"] = []

    def document_attach_failed(self, path: str, error: str,
                               token: str = "") -> None:
        doc = self._document
        if not doc or doc.get("path") != path:
            return
        if token and doc.get("token") and token != doc.get("token"):
            return
        doc.update({"ready": False, "error": str(error)})
        self._send_attachment()
        self._toast("文档读取失败，请移除后重试")

    def attach_screenshot(self, path: str, label: str = "截图") -> None:
        if self._busy:
            return
        self._release_document_pages()
        self._document = None
        self._screenshot = {"path": path, "name": Path(path).name,
                            "label": label}
        self._send_attachment()

    def screenshot_failed(self, error: str) -> None:
        self._toast("截图处理失败：" + str(error))

    # ------------------------------------------------------------- parse menu
    def _on_parse(self, kind: str) -> None:
        if self._busy:
            return
        if kind == "document":
            self.app.start_document_study(self)
        elif kind == "image":
            self.app.start_media_analysis(self)
        elif kind == "screenshot":
            self.app.start_study_capture(self)

    # ------------------------------------------------------------- voice input
    def _toast(self, text: str) -> None:
        if self._opened:
            self._send({"type": "chat-toast", "text": str(text or "")})

    def _start_mic_watch(self) -> None:
        self._stop_mic_watch()
        self._mic_probe_generation += 1
        self._apply_mic_availability(False)
        self._probe_mic_service()

    def _stop_mic_watch(self) -> None:
        self._mic_probe_generation += 1
        job = self._mic_probe_job
        self._mic_probe_job = None
        if job is not None:
            try:
                self.app.root.after_cancel(job)
            except Exception:
                pass
        self._mic_probe_busy = False

    def _probe_mic_service(self) -> None:
        if self._mic_probe_busy or not self._opened:
            return
        self._mic_probe_busy = True
        generation = self._mic_probe_generation

        def worker() -> None:
            available = False
            try:
                from .speech_input import funasr_service_available
                available = bool(funasr_service_available(0.35))
            except Exception:
                pass
            try:
                self.app.post(
                    lambda: self._mic_probe_done(generation, available))
            except Exception:
                pass

        threading.Thread(target=worker, daemon=True).start()

    def _mic_probe_done(self, generation: int, available: bool) -> None:
        self._mic_probe_busy = False
        if generation != self._mic_probe_generation or not self._opened:
            return
        self._apply_mic_availability(available)
        if self._opened:
            try:
                self._mic_probe_job = self.app.root.after(
                    2500, self._probe_mic_service)
            except Exception:
                self._mic_probe_job = None

    def _apply_mic_availability(self, available: bool) -> None:
        available = bool(available)
        changed = available != bool(self._mic_available)
        self._mic_available = available
        if not available and (self._mic_active or self._speech_input is not None):
            self._finish_voice("service")
        if self._opened and changed:
            self._send({"type": "chat-voice-available", "available": available})

    def _cancel_mic_resume(self) -> None:
        job = self._mic_resume_job
        self._mic_resume_job = None
        if job is not None:
            try:
                self.app.root.after_cancel(job)
            except Exception:
                pass

    def _schedule_mic_resume(self) -> None:
        if not self._mic_resume_after_reply or self._mic_active:
            return
        self._cancel_mic_resume()
        try:
            self._mic_resume_job = self.app.root.after(
                1000, self._resume_mic_after_reply)
        except Exception:
            self._mic_resume_job = None

    def _resume_mic_after_reply(self) -> None:
        self._mic_resume_job = None
        if not self._mic_resume_after_reply:
            return
        self._mic_resume_after_reply = False
        if self._mic_active or not self._mic_available or not self._opened:
            return
        self._send({"type": "chat-voice-resume"})

    def _finish_voice(self, reason: str = "user") -> None:
        if not self._mic_active and self._speech_input is None:
            return
        if reason != "send":
            self._mic_resume_after_reply = False
            self._cancel_mic_resume()
        speech = self._speech_input
        self._speech_input = None
        self._mic_active = False
        if speech is not None:
            try:
                speech.stop()
            except Exception:
                pass
        if self._mic_partial:
            self._mic_committed = " ".join(
                part for part in (self._mic_committed, self._mic_partial) if part)
            self._mic_partial = ""
        if reason != "closed" and self._opened:
            self._send({"type": "chat-input-text", "text": self._mic_committed})
            self._send({"type": "chat-voice-state", "listening": False})
        if reason == "silence":
            self._toast("没有检测到语音，麦克风已自动关闭。")
        elif reason == "timeout":
            self._toast("语音输入已达最大时长，麦克风已关闭。")
        elif reason == "service":
            self._toast("FunASR 服务已停止，语音输入已关闭。")

    def _toggle_voice(self, base: str | None = None) -> None:
        if self._mic_active:
            self._finish_voice("user")
            return
        if not self._mic_available:
            self._toast("请先启动 FunASR 语音识别服务")
            self._send({"type": "chat-voice-state", "listening": False})
            if not self._mic_probe_busy:
                self._probe_mic_service()
            return
        self._start_voice(base if base is not None else "")

    def _start_voice(self, base: str = "") -> None:
        self._cancel_mic_resume()
        self._mic_resume_after_reply = False
        self._mic_base = str(base or "").strip()
        self._mic_committed = self._mic_base
        self._mic_partial = ""
        try:
            from .speech_input import FunASRSpeechInput
        except Exception as exc:
            self._toast("语音输入不可用：" + str(exc))
            self._send({"type": "chat-voice-state", "listening": False})
            return

        def post(fn) -> None:
            try:
                self.app.post(fn)
            except Exception:
                pass

        speech = FunASRSpeechInput(
            on_partial=lambda text: post(lambda: self._voice_text(text, False)),
            on_final=lambda text: post(lambda: self._voice_text(text, True)),
            on_state=lambda state: post(lambda: self._voice_state(state)),
            on_error=lambda message: post(lambda: self._voice_error(message)),
        )
        self._speech_input = speech
        self._mic_active = True
        self._send({"type": "chat-voice-state", "listening": True})
        if not speech.start():
            self._finish_voice("error")

    def _voice_text(self, text: str, final: bool = False) -> None:
        if not self._mic_active:
            return
        value = str(text or "").strip()
        if not value:
            return
        if final:
            self._mic_committed = " ".join(
                part for part in (self._mic_committed, value) if part)
            self._mic_partial = ""
        else:
            self._mic_partial = value
        if self._opened:
            self._send({"type": "chat-input-text",
                        "text": " ".join(
                            part for part in
                            (self._mic_committed, self._mic_partial) if part)})

    def _voice_state(self, state: str) -> None:
        if not self._mic_active:
            return
        value = str(state or "").lower()
        if value == "silence":
            self._finish_voice("silence")
        elif value == "timeout":
            self._finish_voice("timeout")
        elif value == "error":
            self._finish_voice("error")
        elif value in ("stopped", "closed", "finish"):
            self._finish_voice("service" if value == "closed" else "user")

    def _voice_error(self, message: str) -> None:
        self._toast("语音输入失败：" + str(message))
        self._finish_voice("error")
