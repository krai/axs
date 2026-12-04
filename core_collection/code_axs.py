"""axs04: the code of core_collection, inherited by every collection.

A collection is an Entry with _contained_entries in its own data: a list of the keys of the Entries it contains, in search order,
each relative to its own key or absolute (for the filesystem storage backend, paths, where ~ means the home directory).
An Entry's name comes from its key (its directory's name). Collections name core_collection as a parent to get this code.
The leading underscore keeps contents from being inherited: a collection's descendants do not appear to contain its Entries.
The kernel Entry is the root collection: its contents are the places where everything else is found.
"""

from param_source import is_expression


def walk(__entry__):
    """Yield the collection itself, then the Entries it contains, in order, walking into contained collections depth-first.
        Contained collections are recognised by _contained_entries in their own data, and walked by this very function,
        without calling any action on them or looking anything up in them. Each Entry is found through the storage backend of the contents,
        so it is the cached one: the collection's own, unless its contents are computed and it gives contents_storage_backend
        (a MongoDB collection stores its documents itself);
        a listed Entry whose key holds nothing yet is yielded empty. The contents are looked up through the call,
        so a call can search a different list: byname foo --_contained_entries,=core_collection

        Usage examples:
            axs core_collection , walk
    """
    collection      = __entry__.real_entry()
    yield collection        # before anything is looked up in it: finding its parents by name may walk back to it
    if contents_are_listed(collection):     # read from its own data only: a lookup here could need its parents, whose names walk to it again
        storage_backend = collection.storage_backend()
    else:                                   # computed contents (say, a MongoDB collection's documents) may be stored elsewhere
        storage_backend = __entry__.get('contents_storage_backend') or collection.storage_backend()

    for relative_key in __entry__['_contained_entries']:
        contained_entry = storage_backend.call('bykey', [ storage_backend.call('resolve_key', [collection.storage_key(), relative_key]) ])
        contained_entry.set_containing_collection(collection)
        if '_contained_entries' in contained_entry.own_data():
            yield from walk(contained_entry)         # a plain function call: the contained collection's own data is all it needs
        else:
            yield contained_entry


def byname(entry_name: str, __entry__):
    """Return the first Entry named entry_name found by walk(), or None if there is none.
        walk() is called as an action, so that an Entry inheriting this code could redefine it.

        Usage examples:
            axs byname baz , get greeting                                            # => hello from baz
            axs byname no_such_entry                                                 # => None
    """
    for candidate_entry in __entry__.call('walk'):
        if candidate_entry.get_name()==entry_name:
            return candidate_entry
    return None


def contents_are_listed(collection):
    """Return whether the collection lists its contents in its own data, rather than computing them with an expression.
    """
    return not is_expression( collection.own_data().get('_contained_entries') )


def contains(entry_key, __real_entry__):
    """Return the element of _contained_entries that refers to the same key as entry_key (relative or absolute), or None.
    """
    storage_backend = __real_entry__.storage_backend()
    canonical       = lambda key: storage_backend.call('canonical_key', [ storage_backend.call('resolve_key', [__real_entry__.storage_key(), key]) ])
    target          = canonical(entry_key)
    return next( (listed for listed in __real_entry__.own_data().get('_contained_entries', []) if canonical(listed)==target), None )


def add_contained(entry_key, __real_entry__):
    """Add entry_key (relative to the collection, or absolute) to the end of _contained_entries, unless it is already listed,
        and save the collection. Contents that are computed (say, a MongoDB collection's documents) are left alone. Returns the collection.
    """
    if contents_are_listed(__real_entry__) and contains(entry_key, __real_entry__) is None:
        __real_entry__.plant('_contained_entries+', [ entry_key ]).save()
    return __real_entry__


def remove_contained(entry_key, __real_entry__):
    """Remove the element of _contained_entries that refers to the same key as entry_key, if any, and save the collection.
        Nothing on disk is removed but the listing. Returns the collection.
    """
    listed = contains(entry_key, __real_entry__) if contents_are_listed(__real_entry__) else None
    if listed is not None:
        __real_entry__['_contained_entries'] = [ key for key in __real_entry__.own_data()['_contained_entries'] if key!=listed ]
        __real_entry__.save()
    return __real_entry__
