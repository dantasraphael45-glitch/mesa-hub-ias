"""Subprocessos das IAs, presos ao job que os abriu, para poder cancelar.

Cada job marca a thread com `bind(job_id)`. Os provedores chamam `run(...)`
em vez de `subprocess.run`; o processo fica registrado no job e `cancel(job_id)`
mata a árvore inteira (no Windows, `taskkill /T /F`).

No Windows cada processo entra num Job Object com KILL_ON_JOB_CLOSE: se a Mesa morrer (fechar,
taskkill, queda), o Windows fecha o handle e mata o Claude/Codex e todos os netos junto. No timeout
e no cancelar, `TerminateJobObject` derruba a árvore inteira de uma vez (inclusive netos que seguram
o pipe). Na saída normal o limite é tirado antes de fechar: o que a IA abriu de propósito (um app,
um servidor) continua vivo.
"""

from __future__ import annotations

import atexit
import contextvars
import os
import subprocess
import threading
import time
from dataclasses import dataclass
from typing import Callable

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
CANCELLED_KEEP_S = 3600  # cancelamento de job que já tinha acabado some da memória depois disso

_current: contextvars.ContextVar[str | None] = contextvars.ContextVar("mesa_job", default=None)
_lock = threading.Lock()
_procs: dict[str, set[subprocess.Popen]] = {}
_cancelled: dict[str, float] = {}  # job_id -> quando foi cancelado (dict para poder podar)


# ---------- Job Object do Windows (ctypes) ----------

_k32 = None
if os.name == "nt":
    try:
        import ctypes
        from ctypes import wintypes

        class _BasicLimit(ctypes.Structure):
            _fields_ = [
                ("PerProcessUserTimeLimit", ctypes.c_int64),
                ("PerJobUserTimeLimit", ctypes.c_int64),
                ("LimitFlags", wintypes.DWORD),
                ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t),
                ("ActiveProcessLimit", wintypes.DWORD),
                ("Affinity", ctypes.c_size_t),
                ("PriorityClass", wintypes.DWORD),
                ("SchedulingClass", wintypes.DWORD),
            ]

        class _IoCounters(ctypes.Structure):
            _fields_ = [(name, ctypes.c_uint64) for name in ("r", "w", "o", "rb", "wb", "ob")]

        class _ExtLimit(ctypes.Structure):
            _fields_ = [
                ("BasicLimitInformation", _BasicLimit),
                ("IoInfo", _IoCounters),
                ("ProcessMemoryLimit", ctypes.c_size_t),
                ("JobMemoryLimit", ctypes.c_size_t),
                ("PeakProcessMemoryUsed", ctypes.c_size_t),
                ("PeakJobMemoryUsed", ctypes.c_size_t),
            ]

        _k = ctypes.WinDLL("kernel32", use_last_error=True)
        _k.CreateJobObjectW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p]
        _k.CreateJobObjectW.restype = ctypes.c_void_p
        _k.SetInformationJobObject.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        _k.SetInformationJobObject.restype = wintypes.BOOL
        _k.AssignProcessToJobObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        _k.AssignProcessToJobObject.restype = wintypes.BOOL
        _k.TerminateJobObject.argtypes = [ctypes.c_void_p, ctypes.c_uint]
        _k.TerminateJobObject.restype = wintypes.BOOL
        _k.CloseHandle.argtypes = [ctypes.c_void_p]
        _k.CloseHandle.restype = wintypes.BOOL
        _k32 = _k
    except (OSError, AttributeError, ImportError):  # pragma: no cover - Windows sem kernel32?
        _k32 = None

_JOB_EXT_LIMIT = 9  # JobObjectExtendedLimitInformation
_KILL_ON_CLOSE = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE


class _Grupo:
    """Um Job Object com um processo (e os netos que ele abrir)."""

    def __init__(self, handle) -> None:
        self._handle = handle
        self._lock = threading.Lock()

    @classmethod
    def criar(cls, proc: subprocess.Popen) -> "_Grupo | None":
        if _k32 is None:
            return None
        try:
            handle = _k32.CreateJobObjectW(None, None)
            if not handle:
                return None
            grupo = cls(handle)
            if not grupo._limite(_KILL_ON_CLOSE) or not _k32.AssignProcessToJobObject(handle, int(proc._handle)):
                grupo._fechar()
                return None
            return grupo
        except (OSError, AttributeError, ValueError, TypeError):
            return None

    def _limite(self, flags: int) -> bool:
        info = _ExtLimit()
        info.BasicLimitInformation.LimitFlags = flags
        return bool(_k32.SetInformationJobObject(self._handle, _JOB_EXT_LIMIT, ctypes.byref(info), ctypes.sizeof(info)))

    def terminar(self) -> None:
        with self._lock:
            if self._handle:
                _k32.TerminateJobObject(self._handle, 1)

    def _fechar(self) -> None:
        if self._handle:
            _k32.CloseHandle(self._handle)
            self._handle = None

    def soltar(self, *, manter_vivos: bool) -> None:
        """Fecha o grupo. manter_vivos=True tira o KILL_ON_JOB_CLOSE antes (saída normal)."""
        with self._lock:
            if not self._handle:
                return
            try:
                if manter_vivos:
                    self._limite(0)
            finally:
                self._fechar()


def _limpar_ao_sair() -> None:
    """Fim normal do interpretador: nada de IA órfã (no Windows o Job Object já cobre a queda)."""
    with _lock:
        todos = [proc for group in _procs.values() for proc in group]
    for proc in todos:
        kill_tree(proc)


atexit.register(_limpar_ao_sair)


class Cancelled(Exception):
    """O job foi cancelado pela pessoa. `stdout` guarda o que o processo já tinha escrito."""

    def __init__(self, stdout: str = "") -> None:
        super().__init__("Cancelado.")
        self.stdout = stdout or ""


@dataclass
class Result:
    returncode: int
    stdout: str
    stderr: str


def bind(job_id: str | None) -> contextvars.Token:
    return _current.set(job_id)


def unbind(token: contextvars.Token) -> None:
    _current.reset(token)


def current() -> str | None:
    return _current.get()


def is_cancelled(job_id: str | None = None) -> bool:
    job_id = job_id if job_id is not None else _current.get()
    if not job_id:
        return False
    with _lock:
        return job_id in _cancelled


def check() -> None:
    """Levanta Cancelled se o job atual foi cancelado."""
    if is_cancelled():
        raise Cancelled()


def kill_tree(proc: subprocess.Popen) -> None:
    grupo = getattr(proc, "_mesa_grupo", None)
    if grupo is not None:
        try:
            grupo.terminar()  # a árvore inteira, mesmo que o pai já tenha saído
        except OSError:
            pass
    if proc.poll() is not None:
        return
    if os.name == "nt":
        try:
            subprocess.run(
                ["taskkill", "/T", "/F", "/PID", str(proc.pid)],
                capture_output=True,
                timeout=15,
                creationflags=NO_WINDOW,
            )
        except (OSError, subprocess.TimeoutExpired):
            pass
    if proc.poll() is None:
        try:
            proc.kill()
        except OSError:
            pass


def cancel(job_id: str) -> int:
    """Marca o job como cancelado e mata os processos dele. Devolve quantos matou."""
    now = time.time()
    with _lock:
        # Poda: cancelamentos que chegaram depois do forget (job já acabado) não vazam para sempre.
        for key in [k for k, at in _cancelled.items() if now - at > CANCELLED_KEEP_S and k not in _procs]:
            _cancelled.pop(key, None)
        _cancelled[job_id] = now
        running = list(_procs.get(job_id, ()))
    for proc in running:
        kill_tree(proc)
    return len(running)


def forget(job_id: str) -> None:
    with _lock:
        _procs.pop(job_id, None)
        _live.pop(job_id, None)
        _cancelled.pop(job_id, None)


class Live:
    """Um processo de IA em andamento: quem é, qual sessão, e a saída que já chegou (para o resumo)."""

    def __init__(self, meta: dict | None) -> None:
        self.meta = dict(meta or {})
        self.started = time.time()
        self.stdout: list[str] = []
        self.last = time.time()
        self.texto = ""

    def receber(self, line: str) -> bool:
        """Só os blocos públicos alimentam a prévia. No Claude, retenha apenas o resultado final."""
        import json
        claude = self.meta.get("stream_claude")
        if not claude and (self.meta.get("provider") != "codex" or "item.completed" not in line):
            return True
        try:
            obj = json.loads(line)
        except (ValueError, RecursionError):
            return not claude
        if not isinstance(obj, dict) or obj.get("parent_tool_use_id"):
            return not claude
        if claude:
            if obj.get("type") == "result":
                self.stdout.clear()
                return True
            event = obj.get("event")
            if (obj.get("type") == "stream_event" and isinstance(event, dict)
                    and event.get("type") == "content_block_delta"):
                delta = event.get("delta")
                if isinstance(delta, dict) and delta.get("type") == "text_delta" and isinstance(delta.get("text"), str):
                    self.texto = (self.texto + delta["text"])[-20000:]
            return False
        item = obj.get("item")
        if (obj.get("type") == "item.completed" and isinstance(item, dict)
                and item.get("type") in ("agent_message", "assistant_message") and isinstance(item.get("text"), str)):
            self.texto = item["text"][-20000:]
        return True

    def snapshot(self) -> dict:
        return {**self.meta, "started": self.started, "stdout": "".join(self.stdout)}


_live: dict[str, list[Live]] = {}

# Chamado assim que a sessão real de um processo é conhecida (Claude: já no início; Codex: evento
# thread.started). O job grava na hora, para nunca perder a sessão (timeout, cancelar, reinício).
on_session: Callable[[str, dict], None] | None = None


def _announce(job_id: str | None, meta: dict) -> None:
    if not job_id or not meta.get("session_id") or on_session is None:
        return
    try:
        on_session(job_id, dict(meta))
    except Exception:  # noqa: BLE001 - nunca derruba o processo da IA
        pass


def _thread_from_line(line: str) -> str | None:
    if "thread.started" not in line:
        return None
    try:
        import json

        obj = json.loads(line)
    except ValueError:
        return None
    if isinstance(obj, dict) and obj.get("type") == "thread.started" and obj.get("thread_id"):
        return str(obj["thread_id"])
    return None


def parcial(job_id: str) -> dict[str, str]:
    with _lock:
        return {s.meta["provider"]: s.texto for s in _live.get(job_id, ())
                if s.texto and s.meta.get("provider") in ("claude", "codex")}


def live(job_id: str) -> list[dict]:
    """O que está rodando agora no job (meta + saída parcial). Não interrompe nada."""
    with _lock:
        items = list(_live.get(job_id, ()))
    return [item.snapshot() for item in items]


def _reader(stream, sink: list[str], state: Live | None, job_id: str | None = None) -> None:
    try:
        for line in iter(stream.readline, ""):
            if state is None or sink is not state.stdout or state.receber(line):
                sink.append(line)
            if state is not None:
                state.last = time.time()
                if sink is state.stdout and not state.meta.get("session_id"):
                    thread = _thread_from_line(line)
                    if thread:
                        state.meta["session_id"] = thread
                        _announce(job_id, state.meta)
    except (OSError, ValueError):
        pass
    finally:
        try:
            stream.close()
        except OSError:
            pass


def _escrever(stream, text: str) -> None:
    try:
        data = text.encode("utf-8", "replace")
        target = getattr(stream, "buffer", stream)
        target.write(data)
        target.flush()
    except (OSError, ValueError):
        pass
    finally:
        try:
            stream.close()
        except (OSError, ValueError):
            pass


def _juntar(readers: list[threading.Thread], state: Live, *, minimo: float = 1.0, quieto: float = 0.5, teto: float = 5.0) -> None:
    """Espera os leitores esvaziarem o pipe. Um neto que herdou o pipe e segue vivo não segura a
    volta: depois de `minimo` s, para assim que não chega nada por `quieto` s (teto `teto`)."""
    began = time.time()
    while any(reader.is_alive() for reader in readers):
        now = time.time()
        if now - began >= teto or (now - began >= minimo and now - state.last >= quieto):
            return
        for reader in readers:
            reader.join(timeout=0.05)


def run(
    cmd: list[str],
    *,
    input: str | None = None,
    timeout: float,
    cwd: str | None = None,
    env: dict[str, str] | None = None,
    idle: float | None = None,
    watch: Callable[[], float | None] | None = None,
    meta: dict | None = None,
) -> Result:
    """Como subprocess.run(capture_output=True, text=True), mas cancelável.

    `timeout` é o teto total. `idle` (opcional) mata só depois de tanto tempo SEM sinal de vida:
    saída nova no stdout/stderr ou `watch()` devolvendo um mtime mais novo (ex.: o .jsonl da sessão).
    Levanta Cancelled se o job for cancelado e subprocess.TimeoutExpired (com .output = stdout parcial)
    no limite. `meta` fica visível em live(job_id) enquanto roda.
    """
    job_id = _current.get()
    check()
    proc = subprocess.Popen(
        cmd,
        cwd=cwd,
        env=env,
        stdin=subprocess.PIPE if input is not None else subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=NO_WINDOW,
    )
    grupo = _Grupo.criar(proc)
    proc._mesa_grupo = grupo
    state = Live(meta)
    if job_id:
        with _lock:
            _procs.setdefault(job_id, set()).add(proc)
            _live.setdefault(job_id, []).append(state)
            late = job_id in _cancelled
        if late:
            kill_tree(proc)
    err_lines: list[str] = []
    readers = [
        threading.Thread(target=_reader, args=(proc.stdout, state.stdout, state, job_id), daemon=True),
        threading.Thread(target=_reader, args=(proc.stderr, err_lines, state), daemon=True),
    ]
    for reader in readers:
        reader.start()
    _announce(job_id, state.meta)
    if input is not None:
        # Numa thread: filho que não lê o stdin não trava o timeout/idle. Em bytes: sem \n -> \r\n.
        threading.Thread(target=_escrever, args=(proc.stdin, input), daemon=True).start()
    started = time.time()
    watched = None
    expired = False
    try:
        while proc.poll() is None:
            try:
                proc.wait(timeout=0.2)
                break
            except subprocess.TimeoutExpired:
                pass
            now = time.time()
            if watch is not None:
                try:
                    stamp = watch()
                except OSError:
                    stamp = None
                if stamp and stamp != watched:
                    watched = stamp
                    state.last = now
            if now - started > timeout or (idle and now - state.last > idle):
                expired = True
                kill_tree(proc)
                break
        _juntar(readers, state)
    finally:
        if grupo is not None:
            try:
                grupo.soltar(manter_vivos=not expired and not is_cancelled(job_id))
            except OSError:
                pass
        if job_id:
            with _lock:
                group = _procs.get(job_id)
                if group:
                    group.discard(proc)
                states = _live.get(job_id)
                if states and state in states:
                    states.remove(state)
    stdout = "".join(state.stdout)
    if is_cancelled(job_id):
        raise Cancelled(stdout)
    if expired:
        raise subprocess.TimeoutExpired(cmd, timeout, output=stdout, stderr="".join(err_lines))
    return Result(proc.returncode if proc.returncode is not None else -1, stdout, "".join(err_lines))
