# GraphRAG on IBM Db2

A fork of [LightRAG](https://github.com/HKUDS/LightRAG) that runs **entirely on IBM Db2**. All four LightRAG storage layers — key-value, vector, knowledge graph and document status — are persisted in a single Db2 database. No Postgres, Neo4j, Redis or Qdrant required.

The fork also ships a **Graph Explorer** demo UI and an **OpenShift** deployment.

> The original upstream README is kept in [`README-LightRAG.md`](README-LightRAG.md). Upstream remote: `HKUDS/LightRAG`.

## What's added

| Area | Files | Description |
|------|-------|-------------|
| Db2 storage backend | [`lightrag/kg/db2_impl.py`](lightrag/kg/db2_impl.py) | `Db2KVStorage`, `Db2VectorStorage`, `Db2GraphStorage`, `Db2DocStatusStorage` built on `ibm_db`. Tables are auto-created on first start. |
| Graph Explorer | [`lightrag/api/explorer/`](lightrag/api/explorer), [`explorer_routes.py`](lightrag/api/routers/explorer_routes.py), [`explorer_themes.py`](lightrag/api/explorer_themes.py) | Browser UI at `/explorer` for graph, search, paths, network, map, documents, events, Q&A over the data, and report generation. API under `/explorer-api`. |
| Container image | [`Dockerfile`](Dockerfile) | Installs `ibm_db`; OpenShift-compatible (group-0 permissions, arbitrary UID). |
| OpenShift | [`lightrag-openshift.yaml`](lightrag-openshift.yaml) | ImageStream, BuildConfig, Deployment, Service, TLS Route (namespace `db2-rag`). |

## Architecture

```mermaid
flowchart LR
    U[Browser] --> R[OpenShift Route]
    R --> S[LightRAG API :9621]
    S --> W[/webui - LightRAG UI/]
    S --> E[/explorer - Graph Explorer/]
    S -->|ibm_db| D[(IBM Db2<br/>schema LIGHTRAG)]
    S --> L[LLM + embedding service]
```

## Db2 schema

Created automatically under the schema set by `DB2_SCHEMA` (default `LIGHTRAG`). All tables are keyed by `WORKSPACE`, so multiple workspaces share one database.

| Table | Purpose |
|-------|---------|
| `KV_STORE` | Text chunks, LLM cache, full docs (KV storage) |
| `VECTOR_STORE` | Embeddings (stored as JSON CLOB) and text |
| `GRAPH_NODES` / `GRAPH_EDGES` | Knowledge graph entities and relations |
| `DOC_STATUS` | Document processing status |

Vector search is currently a client-side cosine similarity (NumPy) over the workspace/namespace candidate set — fine for demo-scale data, not for millions of vectors.

## Configuration

Select Db2 for every storage layer:

```bash
LIGHTRAG_KV_STORAGE=Db2KVStorage
LIGHTRAG_VECTOR_STORAGE=Db2VectorStorage
LIGHTRAG_GRAPH_STORAGE=Db2GraphStorage
LIGHTRAG_DOC_STATUS_STORAGE=Db2DocStatusStorage

DB2_HOST=db2
DB2_PORT=50000
DB2_DATABASE=RAGDB
DB2_USER=db2inst1
DB2_PASSWORD=<secret>
DB2_SCHEMA=LIGHTRAG

# Optional: Graph Explorer theme (defaults to the workspace name)
# EXPLORER_THEME=
```

Also configure your LLM and embedding bindings as described in [`env.example`](env.example).

## Run locally

```bash
pip install -e ".[api]" ibm_db==3.2.6
cp env.example .env      # set the Db2 + LLM/embedding variables above
lightrag-server          # http://localhost:9621
```

- LightRAG UI: `http://localhost:9621/webui`
- Graph Explorer: `http://localhost:9621/explorer/`
- API docs: `http://localhost:9621/docs`

## Deploy to OpenShift

Prerequisites: a running Db2 service named `db2` in namespace `db2-rag` and a secret `db2-secret` with key `DB2INST1_PASSWORD`.

```bash
oc apply -f lightrag-openshift.yaml
oc start-build lightrag --from-dir=. --follow -n db2-rag
oc get route lightrag -n db2-rag
```

Adjust the namespace, Db2 host and embedding model (`EMBEDDING_MODEL`) in the manifest to match your environment.

## Graph Explorer endpoints

`/explorer-api/` — `config`, `graph`, `search`, `entity`, `path`, `network`, `ask-data`, `documents`, `document`, `events`, `places`, `enrich`, `enrich/status`, `findings`, `report`. All routes honour the LightRAG API key when configured.

## License

MIT, inherited from [LightRAG](LICENSE).
