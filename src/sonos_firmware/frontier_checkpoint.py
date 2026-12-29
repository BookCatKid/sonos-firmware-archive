"""Lossless compact checkpoints for the public discovery graph."""
from copy import deepcopy
import json

from .archive_index import exact_checkpoint
from .storage import atomic_json


def _map_observations(graph, url, metadata):
    for field in ('manifests', 'documents', 'failures'):
        if field in graph:
            graph[field] = [
                {key: url(value) if key in ('url', 'request_url', 'advertised_by')
                 else metadata(value) if key == 'metadata' else value
                 for key, value in row.items()}
                for row in graph[field]
            ]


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
    if 'manifest_cooldowns' in state:
        state['manifest_cooldowns'] = {until: [urls[index] for index in indices]
                                       for until, indices in state['manifest_cooldowns'].items()}
    if 'edges' in graph:
        graph['edges'] = [{'url': urls[url], 'parent': urls[parent], 'reason': reason}
                          for url, parent, reason in graph['edges']]
    metadata = graph.pop('observation_metadata', [])
    _map_observations(graph, lambda value: urls[value] if type(value) is int else value,
                      lambda value: deepcopy(metadata[value]) if metadata and type(value) is int else value)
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
        # Redirects can share the same parsed manifest metadata without sharing
        # the request URL, snapshot, or provenance of the observation.
        metadata = {}

        def metadata_ref(value):
            if not isinstance(value, dict):
                return value
            key = json.dumps(value, sort_keys=True, separators=(',', ':'))
            return metadata.setdefault(key, (len(metadata), value))[0]

        _map_observations(graph, lambda value: ref(value) if isinstance(value, str) else value,
                          metadata_ref)
        if metadata:
            graph['observation_metadata'] = [value for _, value in metadata.values()]
    for record in records:
        for field in ('roots', 'pending_manifest_urls'):
            if field in record:
                record[field] = list(dict.fromkeys(ref(url) for url in record[field]))
    if 'manifest_cooldowns' in checkpoint:
        checkpoint['manifest_cooldowns'] = {until: [ref(url) for url in group]
                                            for until, group in checkpoint['manifest_cooldowns'].items()}
    if urls or 'observation_metadata' in checkpoint.get('graph', {}):
        checkpoint['url_table'] = list(urls)
    return checkpoint


def write_frontier(path, state):
    atomic_json(path, pack_frontier(state), indent=None)
