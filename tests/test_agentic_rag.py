import unittest

from rag.gateway.agentic import AgenticRetriever


class FakeRetriever:
    def __init__(self):
        self.calls = []

    def retrieve(self, query, role, scenario_id, top_k):
        self.calls.append(query)
        if len(self.calls) == 1:
            return {"status": "no_evidence", "items": [], "retrieval_mode": "bm25_fallback",
                    "warnings": ["empty"]}
        return {"status": "ok", "items": [{"chunk_id": "chunk_demo", "score": 0.8,
                    "text": "tracking_rmse_rad public observation metric definition"}],
                "retrieval_mode": "hybrid_dense_bge_m3_bm25", "embedding_status": "ready", "warnings": []}


class AgenticRagTests(unittest.TestCase):
    def test_rewrites_and_retries_underlying_hybrid_retriever(self):
        fake = FakeRetriever()
        result = AgenticRetriever(fake).retrieve("舵面指标", "diagnoser", None, 4, max_attempts=2)
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["retrieval_mode"], "agentic_hybrid_dense_bge_m3_bm25")
        self.assertEqual(len(fake.calls), 2)
        self.assertGreaterEqual(len(result["agentic"]["trace"]), 4)
        self.assertNotIn("base_result", result)


if __name__ == "__main__":
    unittest.main()
