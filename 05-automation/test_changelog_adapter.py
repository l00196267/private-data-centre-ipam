"""
Offline regression tests for the change-log adapter in stage18c_engine (Stage 18F, observed NetBox 4.7.1 SerializerNotFound
condition on core/object-changes pages containing internal port-mapping records). No NetBox access: E.req is replaced by a
fake server that serializes a page only if no row of it is an internal mapping record - like the observed behaviour.

  1 count succeeds although some records cannot be serialized; the total INCLUDES those records
  2 delete count stays available
  3 detailed query excludes the problematic internal types only, by dynamically resolved ids (no universal constants)
  4 an unbounded detailed query is refused
  5 fail-closed: a failing count endpoint raises (never substitutes 0) and aborts invariant collection
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import stage18c_engine as E  # noqa: E402


class Resp:
    def __init__(self, status, body):
        self.status_code, self._b = status, body

    def json(self):
        return self._b

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


class FakeNetBox:
    """Change log of 10 records; ids 8 and 9 are internal port-mapping rows (ContentType ids chosen arbitrarily per instance)."""

    def __init__(self, ct_portmapping, ct_tplmapping, fail_count=False):
        self.ct = {("dcim", "portmapping"): ct_portmapping, ("dcim", "porttemplatemapping"): ct_tplmapping, ("dcim", "device"): 7}
        self.fail_count = fail_count
        self.rows = [{"id": i, "action": "delete" if i in (2, 3) else "create", "ct": 7, "time": f"t{i:02d}"} for i in range(1, 8)]
        self.rows += [{"id": 8, "action": "create", "ct": ct_tplmapping, "time": "t08"},
                      {"id": 9, "action": "create", "ct": ct_portmapping, "time": "t09"},
                      {"id": 10, "action": "create", "ct": 7, "time": "t10"}]

    def __call__(self, method, path, payload=None, params=None):
        assert method == "GET"
        p = dict(params or {})
        if path == "core/object-types/":
            ids = [{"app_label": a, "model": m, "id": i} for (a, m), i in self.ct.items() if a == p["app_label"] and m == p["model"]]
            return Resp(200, {"results": ids})
        if self.fail_count:
            return Resp(503, {})
        rows = self.rows
        if "action" in p:
            rows = [r for r in rows if r["action"] == p["action"]]
        if "time_after" in p:
            rows = [r for r in rows if r["time"] >= p["time_after"]]
        excl = p.get("changed_object_type_id__n") or []
        excl = excl if isinstance(excl, list) else [excl]
        rows = [r for r in rows if r["ct"] not in excl]
        rows = sorted(rows, key=lambda r: r["id"], reverse=p.get("ordering") != "id")
        page = rows[: int(p.get("limit", 50))]
        if any(r["ct"] in (self.ct[("dcim", "portmapping")], self.ct[("dcim", "porttemplatemapping")]) for r in page):
            return Resp(500, {"error": "Could not determine serializer for dcim.PortTemplateMapping"})
        return Resp(200, {"count": len(rows), "next": None, "results": page})


def with_fake(fake):
    E.req = fake
    return fake


def test_1_count_includes_unserializable_records():
    with_fake(FakeNetBox(49, 69))
    assert E.object_change_count() == 10              # rows 8/9 counted although they cannot be serialized
    assert E.count("core/object-changes/") == 10      # generic count() routes to the adapter


def test_2_delete_count_available():
    with_fake(FakeNetBox(49, 69))
    assert E.object_change_count(action="delete") == 2


def test_3_detail_excludes_only_internal_types_dynamic_ids():
    for a, b in ((49, 69), (101, 202)):                # different ids per instance: nothing is hard-coded
        with_fake(FakeNetBox(a, b))
        recs, scope = E.bounded_object_changes(time_after="t05")
        assert [r["id"] for r in recs] == [5, 6, 7, 10]
        assert scope["change_log_serializer_exclusions_for_detail_only"] == {"dcim.portmapping": a, "dcim.porttemplatemapping": b}
        assert scope["records_in_scope_total_count"] == 6 and scope["excluded_from_detail_count"] == 2


def test_4_unbounded_detail_refused():
    with_fake(FakeNetBox(49, 69))
    try:
        E.bounded_object_changes()
    except ValueError:
        return
    raise AssertionError("unbounded detailed change query was not refused")


def test_5_fail_closed():
    with_fake(FakeNetBox(49, 69, fail_count=True))
    for fn in (lambda: E.object_change_count(), lambda: E.object_change_count(action="delete")):
        try:
            v = fn()
        except RuntimeError:
            continue
        raise AssertionError(f"count endpoint failure returned {v} instead of raising")


if __name__ == "__main__":
    real = E.req
    try:
        for t in (test_1_count_includes_unserializable_records, test_2_delete_count_available,
                  test_3_detail_excludes_only_internal_types_dynamic_ids, test_4_unbounded_detail_refused, test_5_fail_closed):
            t()
            print("PASS", t.__name__)
    finally:
        E.req = real
    print("ALL CHANGE-LOG ADAPTER TESTS PASS")
