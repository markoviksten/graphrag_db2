"""IBM Db2 storage backend for LightRAG.

Provides unified storage for:
1. Db2KVStorage (Key-Value)
2. Db2VectorStorage (Vector embeddings with native/fallback cosine distance)
3. Db2GraphStorage (Relational graph structures)
4. Db2DocStatusStorage (Document processing status)
"""

from __future__ import annotations

import asyncio
import base64
import copy
import hashlib
import json
import logging
import os
import re
import struct
import time
from dataclasses import dataclass, field
import heapq
from typing import Any, AsyncIterator, ClassVar, final, Sequence, Union

import numpy as np

# Try to import ibm_db, handle import error gracefully for design-only situations
try:
    import ibm_db
except ImportError:
    ibm_db = None

from lightrag.base import (
    BaseKVStorage,
    BaseVectorStorage,
    BaseGraphStorage,
    DocStatusStorage,
    DocProcessingStatus,
    normalize_kv_create_time,
    DocStatus,
    DocStatusPage,
    DocSchedulingRecord,
    CursorPosition,
    CURSOR_START,
    CURSOR_END,
    CursorAfter,
    SourceResolution,
    SourceAbsent,
    SourceUnique,
    SourceConflict,
)
from lightrag.namespace import NameSpace
from lightrag.constants import CUSTOM_CHUNK_PATCH_METADATA_KEY
from lightrag.exceptions import (
    StorageNotInitializedError,
    StorageControlPlaneError,
    StorageRecordNotFoundError,
)
from lightrag.types import KnowledgeGraph, KnowledgeGraphNode, KnowledgeGraphEdge

logger = logging.getLogger("lightrag.kg.db2")


class NumpyEncoder(json.JSONEncoder):
    """Custom JSON encoder to seamlessly handle NumPy types (float32, int64, ndarray) during serialization."""

    def default(self, obj):
        if isinstance(obj, np.floating):
            return float(obj)
        if isinstance(obj, np.integer):
            return int(obj)
        if isinstance(obj, np.ndarray):
            return obj.tolist()
        return super().default(obj)


class Db2ClientManager:
    """Manage the process-wide IBM Db2 client connection pool.

    Provides thread-safe acquisition and lifecycle management for Db2 connections.
    """

    _lock = asyncio.Lock()
    _conn_str: str | None = None
    _idle: list = []
    _max_idle: int = 16

    @classmethod
    def get_connection_string(cls, global_config: dict[str, Any]) -> str:
        """Construct the Db2 connection string from environment variables or global config."""
        db = os.environ.get("DB2_DATABASE", global_config.get("db2_database", "RAGDB"))
        host = os.environ.get("DB2_HOST", global_config.get("db2_host", "db2"))
        port = os.environ.get("DB2_PORT", global_config.get("db2_port", "50000"))
        uid = os.environ.get("DB2_USER", global_config.get("db2_user", "db2inst1"))
        pwd = os.environ.get("DB2_PASSWORD", global_config.get("db2_password", ""))

        return (
            "DATABASE={db};HOSTNAME={host};PORT={port};"
            "PROTOCOL=TCPIP;UID={uid};PWD={pwd};"
        ).format(db=db, host=host, port=port, uid=uid, pwd=pwd)

    @classmethod
    async def get_conn(cls, global_config: dict[str, Any]):
        """Open and return a raw Db2 connection in a thread-safe manner."""
        if ibm_db is None:
            raise RuntimeError(
                "ibm_db driver is not installed. Please install with 'pip install ibm_db'."
            )

        async with cls._lock:
            if not cls._conn_str:
                cls._conn_str = cls.get_connection_string(global_config)
            if cls._idle:
                return cls._idle.pop()

        # Offload network-blocking connect call to thread
        conn = await asyncio.to_thread(ibm_db.connect, cls._conn_str, "", "")
        await asyncio.to_thread(ibm_db.autocommit, conn, ibm_db.SQL_AUTOCOMMIT_ON)
        return conn

    @classmethod
    async def release_conn(cls, conn, healthy: bool = True) -> None:
        """Return a connection to the idle pool, or close it if unhealthy or pool is full."""
        if healthy:
            async with cls._lock:
                if len(cls._idle) < cls._max_idle:
                    cls._idle.append(conn)
                    return
        try:
            await asyncio.to_thread(ibm_db.close, conn)
        except Exception:
            pass


class Db2DB:
    """Helper class encapsulating SQL execution, binding, and fetching for IBM Db2."""

    def __init__(self, global_config: dict[str, Any]):
        self.global_config = global_config
        self.schema = os.environ.get("DB2_SCHEMA", "LIGHTRAG").upper()
        if not re.fullmatch(r"[A-Z][A-Z0-9_]{0,30}", self.schema):
            raise ValueError(f"Invalid DB2_SCHEMA: {self.schema}")

    async def execute(self, sql: str, params: tuple = (), clob_idx: set[int] = set()) -> Any:
        """Execute a parameterized SQL statement with safe parameter binding in a thread pool."""
        conn = await Db2ClientManager.get_conn(self.global_config)
        healthy = False
        try:

            def _execute():
                stmt = ibm_db.prepare(conn, sql)
                if not stmt:
                    err = ibm_db.conn_errormsg(conn)
                    raise StorageControlPlaneError(f"Db2 SQL preparation failed: {err}")

                for i, val in enumerate(params, 1):
                    if i in clob_idx:
                        # Bind large text fields explicitly as CLOB
                        ibm_db.bind_param(
                            stmt, i, val, ibm_db.SQL_PARAM_INPUT, ibm_db.SQL_CLOB
                        )
                    else:
                        ibm_db.bind_param(stmt, i, val)

                success = ibm_db.execute(stmt)
                if not success:
                    err = ibm_db.stmt_errormsg(stmt)
                    raise StorageControlPlaneError(f"Db2 SQL execution failed: {err}")
                return stmt

            result = await asyncio.to_thread(_execute)
            healthy = True
            return result
        finally:
            await Db2ClientManager.release_conn(conn, healthy)

    async def query(
        self, sql: str, params: tuple = (), clob_idx: set[int] = set()
    ) -> list[dict[str, Any]]:
        """Run a parameterized SELECT query and return all matching rows as dicts."""
        conn = await Db2ClientManager.get_conn(self.global_config)
        healthy = False
        try:

            def _query():
                stmt = ibm_db.prepare(conn, sql)
                if not stmt:
                    err = ibm_db.conn_errormsg(conn)
                    raise StorageControlPlaneError(f"Db2 SQL preparation failed: {err}")

                for i, val in enumerate(params, 1):
                    if i in clob_idx:
                        ibm_db.bind_param(
                            stmt, i, val, ibm_db.SQL_PARAM_INPUT, ibm_db.SQL_CLOB
                        )
                    else:
                        ibm_db.bind_param(stmt, i, val)

                success = ibm_db.execute(stmt)
                if not success:
                    err = ibm_db.stmt_errormsg(stmt)
                    raise StorageControlPlaneError(f"Db2 SQL execution failed: {err}")

                results = []
                row = ibm_db.fetch_assoc(stmt)
                while row is not None and row is not False:
                    results.append({k.lower(): v for k, v in row.items()})
                    row = ibm_db.fetch_assoc(stmt)
                return results

            result = await asyncio.to_thread(_query)
            healthy = True
            return result
        finally:
            await Db2ClientManager.release_conn(conn, healthy)

    async def check_and_create_tables(self) -> None:
        """Create Db2 schema and necessary tables if they do not exist."""
        # Create schema
        try:
            await self.execute(f"CREATE SCHEMA {self.schema}")
            logger.info(f"Schema {self.schema} created successfully.")
        except Exception:
            # Schema already exists, ignore
            pass

        # Table 1: KV Store
        try:
            await self.execute(
                f"""
                CREATE TABLE {self.schema}.KV_STORE (
                    WORKSPACE VARCHAR(200) NOT NULL,
                    NAMESPACE VARCHAR(100) NOT NULL,
                    KEY VARCHAR(255) NOT NULL,
                    VALUE CLOB(16M) NOT NULL,
                    CREATE_TIME BIGINT NOT NULL,
                    UPDATE_TIME BIGINT NOT NULL,
                    PRIMARY KEY (WORKSPACE, NAMESPACE, KEY)
                )
                """
            )
            logger.info("Table KV_STORE created successfully.")
        except Exception as e:
            if "SQL0601N" not in str(e):
                logger.warning(f"Error creating KV_STORE table: {e}")

        # Table 2: Vector Store
        # Supports storing vectors. Standardize EMB as a VARCHAR/CLOB serialization of floats
        # to ensure compatibility across all versions of Db2.
        try:
            await self.execute(
                f"""
                CREATE TABLE {self.schema}.VECTOR_STORE (
                    WORKSPACE VARCHAR(200) NOT NULL,
                    NAMESPACE VARCHAR(100) NOT NULL,
                    ID VARCHAR(255) NOT NULL,
                    TEXT CLOB(4M) NOT NULL,
                    EMB CLOB(1M) NOT NULL,
                    CREATED_AT TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY (WORKSPACE, NAMESPACE, ID)
                )
                """
            )
            logger.info("Table VECTOR_STORE created successfully.")
        except Exception as e:
            if "SQL0601N" not in str(e):
                logger.warning(f"Error creating VECTOR_STORE table: {e}")

        # Table 3: Graph Nodes
        try:
            await self.execute(
                f"""
                CREATE TABLE {self.schema}.GRAPH_NODES (
                    WORKSPACE VARCHAR(200) NOT NULL,
                    NAME VARCHAR(255) NOT NULL,
                    PROPERTIES CLOB(4M) NOT NULL,
                    PRIMARY KEY (WORKSPACE, NAME)
                )
                """
            )
            logger.info("Table GRAPH_NODES created successfully.")
        except Exception as e:
            if "SQL0601N" not in str(e):
                logger.warning(f"Error creating GRAPH_NODES table: {e}")

        # Table 4: Graph Edges
        try:
            await self.execute(
                f"""
                CREATE TABLE {self.schema}.GRAPH_EDGES (
                    WORKSPACE VARCHAR(200) NOT NULL,
                    SOURCE VARCHAR(255) NOT NULL,
                    TARGET VARCHAR(255) NOT NULL,
                    PROPERTIES CLOB(4M) NOT NULL,
                    PRIMARY KEY (WORKSPACE, SOURCE, TARGET)
                )
                """
            )
            logger.info("Table GRAPH_EDGES created successfully.")
        except Exception as e:
            if "SQL0601N" not in str(e):
                logger.warning(f"Error creating GRAPH_EDGES table: {e}")

        # Table 5: Document Statuses
        try:
            await self.execute(
                f"""
                CREATE TABLE {self.schema}.DOC_STATUS (
                    WORKSPACE VARCHAR(200) NOT NULL,
                    ID VARCHAR(255) NOT NULL,
                    STATUS VARCHAR(50) NOT NULL,
                    CONTENT_SUMMARY CLOB(4M),
                    CREATED_AT BIGINT NOT NULL,
                    UPDATED_AT BIGINT NOT NULL,
                    PROPERTIES CLOB(4M) NOT NULL,
                    PRIMARY KEY (WORKSPACE, ID)
                )
                """
            )
            logger.info("Table DOC_STATUS created successfully.")
        except Exception as e:
            if "SQL0601N" not in str(e):
                logger.warning(f"Error creating DOC_STATUS table: {e}")


# ==============================================================================
# 1. Db2 Key-Value Storage Backend
# ==============================================================================
@final
@dataclass
class Db2KVStorage(BaseKVStorage):
    """Db2-backed KV storage implementation."""

    supports_strict_point_reads: ClassVar[bool] = True
    db: Db2DB = field(default=None)

    def __post_init__(self):
        self.db = Db2DB(self.global_config)

    async def initialize(self):
        try:
            await self.db.check_and_create_tables()
        except Exception as e:
            logger.warning(f"Error checking/creating tables on startup: {e}")

    async def get_by_id(self, id: str) -> dict[str, Any] | None:
        sql = f"SELECT VALUE, CREATE_TIME, UPDATE_TIME FROM {self.db.schema}.KV_STORE WHERE WORKSPACE=? AND NAMESPACE=? AND KEY=?"
        rows = await self.db.query(sql, (self.workspace, self.namespace, id))
        if not rows:
            return None

        row = rows[0]
        val = json.loads(row["value"])
        val["create_time"] = row["create_time"]
        val["update_time"] = row["update_time"]
        val["_id"] = id
        return val

    async def get_by_id_strict(self, id: str) -> dict[str, Any] | None:
        return await self.get_by_id(id)

    async def get_by_ids(self, ids: list[str]) -> list[dict[str, Any] | None]:
        results = []
        for id in ids:
            results.append(await self.get_by_id(id))
        return results

    async def filter_keys(self, keys: set[str]) -> set[str]:
        if not keys:
            return set()
        # Find keys that exist
        sql = f"SELECT KEY FROM {self.db.schema}.KV_STORE WHERE WORKSPACE=? AND NAMESPACE=?"
        rows = await self.db.query(sql, (self.workspace, self.namespace))
        existing_keys = {r["key"] for r in rows}
        return keys - existing_keys

    async def upsert(self, data: dict[str, dict[str, Any]]) -> None:
        if not data:
            return

        current_time = int(time.time())
        sql_del = f"DELETE FROM {self.db.schema}.KV_STORE WHERE WORKSPACE=? AND NAMESPACE=? AND KEY=?"
        sql_ins = f"INSERT INTO {self.db.schema}.KV_STORE (WORKSPACE, NAMESPACE, KEY, VALUE, CREATE_TIME, UPDATE_TIME) VALUES (?, ?, ?, ?, ?, ?)"

        for k, v in data.items():
            # Filter llm_cache_list for text_chunks
            if self.namespace.endswith("text_chunks") and "llm_cache_list" not in v:
                v["llm_cache_list"] = []

            # Retrieve existing times if applicable
            existing = await self.get_by_id(k)
            if existing is not None:
                create_time = normalize_kv_create_time(existing.get("create_time"))
                update_time = current_time
            else:
                create_time = current_time
                update_time = current_time

            cleaned_v = copy.deepcopy(v)
            cleaned_v.pop("create_time", None)
            cleaned_v.pop("update_time", None)
            cleaned_v.pop("_id", None)

            val_json = json.dumps(cleaned_v, cls=NumpyEncoder)

            # Delete then insert (simulate upsert)
            await self.db.execute(sql_del, (self.workspace, self.namespace, k))
            await self.db.execute(
                sql_ins,
                (self.workspace, self.namespace, k, val_json, create_time, update_time),
                clob_idx={4},
            )

    async def delete(self, ids: list[str]) -> None:
        if not ids:
            return
        sql = f"DELETE FROM {self.db.schema}.KV_STORE WHERE WORKSPACE=? AND NAMESPACE=? AND KEY=?"
        for id in ids:
            await self.db.execute(sql, (self.workspace, self.namespace, id))

    async def is_empty(self) -> bool:
        sql = f"SELECT COUNT(*) as N FROM {self.db.schema}.KV_STORE WHERE WORKSPACE=? AND NAMESPACE=?"
        rows = await self.db.query(sql, (self.workspace, self.namespace))
        return rows[0]["n"] == 0 if rows else True

    async def iter_rows(self, *, page_size: int = 200) -> AsyncIterator[dict[str, Any]]:
        sql = f"SELECT KEY, VALUE, CREATE_TIME, UPDATE_TIME FROM {self.db.schema}.KV_STORE WHERE WORKSPACE=? AND NAMESPACE=?"
        rows = await self.db.query(sql, (self.workspace, self.namespace))
        for r in rows:
            val = json.loads(r["value"])
            val["create_time"] = r["create_time"]
            val["update_time"] = r["update_time"]
            val["_id"] = r["key"]
            yield val

    async def drop(self) -> dict[str, str]:
        sql = f"DELETE FROM {self.db.schema}.KV_STORE WHERE WORKSPACE=? AND NAMESPACE=?"
        await self.db.execute(sql, (self.workspace, self.namespace))
        return {"status": "success", "message": "data dropped"}

    async def index_done_callback(self) -> None:
        pass


# ==============================================================================
# 2. Db2 Vector Storage Backend
# ==============================================================================
@final
@dataclass
class Db2VectorStorage(BaseVectorStorage):
    """Db2-backed Vector Storage implementation."""

    db: Db2DB = field(default=None)

    def __post_init__(self):
        self.db = Db2DB(self.global_config)
        self._validate_embedding_func()
        self._pending_upserts = {}
        self._pending_deletes = set()
        self._flush_lock = asyncio.Lock()

    async def initialize(self):
        await self.db.check_and_create_tables()

    async def upsert(self, data: dict[str, dict[str, Any]]) -> None:
        if not data:
            return

        async with self._flush_lock:
            # Buffer upserts process-locally, just like PGVectorStorage and NanoVectorDBStorage
            for k, v in data.items():
                self._pending_deletes.discard(k)
                # Keep full metadata dict but pop embeddings
                v_copy = dict(v)
                v_copy.pop("embeddings", None)
                v_copy.pop("embedding", None)
                self._pending_upserts[k] = {
                    "id": k,
                    "text": json.dumps(v_copy),
                    "embeddings": v.get("embeddings", None),
                }

    async def query(
        self, query: str, top_k: int, query_embedding: list[float] = None
    ) -> list[dict[str, Any]]:
        if query_embedding is not None:
            embedding = query_embedding
        else:
            embedding = await self.embedding_func([query])
            embedding = embedding[0]

        query_vector = np.array(embedding, dtype=np.float32).reshape(-1)
        expected_dim = self.embedding_func.embedding_dim

        # Fetch all candidate vectors for the current workspace and namespace
        sql = f"SELECT ID, TEXT, EMB FROM {self.db.schema}.VECTOR_STORE WHERE WORKSPACE=? AND NAMESPACE=?"
        rows = await self.db.query(sql, (self.workspace, self.namespace))

        # Merge DB records with process-local buffered writes (read-your-writes)
        candidates = {}
        if rows:
            for r in rows:
                emb_val = json.loads(r["emb"])
                if emb_val is None:
                    logger.warning(f"Vector record {r['id']} in namespace {self.namespace} has null embedding. Skipping.")
                    continue
                emb_arr = np.array(emb_val, dtype=np.float32).reshape(-1)
                if len(emb_arr) != expected_dim:
                    logger.warning(
                        f"Vector record {r['id']} in namespace {self.namespace} has unexpected dimension {len(emb_arr)} "
                        f"(expected {expected_dim}). Skipping."
                    )
                    continue
                
                try:
                    payload = json.loads(r["text"])
                except Exception:
                    payload = {"content": r["text"]}
                    if self.namespace == "entities":
                        lines = r["text"].split("\n")
                        payload["entity_name"] = lines[0].strip() if lines else ""
                    elif self.namespace == "relationships":
                        lines = r["text"].split("\n")
                        payload["src_id"] = lines[0].strip() if len(lines) > 0 else ""
                        payload["tgt_id"] = lines[1].strip() if len(lines) > 1 else ""

                candidates[r["id"]] = {
                    "id": r["id"],
                    "text": payload.get("content", payload.get("text", "")),
                    "embeddings": emb_arr,
                    "payload": payload,
                }

        async with self._flush_lock:
            # Apply any pending deletes
            for deleted_id in self._pending_deletes:
                candidates.pop(deleted_id, None)

            # Apply any pending upserts
            for k, item in self._pending_upserts.items():
                if item["embeddings"] is not None:
                    emb_arr = np.array(item["embeddings"], dtype=np.float32).reshape(-1)
                    if len(emb_arr) != expected_dim:
                        logger.warning(
                            f"Pending vector record {k} has unexpected dimension {len(emb_arr)} "
                            f"(expected {expected_dim}). Skipping."
                        )
                        continue
                    
                    try:
                        payload = json.loads(item["text"])
                    except Exception:
                        payload = {"content": item["text"]}
                        if self.namespace == "entities":
                            lines = item["text"].split("\n")
                            payload["entity_name"] = lines[0].strip() if lines else ""
                        elif self.namespace == "relationships":
                            lines = item["text"].split("\n")
                            payload["src_id"] = lines[0].strip() if len(lines) > 0 else ""
                            payload["tgt_id"] = lines[1].strip() if len(lines) > 1 else ""

                    candidates[k] = {
                        "id": k,
                        "text": payload.get("content", payload.get("text", "")),
                        "embeddings": emb_arr,
                        "payload": payload,
                    }

        if not candidates:
            return []

        # Client-side cosine similarity fallback using NumPy (highly robust)
        results = []
        q_norm = np.linalg.norm(query_vector)
        if q_norm == 0:
            q_norm = 1e-9

        for item in candidates.values():
            emb = item["embeddings"].reshape(-1)
            e_norm = np.linalg.norm(emb)
            if e_norm == 0:
                e_norm = 1e-9

            cosine_similarity = np.dot(query_vector, emb) / (q_norm * e_norm)
            res_item = {
                "id": item["id"],
                "text": item["text"],
                "distance": 1.0 - float(cosine_similarity),  # Distance is 1 - similarity
                "embeddings": emb,
            }
            if "payload" in item:
                res_item.update(item["payload"])
            results.append(res_item)

        # Sort by distance ascending (most similar first)
        results.sort(key=lambda x: x["distance"])
        return results[:top_k]

    async def delete(self, ids: list[str]) -> None:
        if not ids:
            return
        async with self._flush_lock:
            for id in ids:
                self._pending_upserts.pop(id, None)
                self._pending_deletes.add(id)
        sql = f"DELETE FROM {self.db.schema}.VECTOR_STORE WHERE WORKSPACE=? AND NAMESPACE=? AND ID=?"
        for id in ids:
            await self.db.execute(sql, (self.workspace, self.namespace, id))

    async def delete_entity(self, entity_name: str) -> None:
        from lightrag.utils import compute_mdhash_id
        entity_id = compute_mdhash_id(entity_name, prefix="ent-")
        await self.delete([entity_id])

    async def delete_entity_relation(self, entity_name: str) -> None:
        from lightrag.utils import compute_mdhash_id
        sql = f"SELECT SOURCE, TARGET FROM {self.db.schema}.GRAPH_EDGES WHERE WORKSPACE=? AND (SOURCE=? OR TARGET=?)"
        rows = await self.db.query(sql, (self.workspace, entity_name, entity_name))
        if not rows:
            return
        rel_ids = []
        for r in rows:
            src, tgt = r["source"], r["target"]
            rel_ids.append(compute_mdhash_id(src + tgt, prefix="rel-"))
            rel_ids.append(compute_mdhash_id(tgt + src, prefix="rel-"))
        if rel_ids:
            await self.delete(rel_ids)

    async def get_by_id(self, id: str) -> dict[str, Any] | None:
        if id in self._pending_upserts:
            item = self._pending_upserts[id]
            emb = item["embeddings"]
            try:
                payload = json.loads(item["text"])
            except Exception:
                payload = {"content": item["text"]}
                if self.namespace == "entities":
                    lines = item["text"].split("\n")
                    payload["entity_name"] = lines[0].strip() if lines else ""
                elif self.namespace == "relationships":
                    lines = item["text"].split("\n")
                    payload["src_id"] = lines[0].strip() if len(lines) > 0 else ""
                    payload["tgt_id"] = lines[1].strip() if len(lines) > 1 else ""
            return {
                **payload,
                "id": item["id"],
                "embeddings": (emb.tolist() if hasattr(emb, "tolist") else list(emb)) if emb is not None else None
            }
        if id in self._pending_deletes:
            return None
        sql = f"SELECT ID, TEXT, EMB FROM {self.db.schema}.VECTOR_STORE WHERE WORKSPACE=? AND NAMESPACE=? AND ID=?"
        rows = await self.db.query(sql, (self.workspace, self.namespace, id))
        if not rows:
            return None
        r = rows[0]
        try:
            payload = json.loads(r["text"])
        except Exception:
            payload = {"content": r["text"]}
            if self.namespace == "entities":
                lines = r["text"].split("\n")
                payload["entity_name"] = lines[0].strip() if lines else ""
            elif self.namespace == "relationships":
                lines = r["text"].split("\n")
                payload["src_id"] = lines[0].strip() if len(lines) > 0 else ""
                payload["tgt_id"] = lines[1].strip() if len(lines) > 1 else ""
        return {
            **payload,
            "id": r["id"],
            "embeddings": json.loads(r["emb"])
        }

    async def get_by_ids(self, ids: list[str]) -> list[dict[str, Any]]:
        if not ids:
            return []
        results = []
        db_ids = []
        for id in ids:
            if id in self._pending_upserts:
                item = self._pending_upserts[id]
                emb = item["embeddings"]
                try:
                    payload = json.loads(item["text"])
                except Exception:
                    payload = {"content": item["text"]}
                    if self.namespace == "entities":
                        lines = item["text"].split("\n")
                        payload["entity_name"] = lines[0].strip() if lines else ""
                    elif self.namespace == "relationships":
                        lines = item["text"].split("\n")
                        payload["src_id"] = lines[0].strip() if len(lines) > 0 else ""
                        payload["tgt_id"] = lines[1].strip() if len(lines) > 1 else ""
                results.append({
                    **payload,
                    "id": item["id"],
                    "embeddings": (emb.tolist() if hasattr(emb, "tolist") else list(emb)) if emb is not None else None
                })
            elif id not in self._pending_deletes:
                db_ids.append(id)
        if db_ids:
            placeholders = ", ".join(["?"] * len(db_ids))
            sql = f"SELECT ID, TEXT, EMB FROM {self.db.schema}.VECTOR_STORE WHERE WORKSPACE=? AND NAMESPACE=? AND ID IN ({placeholders})"
            rows = await self.db.query(sql, (self.workspace, self.namespace) + tuple(db_ids))
            for r in rows:
                try:
                    payload = json.loads(r["text"])
                except Exception:
                    payload = {"content": r["text"]}
                    if self.namespace == "entities":
                        lines = r["text"].split("\n")
                        payload["entity_name"] = lines[0].strip() if lines else ""
                    elif self.namespace == "relationships":
                        lines = r["text"].split("\n")
                        payload["src_id"] = lines[0].strip() if len(lines) > 0 else ""
                        payload["tgt_id"] = lines[1].strip() if len(lines) > 1 else ""
                results.append({
                    **payload,
                    "id": r["id"],
                    "embeddings": json.loads(r["emb"])
                })
        return results

    async def get_vectors_by_ids(self, ids: list[str]) -> dict[str, list[float]]:
        if not ids:
            return {}
        results = {}
        db_ids = []
        for id in ids:
            if id in self._pending_upserts and self._pending_upserts[id]["embeddings"] is not None:
                emb = self._pending_upserts[id]["embeddings"]
                results[id] = emb.tolist() if hasattr(emb, "tolist") else list(emb)
            elif id not in self._pending_deletes:
                db_ids.append(id)
        if db_ids:
            placeholders = ", ".join(["?"] * len(db_ids))
            sql = f"SELECT ID, EMB FROM {self.db.schema}.VECTOR_STORE WHERE WORKSPACE=? AND NAMESPACE=? AND ID IN ({placeholders})"
            rows = await self.db.query(sql, (self.workspace, self.namespace) + tuple(db_ids))
            for r in rows:
                results[r["id"]] = json.loads(r["emb"])
        return results

    async def is_empty(self) -> bool:
        sql = f"SELECT COUNT(*) as N FROM {self.db.schema}.VECTOR_STORE WHERE WORKSPACE=? AND NAMESPACE=?"
        rows = await self.db.query(sql, (self.workspace, self.namespace))
        db_empty = rows[0]["n"] == 0 if rows else True
        if db_empty:
            for k in self._pending_upserts:
                if k not in self._pending_deletes:
                    return False
            return True
        return False

    async def drop(self) -> dict[str, str]:
        async with self._flush_lock:
            self._pending_upserts.clear()
            self._pending_deletes.clear()
        sql = f"DELETE FROM {self.db.schema}.VECTOR_STORE WHERE WORKSPACE=? AND NAMESPACE=?"
        await self.db.execute(sql, (self.workspace, self.namespace))
        return {"status": "success", "message": "vector data dropped"}

    async def index_done_callback(self) -> None:
        async with self._flush_lock:
            if not self._pending_upserts:
                return

            to_embed = [
                (doc_id, item)
                for doc_id, item in self._pending_upserts.items()
                if item["embeddings"] is None
            ]

            if to_embed:
                max_batch_size = self.global_config.get("embedding_batch_num", 10)
                contents = []
                for _, item in to_embed:
                    try:
                        v_parsed = json.loads(item["text"])
                        txt = v_parsed.get("content", v_parsed.get("text", ""))
                    except Exception:
                        txt = item["text"]
                    contents.append(txt)

                batches = [
                    contents[i : i + max_batch_size]
                    for i in range(0, len(contents), max_batch_size)
                ]
                logger.info(
                    f"[{self.workspace}] {self.namespace} Db2 flush: embedding "
                    f"{len(to_embed)} vectors in {len(batches)} batch(es)"
                )
                try:
                    embeddings_list = await asyncio.gather(
                        *[
                            self.embedding_func(batch, context="document")
                            for batch in batches
                        ]
                    )
                except Exception as e:
                    logger.error(
                        f"[{self.workspace}] Error embedding pending Db2 vector ops: {e}"
                    )
                    raise
                embeddings = np.concatenate(embeddings_list)
                if len(embeddings) != len(to_embed):
                    raise RuntimeError(
                        f"[{self.workspace}] Db2 embedding is not 1-1 with pending data"
                    )
                for (_, item), embedding in zip(to_embed, embeddings):
                    item["embeddings"] = embedding

            # Write all finalized buffered upserts to Db2
            sql_del = f"DELETE FROM {self.db.schema}.VECTOR_STORE WHERE WORKSPACE=? AND NAMESPACE=? AND ID=?"
            sql_ins = f"INSERT INTO {self.db.schema}.VECTOR_STORE (WORKSPACE, NAMESPACE, ID, TEXT, EMB) VALUES (?, ?, ?, ?, ?)"
            for k, item in list(self._pending_upserts.items()):
                emb_json = json.dumps(item["embeddings"], cls=NumpyEncoder)
                text = item["text"]
                await self.db.execute(sql_del, (self.workspace, self.namespace, k))
                await self.db.execute(
                    sql_ins,
                    (self.workspace, self.namespace, k, text, emb_json),
                    clob_idx={4, 5},
                )

            self._pending_upserts.clear()
            self._pending_deletes.clear()


# ==============================================================================
# 3. Db2 Relational Graph Storage Backend
# ==============================================================================
@final
@dataclass
class Db2GraphStorage(BaseGraphStorage):
    """Db2-backed relational graph storage implementation."""

    db: Db2DB = field(default=None)

    def __post_init__(self):
        self.db = Db2DB(self.global_config)

    async def initialize(self):
        await self.db.check_and_create_tables()

    async def has_node(self, node_name: str) -> bool:
        sql = f"SELECT COUNT(*) as N FROM {self.db.schema}.GRAPH_NODES WHERE WORKSPACE=? AND NAME=?"
        rows = await self.db.query(sql, (self.workspace, node_name))
        return rows[0]["n"] > 0 if rows else False

    async def has_edge(self, source: str, target: str) -> bool:
        sql = f"SELECT COUNT(*) as N FROM {self.db.schema}.GRAPH_EDGES WHERE WORKSPACE=? AND SOURCE=? AND TARGET=?"
        rows = await self.db.query(sql, (self.workspace, source, target))
        return rows[0]["n"] > 0 if rows else False

    async def node_degree(self, node_id: str) -> int:
        sql = f"SELECT COUNT(*) AS DEGREE FROM {self.db.schema}.GRAPH_EDGES WHERE WORKSPACE=? AND (SOURCE=? OR TARGET=?)"
        rows = await self.db.query(sql, (self.workspace, node_id, node_id))
        return int(rows[0]["degree"]) if rows else 0

    async def edge_degree(self, src_id: str, tgt_id: str) -> int:
        return await self.node_degree(src_id) + await self.node_degree(tgt_id)

    async def get_node(self, node_name: str) -> dict[str, Any] | None:
        sql = f"SELECT PROPERTIES FROM {self.db.schema}.GRAPH_NODES WHERE WORKSPACE=? AND NAME=?"
        rows = await self.db.query(sql, (self.workspace, node_name))
        return json.loads(rows[0]["properties"]) if rows else None

    async def get_edge(self, source: str, target: str) -> dict[str, Any] | None:
        sql = f"SELECT PROPERTIES FROM {self.db.schema}.GRAPH_EDGES WHERE WORKSPACE=? AND SOURCE=? AND TARGET=?"
        rows = await self.db.query(sql, (self.workspace, source, target))
        return json.loads(rows[0]["properties"]) if rows else None

    async def get_node_edges(self, node_name: str) -> list[tuple[str, str]] | None:
        # confirmed absent check per contract
        if not await self.has_node(node_name):
            return None
        sql = f"SELECT SOURCE, TARGET FROM {self.db.schema}.GRAPH_EDGES WHERE WORKSPACE=? AND (SOURCE=? OR TARGET=?)"
        rows = await self.db.query(sql, (self.workspace, node_name, node_name))
        return [(r["source"], r["target"]) for r in rows]

    async def upsert_node(self, node_name: str, node_data: dict[str, Any]) -> None:
        sql_del = f"DELETE FROM {self.db.schema}.GRAPH_NODES WHERE WORKSPACE=? AND NAME=?"
        sql_ins = f"INSERT INTO {self.db.schema}.GRAPH_NODES (WORKSPACE, NAME, PROPERTIES) VALUES (?, ?, ?)"

        props = json.dumps(node_data, cls=NumpyEncoder)
        await self.db.execute(sql_del, (self.workspace, node_name))
        await self.db.execute(sql_ins, (self.workspace, node_name, props), clob_idx={3})

    async def upsert_edge(self, source: str, target: str, edge_data: dict[str, Any]) -> None:
        sql_del = f"DELETE FROM {self.db.schema}.GRAPH_EDGES WHERE WORKSPACE=? AND SOURCE=? AND TARGET=?"
        sql_ins = f"INSERT INTO {self.db.schema}.GRAPH_EDGES (WORKSPACE, SOURCE, TARGET, PROPERTIES) VALUES (?, ?, ?, ?)"

        props = json.dumps(edge_data, cls=NumpyEncoder)
        await self.db.execute(sql_del, (self.workspace, source, target))
        await self.db.execute(
            sql_ins, (self.workspace, source, target, props), clob_idx={4}
        )

    async def delete_node(self, node_id: str) -> None:
        sql_node = f"DELETE FROM {self.db.schema}.GRAPH_NODES WHERE WORKSPACE=? AND NAME=?"
        sql_edge = f"DELETE FROM {self.db.schema}.GRAPH_EDGES WHERE WORKSPACE=? AND (SOURCE=? OR TARGET=?)"
        await self.db.execute(sql_node, (self.workspace, node_id))
        await self.db.execute(sql_edge, (self.workspace, node_id, node_id))

    async def remove_nodes(self, nodes: list[str]) -> None:
        if not nodes:
            return
        placeholders = ", ".join(["?"] * len(nodes))
        sql_node = f"DELETE FROM {self.db.schema}.GRAPH_NODES WHERE WORKSPACE=? AND NAME IN ({placeholders})"
        await self.db.execute(sql_node, (self.workspace,) + tuple(nodes))
        sql_edge = f"DELETE FROM {self.db.schema}.GRAPH_EDGES WHERE WORKSPACE=? AND (SOURCE IN ({placeholders}) OR TARGET IN ({placeholders}))"
        await self.db.execute(sql_edge, (self.workspace,) + tuple(nodes) + tuple(nodes))

    async def remove_edges(self, edges: list[tuple[str, str]]) -> None:
        if not edges:
            return
        sql = f"DELETE FROM {self.db.schema}.GRAPH_EDGES WHERE WORKSPACE=? AND SOURCE=? AND TARGET=?"
        for src, tgt in edges:
            await self.db.execute(sql, (self.workspace, src, tgt))

    async def get_all_labels(self) -> list[str]:
        sql = f"SELECT NAME FROM {self.db.schema}.GRAPH_NODES WHERE WORKSPACE=? ORDER BY NAME ASC"
        rows = await self.db.query(sql, (self.workspace,))
        return [r["name"] for r in rows]

    async def get_knowledge_graph(
        self,
        node_label: str,
        max_depth: int = 3,
        max_nodes: int | None = None,
    ) -> KnowledgeGraph:
        cap = self.global_config.get("max_graph_nodes", 1000)
        node_budget: int = cap if max_nodes is None else min(max_nodes, cap)

        if node_label == "*":
            sql = f"""
                SELECT n.NAME AS id,
                       n.PROPERTIES AS properties,
                       COALESCE(d.DEGREE, 0) AS DEGREE
                FROM {self.db.schema}.GRAPH_NODES n
                LEFT JOIN (
                    SELECT id, COUNT(*) AS DEGREE
                    FROM (
                        SELECT SOURCE AS id FROM {self.db.schema}.GRAPH_EDGES
                        WHERE WORKSPACE = ?
                        UNION ALL
                        SELECT TARGET AS id FROM {self.db.schema}.GRAPH_EDGES
                        WHERE WORKSPACE = ?
                    ) sub
                    GROUP BY id
                ) d ON d.id = n.NAME
                WHERE n.WORKSPACE = ?
                ORDER BY DEGREE DESC, n.NAME ASC
                FETCH FIRST {node_budget + 1} ROWS ONLY
            """
            node_rows = await self.db.query(sql, (self.workspace, self.workspace, self.workspace))
            degrees = {r["id"]: int(r.get("degree", 0)) for r in node_rows}
        else:
            node_rows, degrees = await self._bfs_frontier(node_label, max_depth, node_budget)

        if not node_rows:
            return KnowledgeGraph(nodes=[], edges=[], is_truncated=False)

        node_rows.sort(
            key=lambda r: (
                node_label != "*" and r["id"] != node_label,
                r.get("depth", 0),
                -degrees.get(r["id"], 0),
                r["id"],
            )
        )

        is_truncated = len(node_rows) > node_budget
        node_rows = node_rows[:node_budget]
        node_ids = {r["id"] for r in node_rows}

        nodes = []
        for r in node_rows:
            props = json.loads(r["properties"])
            props["id"] = r["id"]
            props["entity_id"] = r["id"]
            nodes.append(
                KnowledgeGraphNode(
                    id=r["id"],
                    labels=[r["id"]],
                    properties=props,
                )
            )

        edges: list[KnowledgeGraphEdge] = []
        if node_ids:
            placeholders = ", ".join(["?"] * len(node_ids))
            sql_edges = f"""
                SELECT SOURCE, TARGET, PROPERTIES FROM {self.db.schema}.GRAPH_EDGES
                WHERE WORKSPACE = ? AND SOURCE IN ({placeholders}) AND TARGET IN ({placeholders})
            """
            params = (self.workspace,) + tuple(node_ids) + tuple(node_ids)
            edge_rows = await self.db.query(sql_edges, params)
            edge_rows_sorted = sorted(edge_rows, key=lambda row: (row["source"], row["target"]))
            for r in edge_rows_sorted:
                edges.append(
                    KnowledgeGraphEdge(
                        id=f"{r['source']}-{r['target']}",
                        type="DIRECTED",
                        source=r["source"],
                        target=r["target"],
                        properties=json.loads(r["properties"]),
                    )
                )

        return KnowledgeGraph(nodes=nodes, edges=edges, is_truncated=is_truncated)

    async def _bfs_frontier(
        self, seed: str, max_depth: int, node_budget: int
    ) -> tuple[list[dict[str, Any]], dict[str, int]]:
        sql_seed = f"SELECT PROPERTIES FROM {self.db.schema}.GRAPH_NODES WHERE WORKSPACE = ? AND NAME = ?"
        seed_rows = await self.db.query(sql_seed, (self.workspace, seed))
        if not seed_rows:
            return [], {}

        collected: dict[str, dict[str, Any]] = {
            seed: {"id": seed, "properties": seed_rows[0]["properties"], "depth": 0}
        }
        degrees: dict[str, int] = {}
        frontier = [seed]
        depth = 0

        while frontier and depth < max_depth and len(collected) <= node_budget:
            depth += 1
            placeholders = ", ".join(["?"] * len(frontier))
            sql_edges = f"""
                SELECT SOURCE, TARGET FROM {self.db.schema}.GRAPH_EDGES
                WHERE WORKSPACE = ? AND (SOURCE IN ({placeholders}) OR TARGET IN ({placeholders}))
            """
            params = (self.workspace,) + tuple(frontier) + tuple(frontier)
            edges_rows = await self.db.query(sql_edges, params)

            next_frontier_candidates = set()
            for r in edges_rows:
                src, tgt = r["source"], r["target"]
                if src in frontier:
                    next_frontier_candidates.add(tgt)
                if tgt in frontier:
                    next_frontier_candidates.add(src)

            unvisited_neighbors = [nid for nid in next_frontier_candidates if nid not in collected]
            if not unvisited_neighbors:
                break

            neighbor_degrees = await self.node_degrees_batch(unvisited_neighbors)
            neighbor_nodes = await self.get_nodes_batch(unvisited_neighbors)

            sorted_neighbors = sorted(
                unvisited_neighbors,
                key=lambda nid: (-neighbor_degrees.get(nid, 0), nid)
            )

            frontier = []
            for nid in sorted_neighbors:
                if len(collected) > node_budget:
                    break
                if nid in neighbor_nodes:
                    collected[nid] = {
                        "id": nid,
                        "properties": json.dumps(neighbor_nodes[nid], cls=NumpyEncoder),
                        "depth": depth
                    }
                    degrees[nid] = neighbor_degrees.get(nid, 0)
                    frontier.append(nid)

        return list(collected.values()), degrees

    async def get_all_nodes(self) -> list[dict[str, Any]]:
        sql = f"SELECT NAME, PROPERTIES FROM {self.db.schema}.GRAPH_NODES WHERE WORKSPACE=?"
        rows = await self.db.query(sql, (self.workspace,))
        nodes = []
        for r in rows:
            props = json.loads(r["properties"])
            props["id"] = r["name"]
            props["entity_id"] = r["name"]
            nodes.append(props)
        return sorted(nodes, key=lambda n: n["id"])

    async def get_all_edges(self) -> list[dict[str, Any]]:
        sql = f"SELECT SOURCE, TARGET, PROPERTIES FROM {self.db.schema}.GRAPH_EDGES WHERE WORKSPACE=?"
        rows = await self.db.query(sql, (self.workspace,))
        edges = []
        for r in rows:
            props = json.loads(r["properties"])
            props["source"] = r["source"]
            props["target"] = r["target"]
            edges.append(props)
        return sorted(edges, key=lambda e: (e["source"], e["target"]))

    async def get_nodes_batch(self, node_ids: list[str]) -> dict[str, dict]:
        if not node_ids:
            return {}
        placeholders = ", ".join(["?"] * len(node_ids))
        sql = f"SELECT NAME, PROPERTIES FROM {self.db.schema}.GRAPH_NODES WHERE WORKSPACE=? AND NAME IN ({placeholders})"
        rows = await self.db.query(sql, (self.workspace,) + tuple(node_ids))
        return {r["name"]: json.loads(r["properties"]) for r in rows}

    async def get_edges_batch(
        self, pairs: list[dict[str, str]]
    ) -> dict[tuple[str, str], dict]:
        if not pairs:
            return {}
        or_clauses = []
        params = [self.workspace]
        for pair in pairs:
            or_clauses.append("(SOURCE=? AND TARGET=?)")
            params.extend([pair["src"], pair["tgt"]])
        or_sql = " OR ".join(or_clauses)
        sql = f"SELECT SOURCE, TARGET, PROPERTIES FROM {self.db.schema}.GRAPH_EDGES WHERE WORKSPACE=? AND ({or_sql})"
        rows = await self.db.query(sql, tuple(params))
        return {(r["source"], r["target"]): json.loads(r["properties"]) for r in rows}

    async def get_nodes_edges_batch(
        self, node_ids: list[str]
    ) -> dict[str, list[tuple[str, str]]]:
        if not node_ids:
            return {}
        placeholders = ", ".join(["?"] * len(node_ids))
        sql = f"SELECT SOURCE, TARGET FROM {self.db.schema}.GRAPH_EDGES WHERE WORKSPACE=? AND (SOURCE IN ({placeholders}) OR TARGET IN ({placeholders}))"
        params = (self.workspace,) + tuple(node_ids) + tuple(node_ids)
        rows = await self.db.query(sql, params)
        result = {nid: [] for nid in node_ids}
        for r in rows:
            src, tgt = r["source"], r["target"]
            if src in result:
                result[src].append((src, tgt))
            if tgt in result:
                result[tgt].append((src, tgt))
        return result

    async def node_degrees_batch(self, node_ids: list[str]) -> dict[str, int]:
        if not node_ids:
            return {}
        placeholders = ", ".join(["?"] * len(node_ids))
        sql = f"""
            SELECT id, COUNT(*) AS DEGREE
            FROM (
                SELECT SOURCE AS id FROM {self.db.schema}.GRAPH_EDGES
                WHERE WORKSPACE=? AND SOURCE IN ({placeholders})
                UNION ALL
                SELECT TARGET AS id FROM {self.db.schema}.GRAPH_EDGES
                WHERE WORKSPACE=? AND TARGET IN ({placeholders})
            ) sub
            GROUP BY id
        """
        params = (self.workspace,) + tuple(node_ids) + (self.workspace,) + tuple(node_ids)
        rows = await self.db.query(sql, params)
        result = {nid: 0 for nid in node_ids}
        for r in rows:
            result[r["id"]] = int(r["degree"])
        return result

    async def edge_degrees_batch(
        self, edge_pairs: list[tuple[str, str]]
    ) -> dict[tuple[str, str], int]:
        if not edge_pairs:
            return {}
        all_ids = list({nid for pair in edge_pairs for nid in pair})
        degrees = await self.node_degrees_batch(all_ids)
        return {(s, t): degrees.get(s, 0) + degrees.get(t, 0) for s, t in edge_pairs}

    async def get_popular_labels(self, limit: int = 300) -> list[str]:
        sql = f"""
            SELECT n.NAME AS id, COALESCE(d.DEGREE, 0) AS DEGREE
            FROM {self.db.schema}.GRAPH_NODES n
            LEFT JOIN (
                SELECT id, COUNT(*) AS DEGREE
                FROM (
                    SELECT SOURCE AS id FROM {self.db.schema}.GRAPH_EDGES
                    WHERE WORKSPACE = ?
                    UNION ALL
                    SELECT TARGET AS id FROM {self.db.schema}.GRAPH_EDGES
                    WHERE WORKSPACE = ?
                ) sub
                GROUP BY id
            ) d ON d.id = n.NAME
            WHERE n.WORKSPACE = ?
            ORDER BY DEGREE DESC, n.NAME ASC
            FETCH FIRST {limit} ROWS ONLY
        """
        rows = await self.db.query(sql, (self.workspace, self.workspace, self.workspace))
        return [r["id"] for r in rows]

    async def search_labels(self, query: str, limit: int = 50) -> list[str]:
        q = query.strip().lower()
        if not q:
            return []
        contains_pattern = f"%{q}%"
        prefix_pattern = f"{q}%"
        sql = f"""
            SELECT NAME,
                   CASE
                       WHEN LOWER(NAME) = ? THEN 1000
                       WHEN LOWER(NAME) LIKE ? THEN 500
                       ELSE 100 - LENGTH(NAME)
                   END AS SCORE
            FROM {self.db.schema}.GRAPH_NODES
            WHERE WORKSPACE = ? AND LOWER(NAME) LIKE ?
            ORDER BY SCORE DESC, NAME ASC
            FETCH FIRST {limit} ROWS ONLY
        """
        rows = await self.db.query(sql, (q, prefix_pattern, self.workspace, contains_pattern))
        return [r["name"] for r in rows]

    async def delete_nodes(self, node_names: list[str]) -> None:
        await self.remove_nodes(node_names)

    async def delete_edges(self, edges: list[tuple[str, str]]) -> None:
        await self.remove_edges(edges)

    async def drop(self) -> dict[str, str]:
        await self.db.execute(f"DELETE FROM {self.db.schema}.GRAPH_NODES WHERE WORKSPACE=?", (self.workspace,))
        await self.db.execute(f"DELETE FROM {self.db.schema}.GRAPH_EDGES WHERE WORKSPACE=?", (self.workspace,))
        return {"status": "success", "message": "graph data dropped"}

    async def index_done_callback(self) -> None:
        pass


# ==============================================================================
# 4. Db2 Document Status Storage Backend
# ==============================================================================
@final
@dataclass
class Db2DocStatusStorage(DocStatusStorage):
    """Db2-backed document status storage implementation."""

    db: Db2DB = field(default=None)
    supports_strict_point_reads: ClassVar[bool] = True

    def __post_init__(self):
        self.db = Db2DB(self.global_config)

    async def initialize(self):
        await self.db.check_and_create_tables()

    async def get_by_id(self, id: str) -> dict[str, Any] | None:
        sql = f"SELECT PROPERTIES FROM {self.db.schema}.DOC_STATUS WHERE WORKSPACE=? AND ID=?"
        rows = await self.db.query(sql, (self.workspace, id))
        if not rows:
            return None
        return json.loads(rows[0]["properties"])

    async def get_by_id_strict(self, id: str) -> dict[str, Any] | None:
        return await self.get_by_id(id)

    async def get_by_ids(self, ids: list[str]) -> list[dict[str, Any] | None]:
        results = []
        for id in ids:
            results.append(await self.get_by_id(id))
        return results

    async def filter_keys(self, keys: set[str]) -> set[str]:
        if not keys:
            return set()
        sql = f"SELECT ID FROM {self.db.schema}.DOC_STATUS WHERE WORKSPACE=?"
        rows = await self.db.query(sql, (self.workspace,))
        existing_keys = {r["id"] for r in rows}
        return keys - existing_keys

    async def upsert(self, data: dict[str, dict[str, Any]]) -> None:
        if not data:
            return

        current_time = int(time.time())
        sql_del = f"DELETE FROM {self.db.schema}.DOC_STATUS WHERE WORKSPACE=? AND ID=?"
        sql_ins = f"INSERT INTO {self.db.schema}.DOC_STATUS (WORKSPACE, ID, STATUS, CONTENT_SUMMARY, CREATED_AT, UPDATED_AT, PROPERTIES) VALUES (?, ?, ?, ?, ?, ?, ?)"

        for k, v in data.items():
            status = v.get("status", "pending")
            summary = v.get("content_summary", "")

            # Keep timestamps or set them if new
            existing = await self.get_by_id(k)
            if existing is not None:
                created_at = existing.get("created_at", current_time)
                updated_at = current_time
            else:
                created_at = current_time
                updated_at = current_time

            v["created_at"] = created_at
            v["updated_at"] = updated_at
            v["_id"] = k

            props_json = json.dumps(v, cls=NumpyEncoder)

            await self.db.execute(sql_del, (self.workspace, k))
            await self.db.execute(
                sql_ins,
                (self.workspace, k, status, summary, created_at, updated_at, props_json),
                clob_idx={4, 7},
            )

    async def _get_all_properties(self) -> dict[str, dict[str, Any]]:
        sql = f"SELECT ID, PROPERTIES FROM {self.db.schema}.DOC_STATUS WHERE WORKSPACE=?"
        rows = await self.db.query(sql, (self.workspace,))
        result = {}
        for r in rows:
            try:
                result[r["id"]] = json.loads(r["properties"])
            except Exception:
                continue
        return result

    async def get_docs_by_statuses(
        self, statuses: list[DocStatus], strict: bool = False
    ) -> dict[str, DocProcessingStatus]:
        if not statuses:
            return {}
        status_values = {s.value for s in statuses}
        all_props = await self._get_all_properties()
        result = {}
        for k, v in all_props.items():
            try:
                if v.get("status") not in status_values:
                    continue
                result[k] = self._doc_processing_status_from_row(v)
            except (KeyError, TypeError) as e:
                logger.error(f"[{self.workspace}] Missing required field for document {k}: {e}")
                if strict:
                    raise
                continue
        return result

    async def get_docs_by_ids(
        self, doc_ids: Sequence[str], *, strict: bool = False
    ) -> dict[str, DocSchedulingRecord]:
        ids = [str(d) for d in doc_ids]
        if not ids:
            return {}
        result: dict[str, DocSchedulingRecord] = {}
        for doc_id in ids:
            row = await self.get_by_id(doc_id)
            if row is None:
                continue
            record = self._scheduling_record_from_row(doc_id, row)
            if record is None:
                if strict:
                    raise TypeError(f"Unusable scheduling row {doc_id}")
                continue
            result[doc_id] = record
        return result

    async def get_full_docs_by_ids(
        self, doc_ids: Sequence[str], *, strict: bool = False
    ) -> dict[str, DocProcessingStatus]:
        ids = [str(d) for d in doc_ids]
        if not ids:
            return {}
        result: dict[str, DocProcessingStatus] = {}
        for doc_id in ids:
            row = await self.get_by_id(doc_id)
            if row is None:
                continue
            try:
                result[doc_id] = self._doc_processing_status_from_row(row)
            except (KeyError, TypeError) as e:
                logger.error(
                    f"[{self.workspace}] Skipping document '{doc_id}' — required field missing or wrong type: {e!r}"
                )
                if strict:
                    raise
                continue
        return result

    async def get_status_counts(self) -> dict[str, int]:
        counts = {status.value: 0 for status in DocStatus}
        sql = f"SELECT STATUS, COUNT(*) as N FROM {self.db.schema}.DOC_STATUS WHERE WORKSPACE=? GROUP BY STATUS"
        rows = await self.db.query(sql, (self.workspace,))
        for r in rows:
            status_val = r["status"]
            count_val = r["n"]
            if status_val in counts:
                counts[status_val] = int(count_val)
        return counts

    async def get_all_status_counts(self) -> dict[str, int]:
        counts = {status.value: 0 for status in DocStatus}
        sql = f"SELECT STATUS, COUNT(*) as N FROM {self.db.schema}.DOC_STATUS GROUP BY STATUS"
        rows = await self.db.query(sql, ())
        for r in rows:
            status_val = r["status"]
            count_val = r["n"]
            if status_val in counts:
                counts[status_val] = int(count_val)
        counts["all"] = sum(counts.values())
        return counts

    async def count_docs_by_status(self) -> dict[str, int]:
        # Keep for backward compatibility/internal use
        return await self.get_status_counts()

    async def get_docs_by_track_id(
        self, track_id: str
    ) -> dict[str, DocProcessingStatus]:
        sql = f"SELECT ID, PROPERTIES FROM {self.db.schema}.DOC_STATUS WHERE WORKSPACE=? AND TRACK_ID=?"
        rows = await self.db.query(sql, (self.workspace, track_id))
        result = {}
        for r in rows:
            doc_id = r["id"]
            try:
                properties = json.loads(r["properties"])
                result[doc_id] = DocProcessingStatus.from_stored(self._normalize_status_row(properties))
            except Exception as e:
                logger.error(f"[{self.workspace}] Failed to parse doc status properties for {doc_id}: {e}")
                continue
        return result

    async def get_docs_paginated(
        self,
        status_filter: DocStatus | None = None,
        status_filters: list[DocStatus] | None = None,
        page: int = 1,
        page_size: int = 50,
        sort_field: str = "updated_at",
        sort_direction: str = "desc",
    ) -> tuple[list[tuple[str, DocProcessingStatus]], int]:
        status_filter_values = self.resolve_status_filter_values(
            status_filter=status_filter,
            status_filters=status_filters,
        )

        if page < 1:
            page = 1
        if page_size < 10:
            page_size = 10
        elif page_size > 200:
            page_size = 200

        if sort_field not in ["created_at", "updated_at", "id", "file_path"]:
            sort_field = "updated_at"

        if sort_direction.lower() not in ["asc", "desc"]:
            sort_direction = "desc"

        all_props = await self._get_all_properties()

        projections: list[tuple[Any, str]] = []
        for doc_id, doc_data in all_props.items():
            if (
                status_filter_values is not None
                and doc_data.get("status") not in status_filter_values
            ):
                continue
            if not self._row_is_hydratable(doc_id, doc_data):
                continue

            if sort_field == "id":
                sort_key = doc_id
            elif sort_field == "file_path":
                sort_key = doc_data.get("file_path") or "no-file-path"
            else:
                sort_key = doc_data.get(sort_field, "")
            projections.append((sort_key, doc_id))

        total_count = len(projections)

        reverse_sort = sort_direction.lower() == "desc"
        projections.sort(key=lambda t: t[0], reverse=reverse_sort)

        start_idx = (page - 1) * page_size
        end_idx = start_idx + page_size
        page_doc_ids = [doc_id for _, doc_id in projections[start_idx:end_idx]]

        paginated_docs: list[tuple[str, DocProcessingStatus]] = []
        for doc_id in page_doc_ids:
            row = all_props[doc_id]
            row_without_chunks = {
                k: v for k, v in row.items() if k != "chunks_list"
            }
            doc_status = self._doc_processing_status_from_row(row_without_chunks)
            paginated_docs.append((doc_id, doc_status))

        return paginated_docs, total_count

    async def get_doc_by_file_path(self, file_path: str) -> dict[str, Any] | None:
        all_props = await self._get_all_properties()
        for doc_id, doc_data in all_props.items():
            if doc_data.get("file_path") == file_path:
                return doc_data
        return None

    async def get_doc_by_file_basename(
        self, basename: str
    ) -> tuple[str, dict[str, Any]] | None:
        if not basename or basename == "unknown_source":
            return None
        all_props = await self._get_all_properties()
        for doc_id, doc_data in all_props.items():
            if doc_data.get("file_path") == basename and not self._is_duplicate_row(doc_data):
                return doc_id, doc_data
        return None

    async def get_doc_by_content_hash(
        self, content_hash: str, *, exclude_doc_id: str | None = None
    ) -> tuple[str, dict[str, Any]] | None:
        if not content_hash:
            return None
        all_props = await self._get_all_properties()
        best: tuple[tuple[str, str], str, dict[str, Any]] | None = None
        for doc_id, doc_data in all_props.items():
            if doc_id == exclude_doc_id:
                continue
            if self._row_points_at_as_duplicate(doc_data, exclude_doc_id):
                continue
            if doc_data.get("content_hash") != content_hash:
                continue
            sort_key = self._row_sort_key(doc_id, doc_data)
            if best is None or sort_key < best[0]:
                best = (sort_key, doc_id, doc_data)
        if best is None:
            return None
        return best[1], best[2]

    async def resolve_doc_source_strict(
        self, canonical_source_key: str
    ) -> SourceResolution:
        if not canonical_source_key or canonical_source_key == "unknown_source":
            return SourceAbsent()
        all_props = await self._get_all_properties()
        candidates: list[tuple[str, dict[str, Any]]] = []
        for doc_id, row in all_props.items():
            if row.get("file_path") == canonical_source_key and not self._is_duplicate_row(row):
                candidates.append((doc_id, row))
        if not candidates:
            return SourceAbsent()
        if len(candidates) == 1:
            doc_id, row = candidates[0]
            return SourceUnique(
                doc_id=doc_id,
                doc=self._scheduling_record_from_row(doc_id, row),
            )
        return SourceConflict(
            candidate_count=len(candidates),
            sample_doc_ids=tuple(sorted(doc_id for doc_id, _ in candidates)),
        )

    async def get_docs_by_statuses_page(
        self,
        statuses: list[DocStatus],
        *,
        limit: int,
        position: CursorPosition = CURSOR_START,
        strict: bool = False,
    ) -> DocStatusPage:
        if limit <= 0:
            raise ValueError(f"page limit must be positive, got {limit}")
        if not statuses or position is CURSOR_END:
            return DocStatusPage(docs={}, next_position=CURSOR_END)
        last_key: tuple[str, str] | None = None
        if isinstance(position, CursorAfter):
            last_key = self._decode_cursor(position.opaque)
        status_values = {s.value for s in statuses}

        all_props = await self._get_all_properties()

        def _candidates():
            for doc_id, row in all_props.items():
                if not isinstance(row, dict):
                    if strict:
                        raise TypeError(f"doc_status record {doc_id} is not a mapping")
                    continue
                if row.get("status") not in status_values:
                    continue
                key = self._row_sort_key(doc_id, row)
                if last_key is not None and key <= last_key:
                    continue
                yield key, doc_id, row

        selected = sorted(_candidates(), key=lambda t: t[0])[:limit]
        docs: dict[str, DocSchedulingRecord] = {}
        for key, doc_id, row in selected:
            record = self._scheduling_record_from_row(doc_id, row)
            if record is None:
                continue
            docs[doc_id] = record

        if len(selected) < limit:
            next_position = CURSOR_END
        else:
            next_position = CursorAfter(self._encode_cursor(selected[-1][0]))
        return DocStatusPage(docs=docs, next_position=next_position)

    async def count_docs_by_statuses(
        self, statuses: list[DocStatus], *, strict: bool = True
    ) -> int:
        if not statuses:
            return 0
        status_values = {s.value for s in statuses}
        all_props = await self._get_all_properties()
        count = 0
        for doc_id, row in all_props.items():
            if not isinstance(row, dict) or "status" not in row:
                if strict:
                    raise TypeError(f"doc_status record {doc_id} has no readable status")
                continue
            if row.get("status") in status_values:
                count += 1
        return count

    async def update_doc_status_fields(
        self,
        doc_id: str,
        fields: dict[str, Any],
        *,
        missing_ok: bool = False,
    ) -> None:
        if "created_at" in fields:
            raise ValueError(
                "created_at is an immutable scheduling sort key and cannot be changed"
            )
        row = await self.get_by_id(doc_id)
        if row is None:
            if missing_ok:
                return
            raise StorageRecordNotFoundError(doc_id)
        merged = {**row, **fields}
        merged.pop("_id", None)
        await self.upsert({doc_id: merged})

    async def delete(self, doc_ids: list[str]) -> None:
        if not doc_ids:
            return
        placeholders = ",".join(["?"] * len(doc_ids))
        sql = f"DELETE FROM {self.db.schema}.DOC_STATUS WHERE WORKSPACE=? AND ID IN ({placeholders})"
        await self.db.execute(sql, (self.workspace, *doc_ids))

    async def is_empty(self) -> bool:
        sql = f"SELECT COUNT(*) as N FROM {self.db.schema}.DOC_STATUS WHERE WORKSPACE=?"
        rows = await self.db.query(sql, (self.workspace,))
        if not rows:
            return True
        return int(rows[0]["n"]) == 0

    async def drop(self) -> dict[str, str]:
        sql = f"DELETE FROM {self.db.schema}.DOC_STATUS WHERE WORKSPACE=?"
        await self.db.execute(sql, (self.workspace,))
        return {"status": "success", "message": "document status data dropped"}

    async def index_done_callback(self) -> None:
        pass

    @staticmethod
    def _is_duplicate_row(row: Any) -> bool:
        if not isinstance(row, dict):
            return False
        metadata = row.get("metadata")
        return bool(isinstance(metadata, dict) and metadata.get("is_duplicate"))

    @staticmethod
    def _row_points_at_as_duplicate(row: Any, doc_id: str | None) -> bool:
        if not doc_id or not isinstance(row, dict):
            return False
        metadata = row.get("metadata")
        if not isinstance(metadata, dict) or not metadata.get("is_duplicate"):
            return False
        return metadata.get("original_doc_id") == doc_id

    @staticmethod
    def _row_sort_key(doc_id: str, row: dict[str, Any]) -> tuple[str, str]:
        created = row.get("created_at")
        return (str(created) if created is not None else "", doc_id)

    @staticmethod
    def _encode_cursor(key: tuple[str, str]) -> str:
        return json.dumps(list(key), ensure_ascii=False)

    @staticmethod
    def _decode_cursor(opaque: str) -> tuple[str, str]:
        try:
            decoded = json.loads(opaque)
            if not isinstance(decoded, list) or len(decoded) != 2:
                raise ValueError("cursor must be a two-element list")
            created, doc_id = decoded
            if not isinstance(created, str) or not isinstance(doc_id, str):
                raise ValueError("cursor fields must be strings")
        except (ValueError, TypeError) as e:
            raise StorageControlPlaneError(
                f"Malformed scheduling cursor for Db2DocStatusStorage: {e}"
            ) from e
        return (created, doc_id)

    def _scheduling_record_from_row(
        self, doc_id: str, row: dict[str, Any]
    ) -> DocSchedulingRecord | None:
        try:
            raw_status = row["status"]
            status = (
                raw_status
                if isinstance(raw_status, DocStatus)
                else DocStatus(raw_status)
            )
            created_at = str(row.get("created_at", ""))
            updated_at = str(row.get("updated_at", created_at))
            metadata = row.get("metadata")
            if not isinstance(metadata, dict):
                metadata = {}
            return DocSchedulingRecord(
                id=doc_id,
                status=status,
                created_at=created_at,
                updated_at=updated_at,
                file_path=row.get("file_path") or "no-file-path",
                track_id=row.get("track_id"),
                has_custom_chunk_journal=isinstance(metadata, dict)
                and isinstance(metadata.get(CUSTOM_CHUNK_PATCH_METADATA_KEY), dict),
            )
        except Exception as e:
            logger.error(f"[{self.workspace}] Unusable scheduling row {doc_id}: {e}")
            return None

    def _row_is_hydratable(self, doc_id: str, row: dict[str, Any]) -> bool:
        try:
            DocProcessingStatus.from_stored(self._normalize_status_row(dict(row)))
            return True
        except (KeyError, TypeError) as e:
            logger.error(f"[{self.workspace}] Error processing document {doc_id}: {e}")
            return False

    @classmethod
    def _doc_processing_status_from_row(
        cls, row: dict[str, Any]
    ) -> DocProcessingStatus:
        data = cls._normalize_status_row(copy.deepcopy(row))
        return DocProcessingStatus.from_stored(data)

    @staticmethod
    def _normalize_status_row(data: dict[str, Any]) -> dict[str, Any]:
        data.pop("content", None)
        if not data.get("file_path"):
            data["file_path"] = "no-file-path"
        data.setdefault("metadata", {})
        data.setdefault("error_msg", None)
        return data
