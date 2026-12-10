"""axs04: people_collection, an example MongoDB collection: a storage backend for the MongoDB collection people_collection
(in the database axs_collections at mongodb://localhost:27017/, see mongodb_collection's data), and an axs collection of its documents.

It has no functions of its own. Its cookbook follows: the life of one Entry, alice, stored as a document.
(The lines start with "$ " so that test_axs.sh does not run them: they need a MongoDB server. mongodb_collection's tests cover them.)

To see what is stored at any step, this one-liner needs only pymongo, not the MongoDB Shell:

    $ python3 -c "import pymongo; print(list(pymongo.MongoClient()['axs_collections']['people_collection'].find()))"

    Created, attached and saved; stored as { _id: 'alice', age: 42, _parent_names: [ 'foo' ] }:
    $ axs fresh_entry ---own_data='{"age": 42, "_parent_names": ["foo"]}' , attach people_collection , save alice    # => ["@", "call_on", [null, "byname", ["alice"]]]

    Loaded, with a value of her own, one inherited from foo (an Entry stored on the filesystem), and one from her godparent mongodb_entry:
    $ axs byname alice , get age                                             # => 42
    $ axs byname alice , get greeting                                        # => hello from foo
    $ axs byname alice , db_location                                         # => {"uri": "mongodb://localhost:27017/", "db_name": "axs_collections", "collection_name": "people_collection", "_id": "alice"}

    Updated; stored as { _id: 'alice', age: 43, _parent_names: [ 'foo' ] }, and loaded again by the next command:
    $ axs byname alice , plant age 43 , save                                 # => ["@", "call_on", [null, "byname", ["alice"]]]
    $ axs byname alice , get age                                             # => 43
    $ axs byname alice , entry_data                                          # => {"age": 43, "_parent_names": ["foo"]}

    Removed: the document is deleted, while the Entry lives on in memory only, so it is printed as a fresh Entry's expression:
    $ axs byname alice , remove                                              # => ["@", "call_on", [null, "fresh_entry", []], {"own_data": {"age": 43, "_parent_names": ["foo"]}}]
    $ axs byname alice                                                       # => null

The same, with the MongoDB Shell (installed separately from the server), if you have it:

    $ mongosh --quiet mongodb://localhost:27017/axs_collections --eval 'db.people_collection.find()'
    $ mongosh --quiet mongodb://localhost:27017/axs_collections --eval 'db.people_collection.findOne({_id: "alice"})'
"""
