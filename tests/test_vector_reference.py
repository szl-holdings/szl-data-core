"""Original fictional reference controls; works with python -O."""
import unittest
from vector_reference import search_reference

SCOPE = dict(tenant="fiction-a",vertical="research",purpose="research",
             source_revision="r1",embedding_revision="e1")
def row(id="a", **kw):
    return dict(SCOPE, id=id, state="VERIFIED", rights=True, kind="organization",
                expires_at=10, vector=[1,0], content_sha256="1"*64,
                receipt_sha256="2"*64) | kw

class TestReference(unittest.TestCase):
    def run_ref(self, rows, q=(1,0), scope=SCOPE, **kw):
        return search_reference(rows, q, scope, now=5, **kw)
    def test_exact(self):
        x=self.run_ref([row("b",vector=[0,1]),row("a")])
        self.assertEqual([r["id"] for r in x["results"]],["a","b"])
        self.assertEqual(x["authority"],"NONE")
        self.assertEqual(x["production_admission"],"NOT_EVALUATED")
    def test_filters(self):
        for change in (dict(tenant="fiction-b"),dict(vertical="other"),dict(purpose="other"),
                       dict(source_revision="old"),dict(embedding_revision="old"),
                       dict(state="UNKNOWN"),dict(rights=False),dict(expires_at=5),
                       dict(kind="person"),dict(content_sha256="bad"),
                       dict(receipt_sha256="bad"),dict(vector=[float("nan"),0]),
                       dict(vector=[0,0]),dict(vector=[True,1]),dict(vector=[1,2,3]),
                       dict(expires_at=True)):
            with self.subTest(change=change):
                x=self.run_ref([row("bad",**change),row("a")])
                self.assertEqual([r["id"] for r in x["results"]],["a"])
                self.assertEqual(x["refused_count"],1)
    def test_queries(self):
        for q in ([0,0],[float("inf"),0],[],[True,0]):
            self.assertEqual(self.run_ref([row()],q)["state"],"INVALID")
        self.assertEqual(self.run_ref([row()],scope={})["state"],"INVALID")
        self.assertEqual(self.run_ref([row()],k=True)["state"],"INVALID")
    def test_duplicate(self):
        self.assertEqual(self.run_ref([row(),row()])["state"],"INVALID")
    def test_order(self):
        a,b=row("a"),row("b")
        self.assertEqual(self.run_ref([a,b]),self.run_ref([b,a]))
    def test_empty(self):
        x=self.run_ref([])
        self.assertEqual(x["state"],"EVALUATED_OFFLINE")
        self.assertEqual(x["results"],[])
    def test_extreme(self):
        x=self.run_ref([row(vector=[1e308,1e308])],q=[1e308,1e308])
        self.assertAlmostEqual(x["results"][0]["similarity"],1)
    def test_bad_record(self):
        self.assertEqual(self.run_ref([{},None])["refused_count"],2)
    def test_limit(self):
        self.assertEqual(len(self.run_ref([row("a"),row("b")],k=1)["results"]),1)

if __name__ == "__main__":
    unittest.main()
