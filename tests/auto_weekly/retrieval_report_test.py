"""新检索流程验收：真实本地 Qdrant＋模拟 embedding/模型，无网络。"""

import copy
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

from report_test import FakeClient, MAPPING, data_fixture, write_fixture

from apps.auto_weekly.agents.call_retrieval import CallIndex, ConversationTools, OpenAIEmbedding, validate_vectors
from apps.auto_weekly.agents.input_budget import InputBudget
from apps.auto_weekly.agents.models import ReportAnalysis
from apps.auto_weekly.analysis.call_documents import build_documents, chunk_documents, sales_data
from apps.auto_weekly.analysis.section_statistics import build_statistics
from apps.auto_weekly.common.budget import TaskBudget
from apps.auto_weekly.reporting.chapter_tasks import CHAPTERS, pack_evidence, synthesize
from apps.auto_weekly.reporting.report_output import report_output
from apps.auto_weekly.reporting.section_context import EvidenceTools
from apps.auto_weekly.reporting.weekly import run_report


class OfflineEmbedding:
    """仅测试使用的确定性向量；生产代码没有隐式替代 embedding 的路径。"""

    def __init__(self, _=None):
        self.identity = dict(model="offline-test-only", dimensions=8)
        self.requests = []
        self.closed = False

    async def embed(self, texts):
        self.requests.append(texts)
        return [[(b + 1) / 256 for b in hashlib.sha256(t.encode()).digest()[:8]] for t in texts]

    async def close(self):
        self.closed = True


def retrieval_data():
    data = data_fixture()
    for row in data["calls"]:
        row["call_category"] = "internal" if row["call_id"] == "4" else "car_sales"
    data["calls"][0]["duration"] = 10
    data["calls"][1]["duration"] = 45
    data["calls"][2]["duration"] = 150
    data["details"] = [dict(id=100 + i, call_id=str(i), type=2, label_name="AI总结", text_result="客户比较价格，希望了解具体配置，尚未确认下一次安排。") for i in range(1, 5)]
    data["details"].append(dict(id=200, call_id="1", type=1, label_name="客户情绪", text_result="未提及"))
    data["tags"][2]["tag_value"] = None
    data["asr_segments"] = [r for r in data["asr_segments"] if r["call_id"] == "1"]
    data["asr_tasks"] = [r for r in data["asr_tasks"] if r["call_id"] == "1"]
    data["asr_segments"].append(dict(id=900, call_id="1", task_id="right", spk=0, begin=10, end=15, text="请说明预算条件"))
    data["asr_tasks"].append(dict(call_id="1", task_id="right", segment_count=1, nonempty_segments=1))
    return data


class RetrievalClient(FakeClient):
    async def analyze(self, kind, payload, schema):
        self.calls.append((kind, copy.deepcopy(payload)))
        assert kind != "asr", "新流程不能调用前置 ASR Agent"
        text_refs = [r for r in payload["evidence_refs"] if r.startswith(("A/", "D/"))]
        ref = text_refs[0] if text_refs else "M/all_calls"
        section = payload["section"]
        return dict(
            overview=[dict(text="本次销售通话数为 {{M/all_calls}} 通。", evidence_refs=["M/all_calls"])],
            findings=[] if section in ("summary", "actions") else [dict(text="已有资料显示客户关注方案，建议补充下一步确认。", evidence_refs=[ref])],
            recommendations=[] if section == "summary" else [dict(text="围绕已有问题补充下一步安排，并复核客户回应。", evidence_refs=[ref])],
            limitations=["已有总结不能代替逐字原话。"],
        )


class DocumentTest(unittest.TestCase):
    def test_scope_merge_and_source_offsets(self):
        data = retrieval_data()
        before = copy.deepcopy(data)
        documents = build_documents(sales_data(data))
        self.assertEqual([d["call_id"] for d in documents], ["1", "2", "3"])
        self.assertEqual([p["record_id"] for p in documents[0]["parts"] if p["source"] == "asr"], ["12", "900", "11"])
        self.assertIn("AI总结", documents[0]["text"])
        self.assertEqual(documents[0]["metadata"]["fields"]["detail:1:客户情绪"], ["未提及"])
        self.assertEqual(before, data)
        budget = InputBudget({})
        documents[0]["parts"][0]["text"] *= 100
        chunks = chunk_documents(documents, budget, max_tokens=80)
        self.assertTrue(all(budget.count(c["text"]) <= 80 for c in chunks))
        parts = [c for c in chunks if c["call_id"] == "1" and c["source"] == "analysis_text"]
        self.assertEqual("".join(c["text"] for c in parts), documents[0]["parts"][0]["text"])
        self.assertTrue(any(c["ref"].startswith("A/") for c in chunks))
        self.assertTrue(any(c["ref"].startswith("D/") for c in chunks))

    def test_statistics_missing_multivalue_and_zero(self):
        documents = build_documents(sales_data(retrieval_data()))
        documents[0]["metadata"]["fields"]["tag:关注点"] = ["价格", "配置"]
        catalog, charts, groups = build_statistics(documents, {})
        self.assertEqual(catalog["M/chapter/corpus_calls"]["value"], 3)
        self.assertEqual(catalog["M/chapter/asr_calls"]["value"], 1)
        self.assertEqual(catalog["M/chapter/duration_median"]["value"], 45)
        duration = charts["growth"][0]
        self.assertEqual(sum(catalog[r["ref"]]["value"] for r in duration["rows"]), 3)
        self.assertTrue(any(catalog[r["ref"]]["value"] == 0 for r in duration["rows"]))
        missing = [g for g in groups["lead_quality"] if g["field"] == "tag:营销意向" and g["value"] == "缺失或空白"]
        self.assertEqual(missing[0]["call_ids"], ["3"])

    def test_config_required_and_vector_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(ValueError, "EMBEDDING"):
                OpenAIEmbedding(Path(tmp) / "missing")
        for vectors, count in (([], 1), ([[0, 0]], 1), ([[float("nan")]], 1), ([[1], [1, 2]], 2)):
            with self.assertRaises(ValueError):
                validate_vectors(vectors, count)


class IndexTest(unittest.IsolatedAsyncioTestCase):
    async def test_actual_agent_tools_and_embedding_adapter_without_network(self):
        from apps.auto_weekly.agents.client import AnalysisClient
        from apps.auto_weekly.agents.call_retrieval import register_text
        from agentscope.model import ChatResponse
        from agentscope.message import ToolCallBlock
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            env = root / ".env"
            env.write_text("OPENAI_API_KEY=offline\nEMBEDDING_API_KEY=offline-embedding\nEMBEDDING_BASE_URL=https://embedding.invalid/v1\nEMBEDDING_MODEL=test\nEMBEDDING_DIMENSIONS=2\n")
            adapter = OpenAIEmbedding(env)
            try:
                adapter.client.embeddings.create = AsyncMock(return_value=SimpleNamespace(data=[SimpleNamespace(index=1, embedding=[2.0,1.0]), SimpleNamespace(index=0, embedding=[1.0,2.0])]))
                self.assertEqual(await adapter.embed(["甲", "乙"]), [[1.0,2.0],[2.0,1.0]])
                self.assertEqual(adapter.client.embeddings.create.call_args.kwargs["dimensions"], 2)
                self.assertNotIn("api_key", adapter.identity)
                adapter.client.embeddings.create.return_value = SimpleNamespace(data=[SimpleNamespace(index=1, embedding=[1.0,2.0])])
                with self.assertRaisesRegex(ValueError, "索引"):
                    await adapter.embed(["甲"])
            finally:
                await adapter.close()
            with patch.dict('os.environ', {}, clear=True):
                client = AnalysisClient(env)
            index = None
            try:
                documents = build_documents(sales_data(retrieval_data()))
                chunks = chunk_documents(documents, client.input_budget)
                index = CallIndex(root / 'index', documents, chunks, OfflineEmbedding(), TaskBudget(60))
                await index.build()
                catalog = {"M/all_calls": dict(kind="metric", value=3)}
                register_text(chunks, catalog, {})
                tools = EvidenceTools(catalog, {}, client.input_budget)
                tools.conversations = ConversationTools(index, tools)
                await client.configure_evidence_tools(tools)
                self.assertNotIn('asr', client.agents)
                client.model.count_tokens = AsyncMock(return_value=50)
                raw = dict(overview=[dict(text='已取得相关资料。', evidence_refs=[chunks[0]['ref']])], findings=[], recommendations=[], limitations=[])
                client.model._call_api = AsyncMock(side_effect=[ChatResponse(content=[ToolCallBlock(id='lookup', name='get_conversation', input=json.dumps({'call_id':'1'}))], is_last=True), ChatResponse(content=[ToolCallBlock(id='finish', name='GenerateStructuredOutput', input=json.dumps(raw))], is_last=True)])
                request = client.prepare_report_request('report', {'section':'speech','payload_version':4,'evidence_refs':[]}, ReportAnalysis)
                output = await client.analyze_request(request)
                report_output(output)
                self.assertIn(chunks[0]['ref'], tools.seen)
            finally:
                if index:
                    await index.close()
                await client.close()

    async def test_persistence_filter_context_and_invalidation(self):
        from apps.auto_weekly.agents.call_retrieval import register_text
        with tempfile.TemporaryDirectory() as tmp:
            documents = build_documents(sales_data(retrieval_data()))
            token_budget = InputBudget({})
            chunks = chunk_documents(documents, token_budget)
            embedding = OfflineEmbedding()
            index = CallIndex(tmp, documents, chunks, embedding, TaskBudget(60))
            try:
                await index.build()
                self.assertFalse(index.reused)
                self.assertEqual({h["call_id"] for h in await index.search("价格", ["2"])}, {"2"})
                self.assertEqual(await index.search("价格", []), [])
                catalog = {}
                register_text(chunks, catalog, {})
                tools = EvidenceTools(catalog, {}, token_budget)
                retrieval = ConversationTools(index, tools)
                result = await retrieval.search_conversations("安排", field="tag:营销意向", value="缺失或空白")
                self.assertEqual({m["call_id"] for m in result["matches"]}, {"3"})
                self.assertTrue(tools.seen)
                self.assertTrue(retrieval.get_conversation("1")["evidence_sets"])
                self.assertEqual(retrieval.get_conversation("4")["not_found"], ["4"])
            finally:
                await index.close()
            replacement = OfflineEmbedding()
            reopened = CallIndex(tmp, documents, chunks, replacement, TaskBudget(60))
            try:
                await reopened.build()
                self.assertTrue(reopened.reused)
                self.assertFalse(replacement.requests)
            finally:
                await reopened.close()
            changed = copy.deepcopy(documents)
            changed[0]["text"] += "版本变化"
            self.assertNotEqual(CallIndex(tmp, changed, chunks, OfflineEmbedding(), TaskBudget(60)).fingerprint, index.fingerprint)
            model = OfflineEmbedding()
            model.identity["model"] = "different"
            self.assertNotEqual(CallIndex(tmp, documents, chunks, model, TaskBudget(60)).fingerprint, index.fingerprint)

    async def test_incomplete_index_rebuilt(self):
        with tempfile.TemporaryDirectory() as tmp:
            documents = build_documents(sales_data(retrieval_data()))
            chunks = chunk_documents(documents, InputBudget({}))
            index = CallIndex(tmp, documents, chunks, OfflineEmbedding(), TaskBudget(60))
            index.embedding.embed = AsyncMock(side_effect=RuntimeError("测试中断"))
            try:
                with self.assertRaises(RuntimeError):
                    await index.build()
            finally:
                await index.close()
            rebuilt = CallIndex(tmp, documents, chunks, OfflineEmbedding(), TaskBudget(60))
            try:
                await rebuilt.build()
                self.assertFalse(rebuilt.reused)
            finally:
                await rebuilt.close()


class WorkflowTest(unittest.IsolatedAsyncioTestCase):
    async def run_fixture(self, root, client=None, **kwargs):
        return await run_report(root, "fixture", MAPPING, root / "unused", client_factory=lambda _: client or RetrievalClient(), embedding_factory=OfflineEmbedding, **kwargs)

    async def test_default_workflow_order_outputs_and_immutable_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            snapshot = write_fixture(root, retrieval_data())
            before = {p.name: p.read_bytes() for p in snapshot.iterdir()}
            client = RetrievalClient()
            directory, status = await self.run_fixture(root, client)
            self.assertEqual(status, "partial")  # 默认业务 mapping 尚未确认。
            result = json.loads((directory / "analysis.json").read_text())
            self.assertEqual(result["meta"]["workflow"], "retrieval")
            self.assertEqual(result["metrics"]["all_calls"], 3)
            self.assertEqual(result["meta"]["database_query_count"], 0)
            self.assertEqual(list(result["report_sections"]), list(CHAPTERS))
            self.assertEqual([p["section"] for _, p in client.calls][-2:], ["actions", "summary"])
            self.assertTrue(client.closed)
            html = (directory / "report.html").read_text()
            md = (directory / "report.md").read_text()
            self.assertIn("<svg", html)
            self.assertIn("通话时长分布", html)
            self.assertIn("通话时长分布", md)
            self.assertIn("已有分析文本（非客户原话）", html)
            self.assertIn("本次销售通话数为 3", html)
            self.assertIn("本次销售通话数为 3", md)
            self.assertNotIn("ASR核对未完整覆盖", str(result["diagnostics"]))
            self.assertFalse((directory / "asr_attempts").exists())
            self.assertEqual(before, {p.name: p.read_bytes() for p in snapshot.iterdir()})
            self.assertTrue((directory / "work_ledger.json").exists())

    async def test_chapter_failure_preserves_other_results(self):
        class Broken(RetrievalClient):
            async def analyze(self, kind, payload, schema):
                if payload["section"] == "speech":
                    raise ValueError("测试章节失败")
                return await super().analyze(kind, payload, schema)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_fixture(root, retrieval_data())
            directory, status = await self.run_fixture(root, Broken())
            result = json.loads((directory / "analysis.json").read_text())
            self.assertEqual(status, "partial")
            self.assertEqual(result["failed_sections"], ["speech"])
            self.assertIn("growth", result["report_sections"])
            self.assertIsNotNone(result["report"])

    async def test_bad_reference_retried_and_final_failure_still_shows_chapters(self):
        class RetryClient(RetrievalClient):
            retried = False
            async def analyze(self, kind, payload, schema):
                raw = await super().analyze(kind, payload, schema)
                if payload["section"] == "lead_quality" and not self.retried:
                    self.retried = True
                    raw["findings"][0]["evidence_refs"] = ["D/not-delivered"]
                return raw
        class FinalFailure(RetrievalClient):
            async def analyze(self, kind, payload, schema):
                if payload["section"] == "summary":
                    raise ValueError("测试最终汇总失败")
                return await super().analyze(kind, payload, schema)
        for client in (RetryClient(), FinalFailure()):
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                write_fixture(root, retrieval_data())
                directory, status = await self.run_fixture(root, client)
                result = json.loads((directory / "analysis.json").read_text())
                if isinstance(client, RetryClient):
                    self.assertFalse(any(p.get("validation_feedback") for _, p in client.calls))
                    self.assertEqual(result['meta']['report_validation'], 'disabled')
                    self.assertEqual(result['report_sections']['lead_quality']['findings'][0]['evidence_refs'], ['D/not-delivered'])
                    self.assertIn('引用未找到：D/not-delivered', (directory / 'report.html').read_text())
                    self.assertNotIn("lead_quality", result.get("failed_sections", []))
                    self.assertIsNotNone(result["report"])
                else:
                    self.assertEqual(status, "failed")
                    self.assertIsNone(result["report"])
                    self.assertEqual(len(result["report_sections"]), 5)
                    self.assertIn('id="lead_quality"', (directory / "report.html").read_text())

    async def test_missing_embedding_config_is_explicit_and_secret_safe(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_fixture(root, retrieval_data())
            env = root / ".env"
            env.write_text("OPENAI_API_KEY=TEST-SECRET-CHAT\nEMBEDDING_API_KEY=TEST-SECRET-EMBED\n")
            directory, status = await run_report(root, "fixture", MAPPING, env, client_factory=lambda _: RetrievalClient())
            self.assertEqual(status, "failed")
            result = json.loads((directory / "analysis.json").read_text())
            self.assertEqual(result["errors"][0]["code"], "EMBEDDING_CONFIG_INVALID")
            for path in directory.rglob("*"):
                if path.is_file():
                    self.assertNotIn("TEST-SECRET", path.read_text())

    async def test_hierarchical_summary_processes_all_nodes_under_budget(self):
        client = RetrievalClient()
        client.input_budget.limit = 6500
        evidence = {"M/all_calls": dict(kind="metric", value=3, group="basic")}
        tools = EvidenceTools(evidence, {}, client.input_budget)
        nodes = {}
        for i in range(8):
            nodes[f"chapter_{i}"] = dict(overview=[dict(text="场景解释与案例边界" * 350, evidence_refs=["M/all_calls"])], findings=[], recommendations=[], limitations=[])
        with tempfile.TemporaryDirectory() as tmp:
            run = SimpleNamespace(meta={"scope": {}, "report_attempts": 0}, result={"limitations": []}, evidence=evidence, directory=Path(tmp), checkpoint=lambda: None)
            output = await synthesize(run, client, TaskBudget(60), tools, "actions", nodes, "budget")
            self.assertTrue(output["overview"])
            observed = {key for _, payload in client.calls for key in payload["completed_sections"] if key.startswith("chapter_")}
            self.assertEqual(observed, set(nodes))
            self.assertGreater(len(client.calls), 1)

    async def test_no_sales_or_no_text_fails_without_fake_data(self):
        for mode in ("no_sales", "no_text"):
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                data = retrieval_data()
                if mode == "no_sales":
                    for row in data["calls"]:
                        row["call_category"] = "internal"
                else:
                    data["details"], data["asr_segments"] = [], []
                write_fixture(root, data)
                _, status = await self.run_fixture(root)
                self.assertEqual(status, "failed")

    async def test_budget_batches_and_unseen_refs(self):
        client = RetrievalClient()
        class Run:
            meta = {"scope": {}}
            result = {"limitations": []}
            evidence = {"M/all_calls": dict(kind="metric", value=3)}
        run = Run()
        for i in range(30):
            run.evidence[f"D/{i}"] = dict(kind="analysis_text", quote="长文本用于预算检查" * 300)
        packs = pack_evidence(run, client, "speech", list(run.evidence))
        self.assertGreater(len(packs), 1)
        self.assertEqual({r for pack in packs for r in pack}, set(run.evidence))
        raw = dict(overview=[dict(text="未经交付的引用。", evidence_refs=["D/missing"])], findings=[], recommendations=[], limitations=[])
        self.assertEqual(report_output(raw), raw)
        run.evidence['M/percent'] = dict(kind='metric', value=50, unit='%')
        raw['overview'] = [dict(text='字段占比为 {{M/percent}}%。', evidence_refs=['M/percent'])]
        self.assertEqual(report_output(raw), raw)
        raw['overview'] = [dict(text='数量为 {{M/all_calls}}%。', evidence_refs=['M/all_calls'])]
        self.assertEqual(report_output(raw), raw)
        raw['overview'] = [dict(text='极氪001、蔚来ET5、小米SU7，预算30万，不足20秒。', evidence_refs=[])]
        self.assertEqual(report_output(raw), raw)
        self.assertEqual(report_output({'findings': ['保留没有引用的文字']})['findings'][0]['text'], '保留没有引用的文字')
