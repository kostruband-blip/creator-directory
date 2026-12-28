import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest
from urllib.request import Request

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from research.publication_reporting import publication_summary


class ReportingTests(unittest.TestCase):
    def test_legacy_auto_dataset_and_deployment_are_not_final_approval(self):
        result=publication_summary([{"slug":"legacy","runId":"old","readyForPublication":True,
                                    "vercel_deploy_status":"READY","production_verified":True}])
        self.assertEqual(result["approved_count"],0)
        self.assertEqual(result["auto_approved_count"],0)
        self.assertEqual(result["historical_auto_candidate_count"],1)
        self.assertFalse(result["deployment_means_publication_approval"])

    def test_malformed_status_never_approves(self):
        for value in (None,[],"approved",{"publicationGate":"approved"}):
            self.assertEqual(publication_summary([{"slug":"item","publicationStatus":value}])["approved_count"],0)

    def test_saved_transport_refuses_missing_or_corrupt_body_not_fabricated_success(self):
        path=Path(__file__).resolve().parents[1]/"scripts/recheck-saved-snapshot.py"
        spec=importlib.util.spec_from_file_location("saved_recheck",path)
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        with tempfile.TemporaryDirectory() as tmp:
            transport=module.SavedTransport([],Path(tmp),"20261228T140000Z")
            with self.assertRaises(module.MissingSavedResponse):transport.open(Request("https://example.org"))
            data=b"actual saved bytes"
            (Path(tmp)/"response.body").write_bytes(data)
            transport.index=[{"requested_url":"https://example.org","file":"response.body","bytes":len(data),
                              "sha256":"wrong","status":200,"ts":"20261228T130000Z"}]
            with self.assertRaises(module.MissingSavedResponse):transport.open(Request("https://example.org"))
            self.assertEqual(transport.used,[])

    def test_maintainer_never_injects_unsupported_peer_alternatives(self):
        path=Path(__file__).resolve().parents[1]/"scripts/batch_maintainer.py"
        spec=importlib.util.spec_from_file_location("maintainer",path)
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        items=[{"slug":"one","name":"One","facts":[]},{"slug":"two","name":"Two","facts":[]}]
        self.assertEqual(module.fill_alternatives(items),0)
        self.assertTrue(all(not i["facts"] for i in items))
        result=module.build_summary({"items":items},0)
        self.assertEqual(result["approvedCount"],0)
        self.assertEqual(result["autoApprovedCount"],0)



if __name__=="__main__":unittest.main()
