"""axs04: the code of the kernel Entry, the starting point for finding everything else.

The kernel Entry is the root collection: its _contained_entries list the places where everything else is found, in search order
(work_collection, the storage backends, core_collection), and it inherits walk() and byname() from core_collection, its first parent.
Its second parent, git_repo, makes it the Entry of the axs checkout as a git repository: axs get current_branch, axs run +pull.
Both are found by key (see _parent_keys and stored_entry.kernel()).
A collection's parents must be found earlier in the walk than the collection itself, since finding them by name walks again:
hence the storage backends, which collections stored elsewhere inherit from, come before core_collection.
The locations of the two collections are stated once, as core_collection_key and work_collection_key (relative keys are relative
to the kernel Entry), and used by the contents, by the actions core_collection() and work_collection(), and by the bootstrap.
"""


import hashlib
import json
import os
import platform
import socket
import time

from param_source import Inert     # the data of a new Entry is stored, not computed
from stored_entry import pickle_struct


def version(__version__) -> str:
    """Return the version of axs, kept in the kernel Entry's own data.

        Usage examples:
            axs version , count .                                                    # => 2
    """
    return __version__


def core_collection(core_collection_key, __real_entry__):
    """Return core_collection, found at core_collection_key (relative to the kernel Entry).

        Usage examples:
            axs core_collection , get_name                                           # => core_collection
    """
    storage_backend = __real_entry__.storage_backend()
    return storage_backend.call('bykey', [ storage_backend.call('resolve_key', [__real_entry__.storage_key(), core_collection_key]) ])


def work_collection(work_collection_key, __real_entry__):
    """Return the work collection, found at work_collection_key: by default the environment variable AXS_WORK_COLLECTION,
        or ~/work_collection without it (another one can be given: --work_collection_key=...). Being asked for explicitly,
        it is created if there is no data there yet, as an empty collection inheriting from core_collection; lookups by name never create it.
        Existing data is never overwritten: if it is not an axs04 collection (say, a work_collection of an earlier axs, whose contents
        are in contained_entries), ValueError is raised and the files are left as they are.

        Usage examples:
            axs get work_collection_key
    """
    storage_backend = __real_entry__.storage_backend()
    collection      = storage_backend.call('bykey', [ storage_backend.call('resolve_key', [__real_entry__.storage_key(), work_collection_key]) ])
    existing_data   = collection.own_data()
    if not existing_data:
        collection.set_own_data({ '_parent_names': [ 'core_collection' ], '_contained_entries': [] })
        collection.save()
    elif type(existing_data.get('_contained_entries'))!=list:
        raise ValueError(f"{collection.storage_key()} holds data that is not an axs04 collection (perhaps from an earlier axs): "
                         f"it is left untouched. Point AXS_WORK_COLLECTION (or --work_collection_key) at another directory.")
    return collection


def bypath(path: str, __real_entry__):
    """Return the one Entry object stored at the path, through the kernel Entry's own storage backend.

        Usage examples:
            axs bypath "$(axs core_collection , storage_key)/examples_collection/foo" , get greeting     # => hello from foo
    """
    return __real_entry__.storage_backend().call('bykey', [path])


def fresh_entry(entry_path: str = None, own_data: Inert = None, name: str = None, __real_entry__=None):
    """Return a new Entry that is not stored yet: with optional data, no code, and an optional path under which save() will store it.
        Without a name, an Entry with a path is named after it.

        Usage examples:
            axs fresh_entry ---own_data='{"x": 1}' , get x                           # => 1
    """
    entry_class     = type(__real_entry__)      # the kernel Entry is an Entry itself, so no import is needed
    return entry_class(name=name, own_data=own_data if own_data is not None else {}, own_functions=False,
                       storage_backend=None if entry_path is None else __real_entry__.storage_backend(), storage_key=entry_path)


def frozen_layer(layer: Inert, action_name, pos_params: Inert, result: Inert, lookups: Inert, steps: Inert, origin, started, finished, __real_entry__):
    """Return a new Entry, not stored yet, that keeps what a pipeline step did (see execute()'s ",=" marker): the layer its own
        parameters formed, frozen and detached from the Entry it ran on. Its data holds
            the request:    every parameter the step was given, read or not (but the names of its presets, _mix, go to _run_facts),
            the result:     under the name asked for (get's parameter), the action's name, or "result" for a py: action,
            values computed in the layer on the way, not already in the result,
            _reproduce:     an expression that makes the same call again: call_on() the same Entry by name (None for the kernel Entry),
                            with the step's positional parameters, presets and request as its named parameters, so that
                            --_reproduce.@.named_params.height=10 changes one of them; for an Entry that cannot be found by its name,
                            an expression that runs the pipeline up to this step again (from the kernel Entry, or from origin), and
            _run_facts:     the facts of the run: the names of the request it read, its presets, fingerprints of the Entries it consulted
                            (a hash of their data and code; for the kernel Entry also its git commit and whether the checkout was clean),
                            where, when and how long.
        An Entry is kept as the expression that loads it (see pickle_struct()), and any other value that JSON cannot hold as its repr().

        Usage examples:
            axs byname pyramid , get volume --height=9 --attempt=42 ,= dig _run_facts.read   # => ["height"]
            axs byname pyramid , get volume --height=9 ,= get _reproduce                     # => 18.0
    """
    def kept(value):
        value = pickle_struct(value)        # an Entry as the expression that loads it
        try:
            json.dumps(value)
            return value
        except (TypeError, ValueError):
            return repr(value)

    def fingerprint(entry):
        digest  = hashlib.sha1( json.dumps(kept(entry.own_data()), sort_keys=True).encode() )
        code_path = os.path.join(entry.storage_key(), 'code_axs.py') if type(entry.storage_key())==str else None
        if code_path and os.path.isfile(code_path):
            with open(code_path, 'rb') as code_file:
                digest.update( code_file.read() )
        return 'sha1:' + digest.hexdigest()[:12]

    request_layers = [ layer ]              # the step's own layer, and the layers of the presets it applied beneath it
    while request_layers[-1].parent_objects() and request_layers[-1].parent_objects()[0].is_override():
        request_layers.append( request_layers[-1].parent_objects()[0] )
    producer = layer.real_entry()

    read, consulted = [], { id(producer): producer }
    for _, param_name, (provider, _) in lookups:
        if any(provider is request_layer for request_layer in request_layers):
            if param_name not in read and param_name in layer.own_data():
                read.append(param_name)
        elif provider is not None and not provider.is_override() and provider.storage_key() is not None:
            consulted[ id(provider) ] = provider

    if action_name=='get' and pos_params:
        result_name = str(pos_params[0])
    else:
        result_name = action_name if action_name.isidentifier() else 'result'
    request = { name: value for name, value in layer.own_data().items() if name!='_mix' }
    presets = layer.own_data().get('_mix', [])
    data = { name: kept(value) for name, value in request.items() }
    for path, (value, _) in layer.computed_values.items():
        data.setdefault(path, kept(value))
    data[result_name] = kept(result)

    if producer is __real_entry__ or ( producer.get_name() and __real_entry__.call('byname', [producer.get_name()]) is producer ):
        data['_reproduce'] = [ '@', 'call_on', [ None if producer is __real_entry__ else producer.get_name(), action_name, list(pos_params) ]
                                               + ( [ presets ] if presets else [] ), request ]
    else:
        data['_reproduce'] = [ '@', 'execute', [[ [ 'kernel' ] ] + ( [ [ 'byname', origin ] ] if origin else [] ) + [ [ 'execute', [ steps ] ] ]] ]
    data['_run_facts'] = {
        'read':         read,
        'presets':      presets,
        'environment':  { entry.get_name(): fingerprint(entry) for entry in consulted.values() },
        'axs':          __real_entry__.call('axs_facts'),
        'host':         socket.gethostname(),
        'pid':          os.getpid(),
        'python':       platform.python_version(),
        'started':      time.strftime('%Y-%m-%dT%H:%M:%S', time.localtime(started)),
        'duration':     round(finished - started, 6),
    }
    return __real_entry__.call('fresh_entry', [], { 'own_data': data })


def axs_facts(__real_entry__):
    """Return what identifies this axs: its version, and, if the kernel Entry is a git checkout, its commit and whether it is clean.

        Usage examples:
            axs axs_facts , __contains__ commit                                      # => true
    """
    commit = __real_entry__.call('get', ['head_commit'])
    return { 'version':  __real_entry__.call('version'),
             'commit':   commit or None,
             'clean':    __real_entry__.call('run', [], { '_mix': [ 'is_clean', 'quiet' ] }) if commit else None }
