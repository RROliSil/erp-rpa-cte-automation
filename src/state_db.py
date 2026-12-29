from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Dict, Iterator, List, Optional


class StateDB:
    """Persistência local em SQLite para histórico, auditoria e retomada de lotes."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS lancamentos (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    pedido_frete TEXT NOT NULL,
                    destinatario TEXT NOT NULL,
                    frieg_total REAL NOT NULL,
                    m3_lancado REAL NOT NULL,
                    qtd_notas INTEGER NOT NULL,
                    viagem TEXT,
                    cte_gerado TEXT,
                    status TEXT NOT NULL,
                    mensagem TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS sessao_diaria (
                    data_ref TEXT PRIMARY KEY,
                    viagem TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )

    def save_daily_viagem(self, viagem: str, data_ref: Optional[str] = None) -> None:
        day = data_ref or datetime.now().strftime("%Y-%m-%d")
        now = datetime.now().isoformat(timespec="seconds")
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO sessao_diaria (data_ref, viagem, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(data_ref) DO UPDATE SET viagem = excluded.viagem, updated_at = excluded.updated_at
                """,
                (day, viagem.strip(), now),
            )

    def get_daily_viagem(self, data_ref: Optional[str] = None) -> str:
        day = data_ref or datetime.now().strftime("%Y-%m-%d")
        with self._connect() as conn:
            row = conn.execute(
                "SELECT viagem FROM sessao_diaria WHERE data_ref = ?",
                (day,),
            ).fetchone()
            return str(row["viagem"]) if row else ""

    def record_event(
        self,
        pedido_frete: str,
        destinatario: str,
        frieg_total: float,
        m3_lancado: float,
        qtd_notas: int,
        status: str,
        viagem: str = "",
        cte_gerado: str = "",
        mensagem: str = "",
    ) -> None:
        now = datetime.now().isoformat(timespec="seconds")
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO lancamentos (
                    pedido_frete, destinatario, frieg_total, m3_lancado, qtd_notas,
                    viagem, cte_gerado, status, mensagem, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    pedido_frete,
                    destinatario,
                    frieg_total,
                    m3_lancado,
                    qtd_notas,
                    viagem,
                    cte_gerado,
                    status,
                    mensagem,
                    now,
                    now,
                ),
            )

    def get_recent_events(self, limit: int = 30) -> List[Dict[str, object]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM lancamentos ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
            return [dict(r) for r in rows]

    def get_last_cte_gerado(self) -> Optional[int]:
        """Retorna o último CT-e válido concluído registrado no banco."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT cte_gerado FROM lancamentos WHERE status = 'CONCLUIDO' AND cte_gerado IS NOT NULL AND cte_gerado != '' ORDER BY id DESC LIMIT 1"
            ).fetchone()
            if row and str(row["cte_gerado"]).isdigit():
                return int(str(row["cte_gerado"]))
            return None
