"""本地 Qdrant 通话索引及章节只读工具；embedding 与聊天模型独立配置。"""

import json
import math
import uuid
from pathlib import Path

from dotenv import dotenv_values

from apps.auto_weekly.analysis.call_documents import VERSION, digest, text_evidence
from apps.auto_weekly.reporting.results import save_debug


class EmbeddingConfigError(ValueError):
    """缺少显式 embedding 配置；不自动调用聊天端点或下载模型。"""


class OpenAIEmbedding:
    """使用 OpenAI 兼容 embeddings API；密钥只存于客户端，不进入索引身份。"""

    def __init__(self, env_file):
        from openai import AsyncOpenAI

        values = dotenv_values(env_file, interpolate=False)
        required = ("EMBEDDING_API_KEY", "EMBEDDING_BASE_URL", "EMBEDDING_MODEL")
        if any(not values.get(key) for key in required):
            raise EmbeddingConfigError(
                "请配置 EMBEDDING_API_KEY、EMBEDDING_BASE_URL、EMBEDDING_MODEL"
            )
        self.model = str(values["EMBEDDING_MODEL"])
        # SDK 自行追加 /embeddings；兼容复制 curl 完整端点的配置。
        base_url = str(values["EMBEDDING_BASE_URL"]).rstrip("/")
        if base_url.endswith("/embeddings"):
            base_url = base_url.removesuffix("/embeddings")
        dimensions = values.get("EMBEDDING_DIMENSIONS")
        self.dimensions = int(dimensions) if dimensions else None
        if self.dimensions is not None and self.dimensions <= 0:
            raise EmbeddingConfigError("EMBEDDING_DIMENSIONS 必须为正数")
        self.identity = dict(
            model=self.model,
            base_url=base_url,
            dimensions=self.dimensions,
        )
        self.client = AsyncOpenAI(
            api_key=values["EMBEDDING_API_KEY"],
            base_url=base_url,
            timeout=60,
            max_retries=1,
        )

    async def embed(self, texts):
        if self.dimensions is None:
            response = await self.client.embeddings.create(
                input=texts, model=self.model, encoding_format="float"
            )
        else:
            response = await self.client.embeddings.create(
                input=texts,
                model=self.model,
                dimensions=self.dimensions,
                encoding_format="float",
            )
        if len(response.data) != len(texts):
            raise ValueError("embedding 返回数量不匹配")
        # 部分兼容服务省略 index；单条请求可确定归属，批量则逐条重取，
        # 避免将未知顺序的向量绑定到错误通话。混合/重复索引仍拒绝。
        if response.data and all(r.index is None for r in response.data):
            if len(texts) == 1:
                return [response.data[0].embedding]
            return [(await self.embed([text]))[0] for text in texts]
        if any(type(r.index) is not int for r in response.data):
            raise ValueError("embedding 返回索引不匹配")
        if sorted(r.index for r in response.data) != list(range(len(texts))):
            raise ValueError("embedding 返回索引不匹配")
        return [r.embedding for r in sorted(response.data, key=lambda r: r.index)]

    async def close(self):
        await self.client.close()


def validate_vectors(vectors, count, dimensions=None):
    """拒绝不完整、非有限、维度变化及零向量，失败不能形成可复用索引。"""
    if len(vectors) != count or not vectors:
        raise ValueError("embedding 返回数量不匹配")
    size = dimensions or len(vectors[0])
    if size <= 0 or any(
        len(v) != size
        or not any(v)
        or any(type(x) not in (int, float) or not math.isfinite(x) for x in v)
        for v in vectors
    ):
        raise ValueError("embedding 向量无效或维度变化")
    return size


class CallIndex:
    """按完整资料和 embedding 身份隔离缓存；只保存本地、范围内销售资料。"""

    def __init__(self, root, documents, chunks, embedding, budget, identity_scope=None):
        self.documents = {d["call_id"]: d for d in documents}
        self.chunks = {c["ref"]: c for c in chunks}
        self.embedding, self.budget = embedding, budget
        identity = dict(
            version=VERSION,
            embedding=embedding.identity,
            documents=documents,
            chunks=chunks,
            scope=identity_scope,
        )
        self.fingerprint = digest(identity)
        self.directory = Path(root) / self.fingerprint
        self.directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.client = None
        self.dimensions = None
        self.reused = False

    async def build(self):
        """先建向量再提交 ready 清单；中途失败的 collection 下次重新建立。"""
        from qdrant_client import AsyncQdrantClient, models

        if not self.chunks:
            raise ValueError("销售范围没有可索引文本")
        self.client = AsyncQdrantClient(path=str(self.directory / "qdrant"))
        manifest_path = self.directory / "manifest.json"
        if manifest_path.exists():
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            if (
                manifest.get("status") == "ready"
                and manifest.get("fingerprint") == self.fingerprint
                and await self.client.collection_exists("calls")
            ):
                count = await self.client.count("calls", exact=True)
                if count.count == len(self.chunks):
                    self.dimensions = manifest["dimensions"]
                    self.reused = True
                    return
        if await self.client.collection_exists("calls"):
            await self.client.delete_collection("calls")
        save_debug(
            self.directory,
            "manifest.json",
            dict(status="building", fingerprint=self.fingerprint),
        )
        rows = list(self.chunks.values())
        for offset in range(0, len(rows), 32):
            self.budget.check()
            batch = rows[offset : offset + 32]
            vectors = await self.embedding.embed(
                [c["label"] + "\n" + c["text"] for c in batch]
            )
            self.dimensions = validate_vectors(vectors, len(batch), self.dimensions)
            if offset == 0:
                await self.client.create_collection(
                    "calls",
                    vectors_config=models.VectorParams(
                        size=self.dimensions, distance=models.Distance.COSINE
                    ),
                )
            await self.client.upsert(
                "calls",
                points=[
                    models.PointStruct(
                        id=str(uuid.uuid5(uuid.NAMESPACE_URL, c["ref"])),
                        vector=vector,
                        payload=dict(ref=c["ref"], call_id=c["call_id"]),
                    )
                    for c, vector in zip(batch, vectors, strict=True)
                ],
            )
        save_debug(
            self.directory,
            "manifest.json",
            dict(
                status="ready",
                fingerprint=self.fingerprint,
                dimensions=self.dimensions,
                chunks=len(rows),
                documents=len(self.documents),
                embedding=self.embedding.identity,
            ),
        )

    async def search(self, query, call_ids=None, limit=4):
        """在条件选定的通话集合内搜索；空集合必须返回空，而不是退回全库。"""
        from qdrant_client import models

        self.budget.check()
        if call_ids is not None and not call_ids:
            return []
        vector = await self.embedding.embed([query])
        validate_vectors(vector, 1, self.dimensions)
        query_filter = (
            None
            if call_ids is None
            else models.Filter(
                must=[
                    models.FieldCondition(
                        key="call_id", match=models.MatchAny(any=call_ids)
                    )
                ]
            )
        )
        assert self.client is not None
        response = await self.client.query_points(
            "calls",
            query=vector[0],
            query_filter=query_filter,
            limit=max(1, min(limit, 8)),
            with_payload=True,
        )
        return [
            dict(self.chunks[p.payload["ref"]], score=p.score)
            for p in response.points
            if p.payload and p.payload.get("ref") in self.chunks
        ]

    async def close(self):
        if self.client is not None:
            await self.client.close()
        await self.embedding.close()


class ConversationTools:
    """章节工具：按条件检索、按来源取回上下文；只接受程序已加载的 call_id。"""

    def __init__(self, index, evidence_tools):
        self.index, self.evidence_tools = index, evidence_tools

    async def search_conversations(
        self,
        query: str,
        field: str = "",
        value: str = "",
        duration_band: str = "",
        limit: int = 4,
    ) -> dict:
        """检索销售资料。field 必须是输入给出的完整 tag/detail 字段键；value 精确匹配原值。

        value=缺失或空白 可选择无该字段观测的通话；duration_band 使用章节给定档位。
        结果明确区分 ASR 与已有分析文本；未返回完整正文的引用不可作为已阅读证据。
        """
        ids = []
        for call_id, doc in self.index.documents.items():
            fields = doc["metadata"]["fields"]
            if field and (
                (value == "缺失或空白" and fields.get(field))
                or (value != "缺失或空白" and value not in fields.get(field, []))
            ):
                continue
            if duration_band and duration_band != doc["metadata"]["duration_band"]:
                continue
            ids.append(call_id)
        hits = await self.index.search(query, ids, limit)
        refs = [h["ref"] for h in hits]
        result = self.evidence_tools.get_evidence(refs)
        result["matches"] = [
            dict(
                ref=h["ref"], call_id=h["call_id"], source=h["source"], score=h["score"]
            )
            for h in hits
        ]
        self.evidence_tools.records.append(
            dict(
                tool="search_conversations",
                query=query,
                field=field,
                value=value,
                duration_band=duration_band,
                refs=refs,
            )
        )
        return result

    def get_conversation(self, call_id: str, cursor: int = 0) -> dict:
        """按原文顺序分页取回整通资料；next_cursor 非空时可继续取回，绝不暗中截断。"""
        refs = [c["ref"] for c in self.index.chunks.values() if c["call_id"] == call_id]
        cursor = max(0, cursor)
        if not refs:
            return dict(not_found=[call_id], next_cursor=None)
        page = refs[cursor : cursor + 4]
        result = self.evidence_tools.get_evidence(page)
        result.update(
            call_id=call_id, next_cursor=cursor + 4 if cursor + 4 < len(refs) else None
        )
        self.evidence_tools.records.append(
            dict(tool="get_conversation", call_id=call_id, cursor=cursor, refs=page)
        )
        return result


def register_text(chunks, catalog, scope):
    """注册所有片段，但模型只可引用本次输入或工具实际交付过的条目。"""
    catalog.update({c["ref"]: text_evidence(c, scope) for c in chunks})
