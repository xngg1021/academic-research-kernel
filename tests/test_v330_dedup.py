import pytest

from academic_research_kernel import mcp_server as mcp


@pytest.mark.parametrize(('cycle', 'undeclared', 'status', 'detail'), [
    (True, False, 'cycle_detected', "Cycle detected in lineage closure of 'target'"),
    (True, True, 'cycle_detected', "Cycle detected in lineage closure of 'target'"),
    (False, True, 'broken_chain', "edge[0] references undeclared node ('target' -> 'parent')"),
])
def test_inline_lineage_failure_response(cycle, undeclared, status, detail):
    entities = {'target': {}}
    if not undeclared:
        entities['parent'] = {}
    edges = [{'child_id': 'target', 'parent_id': 'parent'}]
    if cycle:
        edges.append({'child_id': 'parent', 'parent_id': 'target'})
    result = mcp.handle_tool_call('research_lineage_trace', {
        'lineage_graph': {'entities': entities, 'edges': edges},
        'target_entity_id': 'target',
    })
    assert result == {
        'artifact_id': 'target', 'target_id': 'target', 'ancestors': ['parent'],
        'root_ancestors': [], 'chain_length': 0, 'verification_status': status,
        'topology_status': status, 'content_verification': 'unchecked', 'error_detail': detail,
    }
