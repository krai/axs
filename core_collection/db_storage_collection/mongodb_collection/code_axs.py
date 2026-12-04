"""axs04: a storage backend that keeps Entries as documents of a MongoDB collection, and is an axs collection of them at the same time.

An Entry stored here is a document whose _id is the Entry's key (and name), the rest of the document being the Entry's data.
Every child of this Entry is such a backend for the MongoDB collection named after it (collection_name), in the database db_name
on the server at uri; a child that also says "_contained_entries": [ "@", "list_keys" ] is an axs collection of its documents,
so that byname finds them (see core_collection's walk(), which stores them through contents_storage_backend, here the backend itself).
It provides no code: Entries stored here get their behaviour from their parents and from the godparent mongodb_entry.
If pymongo is missing or the server cannot be reached, the collection simply appears empty to lookups (after connect_timeout_ms, once).
Running this file as a script runs its tests against the server at uri, or skips them if there is none.
"""

import atexit

CLIENTS     = {}        # uri -> pymongo.MongoClient, opened once per process, closed when it ends
UNREACHABLE = set()     # the uris found unreachable, not tried again in this process


def mongo_collection(uri, db_name, collection_name, connect_timeout_ms):
    """Return the pymongo collection that holds this backend's documents.
    """
    import pymongo
    if uri not in CLIENTS:
        if not CLIENTS:
            atexit.register( lambda: [ client.close() for client in CLIENTS.values() ] )
        CLIENTS[uri] = pymongo.MongoClient(uri, serverSelectionTimeoutMS=connect_timeout_ms)
    return CLIENTS[uri][db_name][collection_name]


def canonical_key(storage_key):
    """Return the canonical form of a key: the document's _id, as a string.
    """
    return str(storage_key)


def name_from_key(storage_key):
    """Return the name an Entry stored under the key has by default: the key itself.
    """
    return storage_key


def resolve_key(storage_key, relative_path):
    """Return the key of a document listed by a collection stored under storage_key: documents are listed by their own keys.
    """
    return relative_path


def load_data(storage_key, __real_entry__):
    """Return the data of the document with the key, without its _id, or an empty dictionary if there is no such document.
    """
    document = __real_entry__.call('mongo_collection').find_one({ '_id': storage_key }) or {}
    document.pop('_id', None)
    return document


def save_data(storage_key, own_data: 'Inert', __real_entry__):
    """Write the data as the document with the key (expressions included, as they are), replacing any previous one, and return the key.
        The collection's contents have changed, so values computed from them are recomputed.
    """
    __real_entry__.call('mongo_collection').replace_one({ '_id': storage_key }, dict(own_data, _id=storage_key), upsert=True)
    __real_entry__.bump_data_version()
    return storage_key


def remove(storage_key, __real_entry__):
    """Delete the document with the key.
    """
    __real_entry__.call('mongo_collection').delete_one({ '_id': storage_key })
    __real_entry__.bump_data_version()


def list_keys(uri, __real_entry__):
    """Return the keys of all the documents, in their natural order: the contents of a collection that lists them this way.
        If pymongo is missing or the server cannot be reached, there are none.
    """
    if uri in UNREACHABLE:
        return []
    try:
        return [ document['_id'] for document in __real_entry__.call('mongo_collection').find({}, { '_id': 1 }) ]
    except Exception as error:      # ImportError, or any of pymongo's errors
        if type(error).__name__ in ('ImportError', 'ModuleNotFoundError', 'ServerSelectionTimeoutError', 'ConnectionFailure', 'AutoReconnect'):
            UNREACHABLE.add(uri)
            return []
        raise


if __name__ == '__main__':      # the tests, against the server at uri (skipped if pymongo is missing or there is no server)

    import importlib.util
    import os
    import sys
    import unittest
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))))     # the kernel's directory
    from stored_entry import kernel, Entry

    def server_or_skip(uri):
        try:
            import pymongo
            with pymongo.MongoClient(uri, serverSelectionTimeoutMS=1000) as client:
                client.server_info()
        except Exception as error:
            raise unittest.SkipTest(f"no MongoDB server at {uri}: {error}")

    class TestMongoDBCollection(unittest.TestCase):

        @classmethod
        def setUpClass(cls):
            """A MongoDB collection of a database of its own, as a child of mongodb_collection, emptied after each test.
            """
            cls.mongodb_collection = kernel().call('byname', ['mongodb_collection'])
            server_or_skip(cls.mongodb_collection['uri'])
            cls.db_name = f"axs04_test_{os.getpid()}"

        def setUp(self):
            self.people = Entry('test_people', {'db_name': self.db_name, '_contained_entries': ['@', 'list_keys']}, [self.mongodb_collection])
            self.addCleanup( lambda: self.people.call('mongo_collection').database.client.drop_database(self.db_name) )
            self.foo = kernel().call('byname', ['foo'])

        def new(self, name, own_data):
            return Entry(None, own_data, storage_backend=self.people).save(name)

        def document(self, name):
            return self.people.call('mongo_collection').find_one({'_id': name})

        def test_round_trip(self):                  self.new('alice', {'age': 42}); self.assertEqual( (self.document('alice'), Entry(storage_backend=self.people, storage_key='alice')['age']), ({'_id': 'alice', 'age': 42}, 42) )
        def test_expressions_stored_as_they_are(self): self.assertEqual( (self.new('calc', {'n': 5, 'twice': ['@', 'py:operator.mul', [], {'a': ['@', 'get', 'n'], 'b': 2}]})['twice'], self.document('calc')['twice']), (10, ['@', 'py:operator.mul', [], {'a': ['@', 'get', 'n'], 'b': 2}]) )
        def test_found_by_name(self):               self.people.call('byname', ['nobody']); self.new('bob', {'age': 7}); self.assertEqual( self.people.call('byname', ['bob'])['age'], 7 )    # saving invalidates the contents seen before
        def test_one_object_per_key(self):          self.new('carol', {}); self.assertIs( self.people.call('bykey', ['carol']), self.people.call('byname', ['carol']) )
        def test_remove(self):                      self.new('dave', {}).remove(); self.assertEqual( (self.document('dave'), self.people.call('byname', ['dave'])), (None, None) )
        def test_inherits_from_filesystem(self):    self.assertEqual( self.new('erin', {'_parent_names': ['foo']})['greeting'], 'hello from foo' )
        def test_godparent(self):
            frank = self.new('frank', {}); self.assertEqual( (frank.call('db_location')['collection_name'], frank.can('get_path'), self.people.can('get_path')), ('test_people', False, False) )
        def test_computed_contents_left_alone(self): self.people.call('add_contained', ['x']); self.assertEqual( self.people.own_data()['_contained_entries'], ['@', 'list_keys'] )
        def test_attach_to_people_collection(self):  # the real people_collection, in its real database, cleaned up afterwards
            name = f"axs04_test_{os.getpid()}"; person = Entry(None, {'age': 1}).call('attach', ['people_collection']).save(name); self.addCleanup(person.remove); self.assertEqual( (person.storage_backend().get_name(), kernel().call('byname', [name])['age']), ('people_collection', 1) )

    class TestUnreachableServer(unittest.TestCase):

        @unittest.skipIf(importlib.util.find_spec('pymongo') is None, "pymongo is not installed")
        def test_appears_empty(self):               # no server listens on port 1
            nowhere = Entry('nowhere', {'uri': 'mongodb://localhost:1/', 'connect_timeout_ms': 100, '_contained_entries': ['@', 'list_keys']}, [kernel().call('byname', ['mongodb_collection'])]); self.assertEqual( (nowhere.call('list_keys'), nowhere.call('byname', ['anyone'])), ([], None) )

    unittest.main(verbosity=2)
