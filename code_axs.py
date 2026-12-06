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


from param_source import Inert     # the data of a new Entry is stored, not computed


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
