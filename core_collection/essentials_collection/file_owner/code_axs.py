#!/usr/bin/env python3

"""file_owner: the parent of Entries whose files have talking names.

    An Entry names the files and directories it cares about in contained_files, each by its path relative to the Entry's
    product (its file_name, see get_path(); the Entry's own directory if it has none), as a relative path or a list of its parts.
    contained_files is usually kept in an index Entry, which products inherit, so naming one more file needs no new product;
    it is a merged parameter, so an index, a product, a preset or a call can add names with "contained_files+" without
    repeating the others, and remove one with null: a preset per version of the product's layout, say.
"""

import os


def rel_path_of(file_key, contained_files, file_name=None, __entry__=None):
    """Return the path of the file or directory named file_key in contained_files, relative to the Entry's directory
        (so including the product's file_name). Raises KeyError, listing the names known, if there is no such name.

        Usage examples:
            axs byname sample_tree , rel_path_of readme                              # => product/docs/readme.txt
            axs byname sample_tree , rel_path_of notes                               # => product/notes.txt
            axs byname sample_tree , rel_path_of numbers +v2                         # => product/data/numbers_v2.csv
    """
    if file_key not in contained_files:
        raise KeyError(f"[{__entry__.get_name()}] has no file named '{file_key}', only {list(contained_files)}")
    parts_of = lambda path: [] if path is None else ( list(path) if type(path)==list else [ path ] )   # a name, or a list of parts
    return os.path.join( *parts_of(file_name), *parts_of(contained_files[file_key]) )


def abs_path_of(file_key, __entry__):
    """Return the absolute path of the file or directory named file_key (see rel_path_of()).

        Usage examples:
            axs byname sample_tree , abs_path_of readme ,0 py:open , read , strip    # => Hello from the readme
    """
    return __entry__.call('get_path', [ __entry__.call('rel_path_of', [ file_key ]) ])


def missing_files(contained_files, __entry__):
    """Return the names in contained_files whose files or directories do not exist: say, after the product has changed.

        Usage examples:
            axs byname sample_tree , missing_files                                   # => ["manual"]
            axs byname sample_tree , missing_files +v2                               # => []
    """
    return [ file_key for file_key in contained_files if not os.path.exists( __entry__.call('abs_path_of', [ file_key ]) ) ]
