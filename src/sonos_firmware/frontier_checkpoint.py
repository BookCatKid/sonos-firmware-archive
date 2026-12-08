"""Lossless compact checkpoints for the public discovery graph."""
import json

from .archive_index import exact_checkpoint
from .storage import atomic_json


def read_frontier(path):
    """Read both plain historical checkpoints and compact checkpoints."""
    state = json.loads(path.read_text()) if path.exists() else {}
    if 'url_table' not in state:
        return state
    urls = state.pop('url_table')
    graph = state.get('graph', {})
    for record in (state, graph):
        for field in ('roots', 'pending_manifest_urls'):
            if field in record:
                record[field] = [urls[index] for index in record[field]]
    if 'edges' in graph:
        graph['edges'] = [{'url': urls[url], 'parent': urls[parent], 'reason': reason}
                          for url, parent, reason in graph['edges']]
    return state


def pack_frontier(state):
    """Store each URL and provenance edge once, without changing traversal order."""
    urls = {}

    def ref(url):
        return urls.setdefault(url, len(urls))

    checkpoint = dict(state)
    if 'wayback_exact' in state.get('archive_index', {}):
        archive = checkpoint['archive_index'] = dict(state['archive_index'])
        archive['wayback_exact'] = exact_checkpoint(archive['wayback_exact'])
    records = [checkpoint]
    if 'graph' in state:
        graph = checkpoint['graph'] = dict(state['graph'])
        records.append(graph)
        if 'directories' in graph:
            graph['directories'] = list({(row['version'], row['directory']): row
                                         for row in graph['directories']}.values())
        if 'edges' in graph:
            graph['edges'] = list(dict.fromkeys(
                (ref(edge['url']), ref(edge['parent']), edge['reason'])
                for edge in graph['edges']
            ))
    for record in records:
        for field in ('roots', 'pending_manifest_urls'):
            if field in record:
                record[field] = list(dict.fromkeys(ref(url) for url in record[field]))
    if urls:
        checkpoint['url_table'] = list(urls)
    return checkpoint


def write_frontier(path, state):
    atomic_json(path, pack_frontier(state), indent=None)
