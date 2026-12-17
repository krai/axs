#!/usr/bin/env python3

"""axs04: an ActionSource that can be stored by a storage backend.

Running this file as a script runs the tests of its Python API.
"""

import importlib.util
import inspect
import json
import os
import sys
from types import SimpleNamespace

from action_source import ActionSource
from param_source import on_real_entry, Inert


NAMES_SEEN = []     # while a query walks from the kernel Entry: {name: the first Entry of that name}, which byname() would find too


class Entry(ActionSource):
    """An object of Entry class is an ActionSource that can be stored by a storage backend.

        A storage backend is an Entry with the actions canonical_key, load_data, save_data and remove, optionally load_functions,
        which inherits the generic lookup action bykey() from base_storage_backend. The filesystem storage backend is an Entry
        in the kernel Entry's directory, bootstrapped and then kept by itself; any other one lives in an Entry. An Entry's identity is the pair (storage_backend(), storage_key());
        an Entry without a storage key is not stored (yet).

        Each storage backend keeps one Entry object per key (see base_storage_backend's loaded_entries()): bykey() returns it, save() puts an Entry there,
        remove() takes it out. Creating an Entry directly with a storage key bypasses this, giving an independent object
        (which tests use to see what is really in storage); if such an Entry is saved, it becomes the one kept for its key.

        A stored Entry loads its data, and its code, only when they are first needed. Only the filesystem storage backend
        provides code: Entries stored elsewhere get their behaviour by inheriting from Entries that have code.
        Parents are stored by name, in _parent_names, and resolved lazily through the kernel Entry's byname() (see parent_objects()).
        Names and objects can both be set; whichever was set last decides, and setting both at once must agree.

        A stored Entry without a given name takes the name its storage backend derives from its key, if the backend can.
        An Entry reached through a collection knows that collection as its containing collection (see get_containing_collection()).
    """

    def __init__(self, name=None, own_data=None, parent_objects=None, own_functions=None, is_override=False, storage_backend=None, storage_key=None):
        """Create an Entry. Without a storage key, it is an unsaved Entry built from the given data, parents and functions.
            With a storage key, its data and code are loaded lazily from the storage backend (by default, the filesystem one),
            unless own_data or own_functions are given explicitly.
            Parents given here are set as by set_parent_objects() once the Entry is created; if the given own_data also names parents,
            the two must agree. An override's single parent is simply the object it covers.
        """
        if parent_objects is not None and own_data is not None and '_parent_names' in own_data and not is_override:
            given_parent_names = [ parent_object.get_name() for parent_object in parent_objects ]
            if own_data['_parent_names']!=given_parent_names:
                raise ValueError(f"[{name}] own_data names parents {own_data['_parent_names']}, which conflicts with the parents given {given_parent_names}")
        super().__init__(name=name, own_data=own_data, parent_objects=parent_objects if is_override else None, own_functions=own_functions, is_override=is_override)
        if storage_key is not None and storage_backend is None:
            storage_backend = FILESYSTEM_STORAGE_BACKEND
        self.assigned_storage_backend   = storage_backend
        self.assigned_storage_key       = None if storage_key is None else storage_backend.call('canonical_key', [storage_key])
        self.data_loaded                = own_data is not None or storage_key is None
        self.containing_collection_object = None
        if self.name is None and storage_key is not None and storage_backend.can('name_from_key'):
            self.name = storage_backend.call('name_from_key', [self.assigned_storage_key])
        self.resolved_parent_names      = None      # the names the current parent objects correspond to
        self.resolving_parent_names     = False
        self.godparents_cache           = None      # ( (the backend stating godparent_keys, the keys), godparent objects )
        if parent_objects is not None and not is_override:
            self.set_parent_objects(parent_objects)


    @on_real_entry
    def pickle_one(self):
        """Return an expression that would load this Entry again (used by pickle_struct()), through call_on() so that it works
            wherever it is stored: byname if it was reached through a collection, bypath if it is stored, otherwise fresh_entry
            with its data (itself pickled, so Entries in it nest, and stay unloaded until read).

            Usage examples:
                axs byname baz , pickle_one                                         # => ["@", "call_on", [null, "byname", ["baz"]]]
                axs fresh_entry ---own_data='{"x": 1}' , pickle_one                 # => ["@", "call_on", [null, "fresh_entry", []], {"own_data": {"x": 1}}]
        """
        if self.storage_key() is not None:
            if self.get_containing_collection() is not None:
                return [ '@', 'call_on', [ None, 'byname', [ self.get_name() ] ] ]
            return [ '@', 'call_on', [ None, 'bypath', [ self.storage_key() ] ] ]
        return [ '@', 'call_on', [ None, 'fresh_entry', [] ], { 'own_data': pickle_struct(self.own_data()) } ]


    def kernel(self):
        """Return the kernel Entry (see the module function kernel()), so that any Entry, and any expression in its data,
            can reach it as an action: for instance to find other Entries by name from there.

            Usage examples:
                axs byname foo , kernel , byname baz , get greeting                      # => hello from baz
        """
        return kernel()


    def call_on(self, entry_name, action_name, pos_params: Inert = None, mix=None, **named_params: Inert):
        """Call an action on the Entry found by name (the kernel Entry if entry_name is None), with its positional parameters,
            the names of its presets, and the rest of the named parameters: one call on another Entry, written as one expression,
            as a frozen layer's _reproduce and a pickled Entry are (see the kernel's frozen_layer() and pickle_one()), its named parameters
            easy to change in place. The parameters are handed on as stored: the action itself decides which of them to compute.
            Raises LookupError if no Entry has that name.

            Usage examples:
                axs call_on pyramid get ---pos_params='["volume"]' --height=9            # => 18.0
                axs call_on shell run ---mix='["capture"]' --who=Bob                     # => Hello, Bob
        """
        target = kernel() if entry_name is None else kernel().call('byname', [entry_name])
        if target is None:
            raise LookupError(f"[{self.get_name()}] there is no Entry named '{entry_name}' to call '{action_name}' on")
        return target.call(action_name, pos_params or [], { **named_params, **( {'_mix': mix} if mix else {} ) })


    @on_real_entry
    def storage_backend(self):
        """Return the storage backend of this Entry, or None if it has never been given one.

            Usage examples:
                axs storage_backend , get data_file_name                                 # => data_axs.json
        """
        return self.assigned_storage_backend


    @on_real_entry
    def storage_key(self):
        """Return the key under which the storage backend keeps this Entry (in canonical form), or None if it is not stored.

            Usage examples:
                axs byname foo , storage_key
        """
        return self.assigned_storage_key


    @on_real_entry
    def get_containing_collection(self):
        """Return the collection through which this Entry was reached, or None.

            Usage examples:
                axs byname baz , get_containing_collection                               # => ["@", "call_on", [null, "byname", ["bar_collection"]]]
        """
        return self.containing_collection_object


    @on_real_entry
    def attach(self, collection_name: str = None, work_collection_key: str = None):
        """Make this Entry, which has never been stored, belong to a collection: by default the work collection (see the kernel's
            work_collection(), which creates it if needed), otherwise the collection found by name. Nothing is written yet:
            its first save() stores it in the collection, under its name or the key given to save(), and then lists it there (see save()).
            work_collection_key, if given, says where the work collection is (also for finding a collection by name).
            Returns the Entry itself.

            Usage examples:
                axs fresh_entry ---own_data='{"greeting": "hi"}' , attach --work_collection_key="$PWD/wc" , save hello , get_containing_collection , contains hello   # => hello
        """
        if self.storage_key() is not None:
            raise ValueError(f"[{self.get_name()}] is already stored at {self.storage_key()}: only an Entry that has never been stored can be attached")
        where = {} if work_collection_key is None else { 'work_collection_key': work_collection_key }
        if collection_name is None:
            collection = kernel().call('work_collection', [], where)
        else:
            collection = kernel().call('byname', [collection_name], where)
            if collection is None or '_contained_entries' not in collection.own_data():
                raise LookupError(f"[{self.get_name()}] there is no collection named '{collection_name}' to attach to")

        self.set_containing_collection(collection)
        self.awaiting_listing = True
        return self


    @on_real_entry
    def detach(self):
        """Make this Entry stop belonging to its collection: it is removed from the collection's list (if it was listed),
            and forgets both the collection and its key. Its directory stays where it is, unlisted; a later save() stores the Entry
            in the current directory (see save()), and remove() deletes it. Returns the Entry itself.
        """
        collection = self.get_containing_collection()
        if collection is None:
            raise ValueError(f"[{self.get_name()}] does not belong to a collection")
        if not getattr(self, 'awaiting_listing', False):
            collection.call('remove_contained', [ self.storage_key() ])
        self.set_containing_collection(None)
        self.forget_storage_key()
        self.awaiting_listing = False
        return self


    def set_containing_collection(self, containing_collection):
        """Record the collection that contains this Entry, in memory only: called by collections as they walk their contents,
            and by attach() and detach(), which also take care of the key and the collection's list.
        """
        self.containing_collection_object = containing_collection


    @on_real_entry
    def set_parent_objects(self, parent_objects):
        """Replace this Entry's parents, as ParamSource does. If its data has not been loaded yet, it is loaded first,
            since the names of the parents are written there: if the stored data already names parents, the new ones must match
            them name by name, otherwise this is reported as a conflict. Once the data has been seen, whatever was set last decides.
        """
        if not self.data_loaded:
            stored_parent_names = self.own_data().get('_parent_names')      # provokes the lazy loading
            new_parent_names    = [ parent_object.get_name() for parent_object in parent_objects ]
            if stored_parent_names is not None and stored_parent_names!=new_parent_names:
                raise ValueError(f"[{self.get_name()}] stored data names parents {stored_parent_names}, which conflicts with the parents being set {new_parent_names}")
        super().set_parent_objects(parent_objects)
        self.resolved_parent_names = self.own_data().get('_parent_names')
        return self


    def parent_objects(self):
        """Return this Entry's parent objects, resolving _parent_names through the kernel Entry's byname() whenever they differ
            from the names the current parent objects correspond to: so names set after objects (say, by plant()) win,
            and removing the names removes the parents. Raises LookupError for a parent that cannot be found,
            and ValueError if the names lead round in a cycle. An override never resolves names: its parent is the object it covers.
        """
        if self.is_override():
            return super().parent_objects()

        parent_names = self.own_data().get('_parent_names')
        if parent_names!=self.resolved_parent_names:
            if self.resolving_parent_names:
                raise ValueError(f"[{self.get_name()}] parent names lead round in a cycle back to this Entry")
            self.resolving_parent_names = True
            try:
                resolved_parents = []
                for parent_name in (parent_names or []):
                    parent_object = next( (names[parent_name] for names in NAMES_SEEN if parent_name in names), None )
                    if parent_object is None:
                        parent_object = kernel().call('byname', [parent_name])
                    if parent_object is None:
                        raise LookupError(f"[{self.get_name()}] cannot find the parent named '{parent_name}'")
                    resolved_parents.append(parent_object)
                for parent_object in resolved_parents:     # walking up the new parents re-enters here if they lead back
                    for ancestor in parent_object._declared_hierarchy_generator():
                        pass
            finally:
                self.resolving_parent_names = False
            self.parent_objects_cache   = resolved_parents
            self.resolved_parent_names  = None if parent_names is None else list(parent_names)

        return self.parent_objects_cache


    @on_real_entry
    def godparent_objects(self):
        """Return the godparents of this Entry: the Entries its storage backend names in godparent_keys, each relative to the backend
            that states them (so a variant backend inherits them), or, if that backend is not stored itself, keys of the backend's own
            storage; found by key and cached. An unsaved Entry has none.
            They are never written into the Entry's data, and lookups reach them after every declared ancestor (see hierarchy_generator());
            an ancestor's godparents are not this Entry's. On an override, they are those of the real Entry underneath.
            Being found by key, they need no lookup by name, so finding them cannot depend on lookups that would need them in turn.

            Usage examples:
                axs byname foo , godparent_objects , __getitem__ 0 , get_name             # => filesystem_entry
                axs fresh_entry , godparent_objects                                      # => []
        """
        storage_backend = self.storage_backend()
        if storage_backend is None:
            return []
        provider = storage_backend.provider_of('godparent_keys')
        if provider is None:
            return []
        godparent_keys = tuple( provider.own_data()['godparent_keys'] )
        if self.godparents_cache is None or self.godparents_cache[0] != (provider, godparent_keys):
            provider_backend = provider.storage_backend()
            if provider_backend is None:        # a backend that is not stored itself names keys of its own storage
                godparents = [ storage_backend.call('bykey', [key]) for key in godparent_keys ]
            else:
                godparents = [ provider_backend.call('bykey', [ provider_backend.call('resolve_key', [provider.storage_key(), key]) ]) for key in godparent_keys ]
            self.godparents_cache = ( (provider, godparent_keys), godparents )
        return self.godparents_cache[1]


    def set_own_data(self, own_data: Inert = None):
        """Replace this Entry's own data, as ParamSource does; the Entry no longer needs to load its data from storage.
        """
        super().set_own_data(own_data)
        self.data_loaded = True
        return self


    def own_data(self):
        """Return the dictionary of this Entry's own data, by reference, loading it from storage the first time if necessary.
        """
        if not self.data_loaded:
            self.own_data_cache = self.storage_backend().call('load_data', [self.storage_key()])
            self.data_loaded    = True
        return self.own_data_cache


    def own_functions(self):
        """Return this Entry's namespace of own functions, loading it from storage the first time if necessary.
            Returns False if the Entry is stored by a storage backend that provides no code, or if it has no code.
        """
        if self.is_override():          # an override has no code of its own: lookup reaches the code of the Entry it covers
            return False
        if self.own_functions_cache is None and self.storage_key() is not None:
            self.own_functions_cache = self.storage_backend().call('load_functions', [self.storage_key()])     # False from backends without code
        return self.own_functions_cache


    @on_real_entry
    def save(self, storage_key=None):
        """Store this Entry's own data, under its current storage key or under the given one ("save as").
            An Entry that has never been stored, given no key, is stored in the current directory under its name.
            The first save of an attached Entry (see attach()) resolves the key, or its name if no key is given, against its collection,
            stores it there, takes its name from the key, and then lists it in the collection, last: the only save that writes two things.
            An Entry without a name takes its name from its key when saved.
            Saving under a new key keeps the old copy in storage; the Entry then refers to the new one.
            The saved Entry becomes the one its storage backend keeps for its key (see base_storage_backend's loaded_entries()).
            Only data is written, never code. On an override, real_entry() is saved instead.
            Returns the Entry itself, so that calls can be chained.

            Usage examples:
                axs fresh_entry hello , plant message Hello , save
        """
        listed_key = None
        if getattr(self, 'awaiting_listing', False):
            collection  = self.get_containing_collection()
            listed_key  = storage_key if storage_key is not None else self.get_name()
            if not listed_key:
                raise ValueError("an attached Entry needs a name, or a key given to save(), to be stored in its collection")
            if self.storage_backend() is None:      # whatever stores the collection's contents (say, a MongoDB collection itself)
                self.assigned_storage_backend = collection.get('contents_storage_backend') or collection.storage_backend()
            storage_key = self.storage_backend().call('resolve_key', [collection.storage_key(), listed_key])
        elif storage_key is None and self.storage_key() is None:
            if not self.get_name():
                raise ValueError("an Entry that has never been stored needs a storage key or a name to be saved")
            storage_key = os.path.join(os.getcwd(), self.get_name())
        if storage_key is not None:
            self.own_data()                     # load data and code from the old location (if any) before leaving it
            self.own_functions()
            self.forget_storage_key()
            if self.storage_backend() is None:
                self.assigned_storage_backend = FILESYSTEM_STORAGE_BACKEND
            self.assigned_storage_key = self.storage_backend().call('canonical_key', [storage_key])
            if listed_key is not None or self.name is None:     # an attached Entry is found in its collection by the name its key gives,
                self.name = self.storage_backend().call('name_from_key', [self.assigned_storage_key])   # and an unnamed one is named after it

        self.assigned_storage_key = self.storage_backend().call('save_data', [self.storage_key(), self.own_data()])
        self.storage_backend().call('loaded_entries')[ self.storage_key() ] = self
        if listed_key is not None:              # the collection's list is written last, naming only what is stored
            self.get_containing_collection().call('add_contained', [ listed_key ])
            self.awaiting_listing = False
        return self


    @on_real_entry
    def remove(self):
        """Remove this Entry from storage, and from the Entries its storage backend keeps (see base_storage_backend's loaded_entries()),
            and, if it belongs to a collection that lists its contents, from that list first, so that nothing listed is missing.
            The Entry stays usable in memory, as an Entry that is not stored.
            On an override, real_entry() is removed instead. Returns the Entry itself, so that calls can be chained.

            Usage examples:
                axs fresh_entry goodbye , save , remove                                  # => ["@", "call_on", [null, "fresh_entry", []], {"own_data": {}}]
        """
        if self.storage_key() is None:
            raise ValueError(f"[{self.get_name()}] an Entry that is not stored cannot be removed")
        self.own_data()                         # keep the in-memory Entry complete once its storage is gone
        self.own_functions()
        collection = self.get_containing_collection()
        if collection is not None:
            collection.call('remove_contained', [ self.storage_key() ])
            self.set_containing_collection(None)
        self.storage_backend().call('remove', [self.storage_key()])
        self.forget_storage_key()
        return self


    def forget_storage_key(self):
        """Stop being the Entry its storage backend keeps for the current key (if it is), and have no storage key any more.
        """
        if self.storage_key() is not None:
            entries = self.storage_backend().call('loaded_entries')
            if entries.get( self.storage_key() ) is self:
                del entries[ self.storage_key() ]
        self.assigned_storage_key = None


def pickle_struct(input_structure):
    """Return a copy of a data structure in which every Entry is replaced by an expression that would load it again (see Entry.pickle_one()),
        and every generator by the list of what it yields, so that the result can be stored as data, or printed as JSON (as the command line
        does with results), and pasted into data as it is.
    """
    if inspect.isgenerator(input_structure):
        input_structure = list(input_structure)
    if type(input_structure)==list:
        return [ pickle_struct(element) for element in input_structure ]
    elif type(input_structure)==dict:
        return { key: pickle_struct(value) for key, value in input_structure.items() }
    elif hasattr(input_structure, 'pickle_one') and not isinstance(input_structure, type):
        return input_structure.pickle_one()
    else:
        return input_structure


# The kernel Entry lives in the directory of the kernel's Python files, and is named after it.
KERNEL_PATH = os.path.dirname(os.path.abspath(__file__))


def bootstrap_filesystem_storage_backend(backend_path, base_path):
    """Return the filesystem storage backend Entry. Its code is imported directly, since there is no backend yet to load it with;
        its own functions then load its data, and the data and code of its parent base_storage_backend (which provides bykey()).
        Both become stored Entries of this backend, kept in its identity map, so from here on bypath to either directory
        gives these same objects.
    """
    backend_path, base_path = os.path.realpath(backend_path), os.path.realpath(base_path)
    spec    = importlib.util.spec_from_file_location(f"code_axs[{backend_path}]", os.path.join(backend_path, 'code_axs.py'))
    code    = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(code)
    base    = Entry(code.name_from_key(base_path), code.load_data(base_path, 'data_axs.json'), None, code.load_functions(base_path, 'code_axs.py'))
    backend = Entry(code.name_from_key(backend_path), code.load_data(backend_path, 'data_axs.json'), [base], code)
    for entry, path in ( (backend, backend_path), (base, base_path) ):
        entry.assigned_storage_backend, entry.assigned_storage_key = backend, path
        backend.call('loaded_entries')[path] = entry
    return backend


FILESYSTEM_STORAGE_BACKEND = bootstrap_filesystem_storage_backend( os.path.join(KERNEL_PATH, 'filesystem_storage_backend'), os.path.join(KERNEL_PATH, 'base_storage_backend') )
BASE_STORAGE_BACKEND = FILESYSTEM_STORAGE_BACKEND.parent_objects()[0]       # the parent any other storage backend should have


def kernel():
    """Return the kernel Entry: the starting point for finding everything else, always the same cached object.
        It is the root collection, and its parents are found by their keys in its _parent_keys (relative to the kernel Entry), never by name,
        since names are resolved through the kernel Entry's walk, which is the code of the first of them, core_collection
        (providing walk(), byname() and other collection code). The second, git_repo, makes the kernel Entry a git repository's Entry,
        so that, say, axs run +pull works on the axs checkout. Its own parents are found by name, but only when a lookup gets that far.
        The parents are attached the first time the kernel Entry is asked for.
    """
    kernel_entry = FILESYSTEM_STORAGE_BACKEND.call('bykey', [KERNEL_PATH])
    if not kernel_entry.parent_objects():
        storage_backend = kernel_entry.storage_backend()
        parents = [ storage_backend.call('bykey', [ storage_backend.call('resolve_key', [KERNEL_PATH, parent_key]) ]) for parent_key in kernel_entry['_parent_keys'] ]
        kernel_entry.set_parent_objects(parents[:1])    # enough to find Entries by name, which checking the others for cycles needs
        kernel_entry.set_parent_objects(parents)
    return kernel_entry


if __name__ == '__main__' or 'unittest' in sys.modules:    # run as a script, or collected by unittest/pytest (which have already loaded unittest)

    import os
    import tempfile
    import unittest
    from copy import deepcopy

    def write_file(path, text):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w') as f:
            f.write(text)

    class TestEntry(unittest.TestCase):

        def setUp(self):
            """A stored base Entry with data and code, an unsaved child, and an in-memory storage backend with no code.
            """
            temp_dir = tempfile.TemporaryDirectory(); self.addCleanup(temp_dir.cleanup)
            self.root       = temp_dir.name
            self.base_path  = os.path.join(self.root, 'base')
            write_file(os.path.join(self.base_path, 'data_axs.json'), '{"a": 1, "b": 2}')
            write_file(os.path.join(self.base_path, 'code_axs.py'), 'def add3(a, b, c=0):\n    return a + b + c\n\n'
                                                                    'def remember(__entry__, value):\n    return __entry__.plant("memo", value).save()\n')
            self.base   = Entry(storage_key=self.base_path)
            self.child  = Entry('child', own_data={'b': 20}, parent_objects=[self.base])
            self.store  = {}
            self.fs     = self.new_filesystem_backend()       # a private cache for each test
            self.memory = Entry('memory_storage_backend', parent_objects=[BASE_STORAGE_BACKEND], own_functions=SimpleNamespace(
                canonical_key   = lambda storage_key: storage_key,
                load_data       = lambda storage_key: deepcopy(self.store[storage_key]),
                save_data       = lambda storage_key, own_data: self.store.update({storage_key: deepcopy(own_data)}) or storage_key,
                remove          = lambda storage_key: self.store.pop(storage_key) and None,
            ))

        def new_filesystem_backend(self, **own_data):
            """A variant of the filesystem backend: a child Entry with its own cache, overriding parameters if given.
            """
            return Entry('variant_filesystem_backend', own_data=own_data, parent_objects=[FILESYSTEM_STORAGE_BACKEND])

        def reload(self, path):
            return Entry(storage_key=path).own_data()

        def bypath(self, path, storage_backend=None):
            return (storage_backend or self.fs).call('bykey', [path])

        def test_data_and_code_from_storage(self):  self.assertEqual( (self.base['a'], self.base.call('add3')), (1, 3) )
        def test_code_inherited_by_unsaved(self):   self.assertEqual( self.child.call('add3'), 21 )
        def test_storage_key_is_canonical(self):    self.assertEqual( Entry(storage_key=os.path.join(self.root, 'x', '..', 'base')).storage_key(), os.path.realpath(self.base_path) )
        def test_unsaved_has_no_key(self):          self.assertEqual( (self.child.storage_key(), self.child.storage_backend()), (None, None) )
        def test_unnamed_unsaved_cannot_save(self): self.assertRaises( ValueError, Entry(own_data={'x': 1}).save )
        def test_save_without_key_uses_cwd(self):
            temp_dir = tempfile.TemporaryDirectory(); self.addCleanup(temp_dir.cleanup); old_cwd = os.getcwd(); os.chdir(temp_dir.name); self.addCleanup(os.chdir, old_cwd); self.assertEqual( Entry('here', {'x': 1}).save().storage_key(), os.path.join(os.path.realpath(temp_dir.name), 'here') )
        def test_unsaved_cannot_remove(self):       self.assertRaises( ValueError, self.child.remove )
        def test_no_code_file(self):                self.assertIs( self.child.save(os.path.join(self.root, 'child')).own_functions(), False )
        def test_data_loaded_lazily(self):
            fresh = Entry(storage_key=self.base_path); write_file(os.path.join(self.base_path, 'data_axs.json'), '{"a": 100}'); self.assertEqual( fresh['a'], 100 )   # changed after creation, before first use
        def test_save_as_and_reload(self):
            self.child.save(os.path.join(self.root, 'child')); self.assertEqual( self.reload(os.path.join(self.root, 'child')), {'b': 20, '_parent_names': ['base']} )
        def test_edit_and_save(self):
            self.base.plant('c', 3).save(); self.assertEqual( self.reload(self.base_path), {'a': 1, 'b': 2, 'c': 3} )
        def test_save_untouched_keeps_data(self):
            Entry(storage_key=self.base_path).save(); self.assertEqual( self.reload(self.base_path), {'a': 1, 'b': 2} )   # loads before writing
        def test_save_as_keeps_old_copy_and_code(self):
            self.base.save(os.path.join(self.root, 'copy')); self.assertEqual( (self.reload(self.base_path), self.base.call('add3'), self.base.storage_key()), ({'a': 1, 'b': 2}, 3, os.path.realpath(os.path.join(self.root, 'copy'))) )
        def test_remove(self):
            self.base.remove(); self.assertEqual( (os.path.exists(self.base_path), self.base.storage_key(), self.base['a'], self.base.call('add3')), (False, None, 1, 3) )
        def test_save_through_override(self):       # an override's own data (the call's 'value') is never stored
            self.base.call('remember', named_params={'value': 5}); self.assertEqual( self.reload(self.base_path), {'a': 1, 'b': 2, 'memo': 5} )
        def test_set_parents_loads_and_matches(self):
            write_file(os.path.join(self.root, 'kid', 'data_axs.json'), '{"_parent_names": ["base"]}'); kid = Entry(storage_key=os.path.join(self.root, 'kid')).set_parent_objects([self.base]); self.assertEqual( kid.call('add3', named_params={'b': 0}), 1 )
        def test_set_parents_conflicting_stored_names(self):
            write_file(os.path.join(self.root, 'kid', 'data_axs.json'), '{"_parent_names": ["other"]}'); self.assertRaises( ValueError, Entry(storage_key=os.path.join(self.root, 'kid')).set_parent_objects, [self.base] )
        def test_set_parents_after_loading_overwrites(self):
            write_file(os.path.join(self.root, 'kid', 'data_axs.json'), '{"_parent_names": ["other"]}'); kid = Entry(storage_key=os.path.join(self.root, 'kid')); kid.own_data(); self.assertEqual( kid.set_parent_objects([self.base])['_parent_names'], ['base'] )
        def test_memory_backend_round_trip(self):
            Entry(own_data={'x': 1}, storage_backend=self.memory, storage_key='m').save(); self.assertEqual( Entry(storage_backend=self.memory, storage_key='m')['x'], 1 )
        def test_memory_backend_code_by_inheritance(self):
            self.store['m'] = {'b': 20}; self.assertEqual( Entry(storage_backend=self.memory, storage_key='m', parent_objects=[self.base]).call('add3'), 21 )
        def test_memory_backend_provides_no_code(self):
            self.store['m'] = {}; self.assertIs( Entry(storage_backend=self.memory, storage_key='m').own_functions(), False )
        def test_memory_backend_remove(self):
            self.store['m'] = {'x': 1}; Entry(storage_backend=self.memory, storage_key='m').remove(); self.assertEqual( self.store, {} )

        def test_godparent_reaches_stored(self):    self.assertEqual( (self.base.call('get_path'), self.base.call('trim_path', [os.path.join(self.base_path, 'data_axs.json')]), self.base.parent_objects(), 'get_path' in dir(self.base.own_functions())), (os.path.realpath(self.base_path), 'data_axs.json', [], False) )
        def test_unsaved_has_no_godparents(self):   self.assertEqual( (Entry(own_data={}).godparent_objects(), Entry(own_data={}).can('get_path')), ([], False) )
        def test_godparents_never_in_data(self):    self.child.save(os.path.join(self.root, 'child')); self.assertEqual( (self.reload(os.path.join(self.root, 'child')), self.child.can('get_path')), ({'b': 20, '_parent_names': ['base']}, True) )   # saved: now its own
        def test_own_code_redefines_godparent(self):
            write_file(os.path.join(self.root, 'own', 'code_axs.py'), 'def get_path():\n    return "mine"\n'); self.assertEqual( Entry(storage_key=os.path.join(self.root, 'own')).call('get_path'), 'mine' )
        def test_any_declared_parent_beats_godparents(self):   # even one declared after a stored parent
            later = Entry('later', own_functions=SimpleNamespace(get_path=lambda: 'later')); self.assertEqual( Entry('kid', parent_objects=[self.base, later]).save(os.path.join(self.root, 'kid')).call('get_path'), 'later' )
        def test_own_godparents_before_parents(self):  # stored in memory, with a parent stored on the filesystem
            self.memory.plant('godparent_keys', ['m_godparent']); self.store['m_godparent'] = {}; m_godparent = Entry(storage_backend=self.memory, storage_key='m_godparent', own_functions=SimpleNamespace(get_path=lambda: 'from memory')); self.memory.call('loaded_entries')['m_godparent'] = m_godparent; self.store['m'] = {}; self.assertEqual( Entry(storage_backend=self.memory, storage_key='m', parent_objects=[self.base]).call('get_path'), 'from memory' )
        def test_variant_backend_inherits_godparents(self):
            entry = Entry(own_data={}, storage_backend=self.new_filesystem_backend()).save(os.path.join(self.root, 'v')); self.assertEqual( entry.call('get_path'), os.path.realpath(os.path.join(self.root, 'v')) )
        def test_hierarchy_order(self):             self.assertEqual( ([o.get_name() for o in self.child.hierarchy_generator()], [o.get_name() for o in self.base.hierarchy_generator()]), (['child', 'base'], ['base', 'filesystem_entry']) )   # only one's own godparents
        def test_unsaved_child_has_no_path(self):   self.assertEqual( (self.base.can('get_path'), self.child.can('get_path')), (True, False) )
        def test_override_reaches_godparents(self): self.assertEqual( self.base.call('get_path', [], {'q': 1}), os.path.realpath(self.base_path) )
        def test_save_stores_expressions_as_they_are(self):
            data = {'n': 5, 'double': ['@', 'py:operator.mul', [], {'a': ['@', 'get', 'n'], 'b': 2}]}; entry = Entry('calc', deepcopy(data)).save(os.path.join(self.root, 'calc')); self.assertEqual( (self.reload(os.path.join(self.root, 'calc')), entry['double']), (data, 10) )
        def test_unnamed_named_by_save(self):       self.assertEqual( Entry(own_data={'x': 1}).save(os.path.join(self.root, 'named_by_key')).get_name(), 'named_by_key' )
        def test_backend_stores_itself(self):       self.assertIs( kernel().call('bypath', [os.path.join(KERNEL_PATH, 'filesystem_storage_backend')]).storage_backend(), FILESYSTEM_STORAGE_BACKEND )
        def test_override_loads_no_code(self):      self.assertEqual( (Entry(own_data={}, parent_objects=[kernel()], is_override=True).own_functions(), kernel().own_functions() is not False), (False, True) )
        def test_backends_inherit_bykey(self):      self.assertEqual( (FILESYSTEM_STORAGE_BACKEND.find_action('bykey') is BASE_STORAGE_BACKEND.own_functions().bykey, hasattr(FILESYSTEM_STORAGE_BACKEND.own_functions(), 'bykey')), (True, False) )
        def test_base_is_stored_parent(self):       self.assertEqual( (kernel().call('bypath', [os.path.join(KERNEL_PATH, 'base_storage_backend')]) is BASE_STORAGE_BACKEND, Entry(storage_key=FILESYSTEM_STORAGE_BACKEND.storage_key()).own_data()['_parent_names']), (True, ['base_storage_backend']) )
        def test_default_no_code(self):             self.assertIs( Entry(storage_backend=self.memory, storage_key='m').own_functions(), False )
        def test_variant_backend_file_names(self):  # a variant backend is just a child Entry overriding a parameter
            Entry(own_data={'v': 1}, storage_backend=self.new_filesystem_backend(data_file_name='params.json')).save(os.path.join(self.root, 'v')); self.assertEqual( os.listdir(os.path.join(self.root, 'v')), ['params.json'] )
        def test_bykey_gives_one_object(self):      self.assertIs( self.bypath(self.base_path), self.fs.call('bykey', [os.path.join(self.root, 'x', '..', 'base')]) )
        def test_cache_kept_on_real_backend(self):  # bykey() runs on the call's override, but the map must be on the backend itself
            self.bypath(self.base_path); self.assertEqual( list(self.fs.loaded_entries_by_key), [os.path.realpath(self.base_path)] )
        def test_backends_cache_separately(self):   self.assertIsNot( self.bypath(self.base_path), self.bypath(self.base_path, self.new_filesystem_backend()) )
        def test_direct_construction_uncached(self): self.assertIsNot( Entry(storage_backend=self.fs, storage_key=self.base_path), self.bypath(self.base_path) )
        def test_memory_backend_bykey(self):
            self.store['m'] = {'x': 1}; self.assertIs( self.memory.call('bykey', ['m']), self.memory.call('bykey', ['m']) )
        def test_cached_entry_shares_edits(self):
            self.bypath(self.base_path).plant('x', 2); self.assertEqual( self.bypath(os.path.join(self.base_path, '.'))['x'], 2 )
        def test_save_registers(self):
            new_entry = Entry(own_data={'n': 1}, storage_backend=self.fs).save(os.path.join(self.root, 'new')); self.assertIs( self.bypath(os.path.join(self.root, 'new')), new_entry )
        def test_save_as_moves_in_cache(self):
            moved = self.bypath(self.base_path).save(os.path.join(self.root, 'copy')); self.assertEqual( (self.bypath(os.path.join(self.root, 'copy')) is moved, self.bypath(self.base_path) is moved), (True, False) )
        def test_remove_unregisters(self):
            removed = self.bypath(self.base_path).remove(); self.assertEqual( (removed.storage_key(), self.bypath(self.base_path) is removed), (None, False) )
        def test_save_as_of_uncached_keeps_cached(self):
            cached = self.bypath(self.base_path); Entry(storage_backend=self.fs, storage_key=self.base_path).save(os.path.join(self.root, 'copy')); self.assertIs( self.bypath(self.base_path), cached )
        def test_saved_direct_entry_replaces_cached(self):
            direct = Entry(storage_backend=self.fs, storage_key=self.base_path).save(); self.assertIs( self.bypath(self.base_path), direct )


    KNOWN_NAMES = { os.path.basename(KERNEL_PATH), 'core_collection', 'examples_collection', 'foo', 'bar_collection', 'baz', 'pyramid', 'factorial', 'filesystem_storage_backend', 'base_storage_backend', 'db_storage_collection', 'mongodb_collection', 'people_collection' }   # whatever work_collection and databases hold is left out

    class TestCoreCollection(unittest.TestCase):

        def setUp(self):
            """The real core_collection, with its temporary contents: foo, and bar_collection containing baz.
            """
            self.core_collection = kernel().call('core_collection')

        def test_found_by_path_and_named(self):     self.assertEqual( (self.core_collection.get_name(), '_contained_entries' in self.core_collection.own_data()), ('core_collection', True) )
        def test_walk_order(self):                  self.assertEqual( [e.get_name() for e in self.core_collection.call('walk') if e.get_name() in KNOWN_NAMES], ['core_collection', 'examples_collection', 'foo', 'bar_collection', 'baz', 'pyramid', 'factorial', 'db_storage_collection', 'mongodb_collection', 'people_collection'] )
        def test_byname_direct(self):               self.assertEqual( (self.core_collection.call('byname', ['foo'])['greeting'], self.core_collection.call('byname', ['foo']).get_containing_collection() is self.core_collection.call('byname', ['examples_collection'])), ('hello from foo', True) )
        def test_byname_nested(self):               self.assertEqual( self.core_collection.call('byname', ['baz']).get_containing_collection().get_name(), 'bar_collection' )
        def test_byname_missing(self):              self.assertIsNone( self.core_collection.call('byname', ['missing']) )
        def test_byname_gives_cached_entry(self):   self.assertIs( self.core_collection.call('byname', ['baz']), FILESYSTEM_STORAGE_BACKEND.call('bykey', [os.path.join(self.core_collection.storage_key(), 'examples_collection', 'bar_collection', 'baz')]) )
        def test_nested_collection_needs_no_code(self): self.assertEqual( (self.core_collection.call('byname', ['bar_collection']).own_functions(), self.core_collection.can('walk')), (False, True) )
        def test_plain_entry_is_no_collection(self): self.assertNotIn( '_contained_entries', self.core_collection.call('byname', ['foo']).own_data() )


    class TestKernel(unittest.TestCase):

        def setUp(self):
            """The real kernel Entry, in the directory of the kernel's Python files, with core_collection as its parent.
            """
            self.kernel = kernel()

        def temp_key(self, name):
            temp_dir = tempfile.TemporaryDirectory(); self.addCleanup(temp_dir.cleanup); return os.path.join(temp_dir.name, name)

        def test_one_kernel(self):                  self.assertIs( kernel(), self.kernel )
        def test_named_after_directory(self):       self.assertEqual( self.kernel.get_name(), os.path.basename(KERNEL_PATH) )
        def test_version(self):                     self.assertRegex( self.kernel.call('version'), r'^\d+\.\d+\.\d+$' )
        def test_parents_by_key(self):              self.assertEqual( ([p.get_name() for p in self.kernel.parent_objects()], self.kernel['_parent_names']), (['core_collection', 'git_repo'], ['core_collection', 'git_repo']) )
        def test_kernel_is_root_collection(self):   self.assertIs( next(self.kernel.call('walk')), self.kernel )
        def test_core_collection(self):             self.assertEqual( (self.kernel.call('core_collection'), self.kernel.call('byname', ['core_collection'])), (FILESYSTEM_STORAGE_BACKEND.call('bykey', [os.path.join(KERNEL_PATH, 'core_collection')]),)*2 )
        def test_kernel_walk(self):                 self.assertEqual( [e.get_name() for e in self.kernel.call('walk') if e.get_name() in KNOWN_NAMES], [os.path.basename(KERNEL_PATH), 'filesystem_storage_backend', 'base_storage_backend', 'core_collection', 'examples_collection', 'foo', 'bar_collection', 'baz', 'pyramid', 'factorial', 'db_storage_collection', 'mongodb_collection', 'people_collection'] )
        def test_byname(self):                      self.assertEqual( [self.kernel.call('byname', [n]).get_name() for n in ('core_collection', 'foo', 'baz')], ['core_collection', 'foo', 'baz'] )
        def test_byname_missing(self):              self.assertIsNone( self.kernel.call('byname', ['missing']) )
        def test_work_collection_listed_by_key(self): self.assertEqual( [e.storage_key() for e in self.kernel.call('walk')][1], FILESYSTEM_STORAGE_BACKEND.call('canonical_key', [FILESYSTEM_STORAGE_BACKEND.call('resolve_key', [KERNEL_PATH, self.kernel['work_collection_key']])]) )
        def test_work_collection_created_when_asked(self):
            temp_dir = tempfile.TemporaryDirectory(); self.addCleanup(temp_dir.cleanup); key = os.path.join(temp_dir.name, 'my_wc'); self.assertEqual( (self.kernel.call('byname', ['work_collection'], {'work_collection_key': key}), self.kernel.call('work_collection', [], {'work_collection_key': key}).get_name(), Entry(storage_key=key).own_data()), (None, 'my_wc', {'_parent_names': ['core_collection'], '_contained_entries': []}) )
        def test_work_collection_never_overwrites(self):
            temp_dir = tempfile.TemporaryDirectory(); self.addCleanup(temp_dir.cleanup); old = '{"_parent_entries": [["^", "core_collection"]], "tags": ["collection"], "contained_entries": {"x": "x"}}'; os.makedirs(os.path.join(temp_dir.name, 'wc')); write_file(os.path.join(temp_dir.name, 'wc', 'data_axs.json'), old); self.assertRaises( ValueError, self.kernel.call, 'work_collection', [], {'work_collection_key': os.path.join(temp_dir.name, 'wc')} ); self.assertEqual( open(os.path.join(temp_dir.name, 'wc', 'data_axs.json')).read(), old )
        def test_attach_then_save(self):
            key = self.temp_key('wc'); hello = Entry('hello', {'greeting': 'hi'}).call('attach', [], {'work_collection_key': key}); listed_before = Entry(storage_key=key).own_data()['_contained_entries']; hello.save(); hello.save(); self.assertEqual( (listed_before, Entry(storage_key=key).own_data()['_contained_entries'], self.kernel.call('byname', ['hello'], {'work_collection_key': key})['greeting']), ([], ['hello'], 'hi') )
        def test_attach_by_collection_name(self):
            key = self.temp_key('my_wc'); self.kernel.call('work_collection', [], {'work_collection_key': key}); self.assertEqual( Entry('x', {}).call('attach', ['my_wc'], {'work_collection_key': key}).save().storage_key(), os.path.join(os.path.realpath(key), 'x') )
        def test_attach_refusals(self):             self.assertEqual( [self.assertRaises(LookupError, Entry('x', {}).attach, name) for name in ('foo', 'no_such')], [None]*2 )
        def test_attached_saved_under_given_key(self):  # a named and an unnamed Entry, each saved under a key relative to the collection
            key = self.temp_key('wc'); entries = [ Entry(name, {}).call('attach', [], {'work_collection_key': key}).save(saved_as) for name, saved_as in (('hello', 'hello2'), (None, 'hello3')) ]; self.assertEqual( ([e.storage_key() for e in entries], [e.get_name() for e in entries], Entry(storage_key=key).own_data()['_contained_entries']), ([os.path.join(os.path.realpath(key), n) for n in ('hello2', 'hello3')], ['hello2', 'hello3'], ['hello2', 'hello3']) )
        def test_attached_unnamed_needs_key(self):  self.assertRaises( ValueError, Entry(None, {}).call('attach', [], {'work_collection_key': self.temp_key('wc')}).save )
        def test_attached_saved_elsewhere_listed_absolutely(self):
            elsewhere = self.temp_key('far'); entry = Entry('e', {}).call('attach', [], {'work_collection_key': self.temp_key('wc')}).save(elsewhere); self.assertEqual( (entry.storage_key(), entry.get_containing_collection().call('contains', [elsewhere])), (os.path.realpath(elsewhere), elsewhere) )
        def test_attach_stored_refused(self):       self.assertRaises( ValueError, self.kernel.call('byname', ['foo']).attach )
        def test_detach_keeps_directory(self):
            key = self.temp_key('wc'); hello = Entry('hello', {'g': 1}).call('attach', [], {'work_collection_key': key}).save(); path = hello.storage_key(); hello.detach(); self.assertEqual( (Entry(storage_key=key).own_data()['_contained_entries'], os.path.isdir(path), hello.storage_key(), hello.get_containing_collection()), ([], True, None, None) )
        def test_index_actions(self):
            collection = self.kernel.call('work_collection', [], {'work_collection_key': self.temp_key('wc')}); collection.call('add_contained', ['a']); collection.call('add_contained', [os.path.join(collection.storage_key(), 'a')]); collection.call('add_contained', ['b']); collection.call('remove_contained', ['a']); self.assertEqual( (Entry(storage_key=collection.storage_key()).own_data()['_contained_entries'], collection.call('contains', ['b'])), (['b'], 'b') )
        def test_contents_are_a_parameter(self):    self.assertEqual( (self.kernel.call('byname', ['foo'], {'_contained_entries': ['filesystem_storage_backend']}), self.kernel.call('byname', ['foo'], {'_contained_entries': ['core_collection']}).get_name()), (None, 'foo') )
        def test_nested_collection_searchable(self): self.assertEqual( self.kernel.call('byname', ['examples_collection']).call('byname', ['baz']).get_name(), 'baz' )
        def test_backends_found_by_name(self):      self.assertEqual( [self.kernel.call('byname', [n]) for n in ('filesystem_storage_backend', 'base_storage_backend')], [FILESYSTEM_STORAGE_BACKEND, BASE_STORAGE_BACKEND] )
        def test_bypath_gives_cached_entry(self):   self.assertIs( self.kernel.call('bypath', [os.path.join(KERNEL_PATH, 'core_collection', 'examples_collection', 'foo')]), self.kernel.call('byname', ['foo']) )
        def test_execute_from_kernel(self):         self.assertEqual( self.kernel.execute([ ['byname', 'baz'], ['get', 'foo_only'] ]), 'inherited from foo' )   # axs byname baz , get foo_only
        def test_execute_fresh_entry_pipeline(self):
            temp_dir = tempfile.TemporaryDirectory(); self.addCleanup(temp_dir.cleanup); path = os.path.join(temp_dir.name, 'hello'); self.kernel.execute([ ['fresh_entry', path], ['plant', ['message', 'Hello']], ['save'] ]); self.assertEqual( Entry(storage_key=path).own_data(), {'message': 'Hello'} )
        def test_identity_through_call(self):       self.assertEqual( (self.kernel.call('byname', ['foo']).call('storage_key', [], {'q': 1}), self.kernel.call('byname', ['foo']).call('get_containing_collection') is self.kernel.call('byname', ['examples_collection'])), (os.path.join(self.kernel.storage_key(), 'core_collection', 'examples_collection', 'foo'), True) )
        def test_promote_and_save(self):
            temp_dir = tempfile.TemporaryDirectory(); self.addCleanup(temp_dir.cleanup); self.kernel.call('byname', ['foo']).call('promote', [], {'x': 1}).save(os.path.join(temp_dir.name, 'promoted')); self.assertEqual( Entry(storage_key=os.path.join(temp_dir.name, 'promoted')).own_data(), {'x': 1, '_parent_names': ['foo']} )
        def test_pickle_struct(self):               self.assertEqual( pickle_struct([ self.kernel.call('byname', ['baz']), {'k': self.kernel}, (n for n in (1, 2)) ]),
                                                                      [ ['@', 'call_on', [None, 'byname', ['baz']]], {'k': ['@', 'call_on', [None, 'bypath', [self.kernel.storage_key()]]]}, [1, 2] ] )
        def test_pickle_override_as_real_entry(self): self.assertEqual( Entry(own_data={'q': 1}, parent_objects=[self.kernel.call('byname', ['baz'])], is_override=True).pickle_one(), ['@', 'call_on', [None, 'byname', ['baz']]] )
        def test_pickle_loads_anywhere(self):       # unpickled by any Entry, even one with no parents
            baz = self.kernel.call('byname', ['baz'])
            self.assertIs( Entry(own_data={ 'ref': baz.pickle_one() })['ref'], baz )
        def test_pickle_of_fresh_entry_nests(self):
            fresh = Entry(own_data={ 'x': 1, 'ref': self.kernel.call('byname', ['baz']) })
            again = Entry(own_data={ 'copy': fresh.pickle_one() })['copy']
            self.assertEqual( (again['x'], again.own_data()['ref'], again['ref'].get_name()), (1, ['@', 'call_on', [None, 'byname', ['baz']]], 'baz') )
        def test_pure_data_factorial(self):         self.assertEqual( [ self.kernel.call('byname', ['factorial']).call('get', ['factorial'], {'n': n}) for n in (0, 1, 5, 10) ], [1, 1, 120, 3628800] )
        def test_deliberate_bottomless_loop(self):  self.assertRaises( ValueError, self.kernel.call('byname', ['factorial']).call, 'get', ['bottomless'] )
        def test_kernel_from_any_entry(self):       self.assertIs( self.kernel.call('byname', ['baz']).call('kernel'), self.kernel )
        def test_kernel_from_an_expression(self):   self.assertEqual( Entry(own_data={'greeting': ['@', 'execute', [[ ['kernel'], ['byname', 'foo'], ['get', 'greeting'] ]]]})['greeting'], 'hello from foo' )
        def test_fresh_entry(self):
            fresh = self.kernel.call('fresh_entry', [], {'own_data': {'x': 1}}); self.assertEqual( (fresh['x'], fresh.storage_key(), fresh.own_functions()), (1, None, False) )
        def test_fresh_entry_saved(self):
            temp_dir = tempfile.TemporaryDirectory(); self.addCleanup(temp_dir.cleanup); self.kernel.call('fresh_entry', [os.path.join(temp_dir.name, 'hello')]).plant('message', 'Hello').save(); self.assertEqual( Entry(storage_key=os.path.join(temp_dir.name, 'hello')).own_data(), {'message': 'Hello'} )


    class TestParentsByName(unittest.TestCase):

        def setUp(self):
            """The real core_collection's temporary contents: baz (inside bar_collection) names foo as its parent.
            """
            self.kernel = kernel()
            self.foo, self.baz = self.kernel.call('byname', ['foo']), self.kernel.call('byname', ['baz'])

        def test_child_loaded_alone_finds_parent(self): self.assertEqual( (self.baz['foo_only'], self.baz['greeting']), ('inherited from foo', 'hello from baz') )
        def test_resolved_parent_is_cached(self):   self.assertIs( self.baz.parent_objects()[0], self.foo )
        def test_kernel_parent_stable(self):        self.assertEqual( [p.get_name() for p in self.kernel.parent_objects()], ['core_collection', 'git_repo'] )
        def test_missing_parent_raises(self):       self.assertRaises( LookupError, Entry(own_data={'_parent_names': ['no_such_entry']}).parent_objects )
        def test_override_never_resolves(self):     self.assertEqual( Entry(own_data={'_parent_names': ['bar_collection']}, parent_objects=[self.baz], is_override=True)['foo_only'], 'inherited from foo' )
        def test_constructor_conflict(self):        self.assertRaises( ValueError, Entry, None, {'_parent_names': ['bar_collection']}, [self.foo] )
        def test_constructor_agreement(self):       self.assertEqual( Entry(None, {'_parent_names': ['foo']}, [self.foo])['foo_only'], 'inherited from foo' )
        def test_names_set_last_win(self):
            kid = Entry(own_data={'x': 1}, parent_objects=[self.foo]); kid.plant('_parent_names', ['baz']); self.assertEqual( (kid['greeting'], kid.parent_objects()[0] is self.baz), ('hello from baz', True) )
        def test_objects_set_last_win(self):
            kid = Entry(own_data={'_parent_names': ['baz']}); kid.parent_objects(); kid.set_parent_objects([self.foo]); self.assertEqual( kid['greeting'], 'hello from foo' )
        def test_removing_names_removes_parents(self):
            kid = Entry(own_data={'_parent_names': ['foo']}); kid.parent_objects(); kid.pluck('_parent_names'); self.assertEqual( kid.parent_objects(), [] )
        def test_unnamed_parents_kept(self):
            anonymous = Entry(own_data={'q': 1}); kid = Entry(parent_objects=[anonymous]); self.assertEqual( (kid['q'], '_parent_names' in kid.own_data()), (1, False) )
        def test_cycle_by_names_refused(self):
            self.addCleanup(self.foo.pluck, '_parent_names'); self.foo.plant('_parent_names', ['baz']); self.assertRaises( ValueError, self.foo.parent_objects )

    if __name__ == '__main__':
        unittest.main(verbosity=2)
