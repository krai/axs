"""axs04: the godparent of every Entry stored in a MongoDB collection (named in mongodb_collection's godparent_keys).

Its functions work with an Entry's document, reaching every such Entry after all its declared ancestors, without appearing in its data.
"""


def db_location(__real_entry__):
    """Return where the Entry's document is: the server's uri, the database, the MongoDB collection, and the document's _id.
    """
    storage_backend = __real_entry__.storage_backend()
    return { 'uri': storage_backend['uri'], 'db_name': storage_backend['db_name'], 'collection_name': storage_backend['collection_name'],
             '_id': __real_entry__.storage_key() }
