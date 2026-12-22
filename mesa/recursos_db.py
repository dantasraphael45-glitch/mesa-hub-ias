"""Banco dos recursos extras (uso, modelos, manutenção): tabelas próprias no mesmo mesa.sqlite.

Só CREATE TABLE IF NOT EXISTS; nunca altera as tabelas do histórico (runs, agents).
"""

from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from typing import Any, Iterator

from mesa import config

lock = threading.RLock()


def db_path():
    return config.DATA / "mesa.sqlite"


@contextmanager
def conn() -> Iterator[sqlite3.Connection]:
    config.ensure_dirs()
    c = sqlite3.connect(db_path(), timeout=10)
    c.row_factory = sqlite3.Row
    try:
        c.execute("CREATE TABLE IF NOT EXISTS recursos_config (chave TEXT PRIMARY KEY, valor TEXT NOT NULL)")
        c.execute(
            """
            CREATE TABLE IF NOT EXISTS modelos_pedido (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                nome TEXT NOT NULL,
                texto TEXT NOT NULL,
                provider TEXT NOT NULL DEFAULT '',
                model TEXT NOT NULL DEFAULT '',
                effort TEXT NOT NULL DEFAULT '',
                fixado INTEGER NOT NULL DEFAULT 0,
                criado TEXT NOT NULL DEFAULT ''
            )
            """
        )
        yield c
        c.commit()
    finally:
        c.close()


def cfg_get(chave: str, padrao: Any = None) -> Any:
    with lock, conn() as c:
        row = c.execute("SELECT valor FROM recursos_config WHERE chave=?", (chave,)).fetchone()
    if row is None:
        return padrao
    try:
        return json.loads(row["valor"])
    except ValueError:
        return padrao


def cfg_set(chave: str, valor: Any) -> None:
    with lock, conn() as c:
        c.execute(
            "INSERT INTO recursos_config (chave, valor) VALUES (?, ?) "
            "ON CONFLICT(chave) DO UPDATE SET valor=excluded.valor",
            (chave, json.dumps(valor, ensure_ascii=False)),
        )
