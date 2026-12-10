"""axs04: the godparent of every Entry stored by the filesystem storage backend, which keeps it in its own directory and names it
in godparent_keys (relative to itself).

Its functions work with an Entry's directory: they reach every Entry this backend stores, after all its declared ancestors
(see ParamSource.hierarchy_generator()), while never appearing in its _parent_names. An unsaved Entry does not have them, even if
its parents do. The Entry itself, or any of its declared ancestors, can redefine any of them.
"""

import os


def get_path(file_name=None, strict: bool = False, parent_recursion: bool = False, __real_entry__=None):
    """Return the directory of the stored Entry, or that directory joined with file_name (a relative name, or a list of its parts;
        an absolute name is returned as it is). With parent_recursion, an existing file_name is looked for in the Entry itself,
        then in its ancestors (in the order parameters are inherited), and the first one found is returned: so a parent's file can be
        overridden by a child, and is found from any of its descendants. Otherwise, or if nothing is found, the path inside the Entry
        itself is returned, even if it does not exist yet, so that it can be given to whatever will create it.
        With strict, FileNotFoundError is raised instead of returning a path that does not exist.

        Usage examples:
            axs byname foo , get_path
            axs byname foo , get_path data_axs.json --strict , __len__ , __gt__ 0                           # => true
            axs byname baz , get_path data_axs.json --parent_recursion , __eq__ "$(axs byname baz , get_path data_axs.json)"   # => true
    """
    entry_path = __real_entry__.storage_key()
    if entry_path is None:
        raise ValueError(f"[{__real_entry__.get_name()}] has no directory yet: it has never been stored")

    if file_name is None:
        found_path = entry_path
    else:
        if type(file_name)==list:
            file_name = os.path.join(*file_name)
        found_path = file_name if os.path.isabs(file_name) else None
        if found_path is None and parent_recursion:
            for ancestor in __real_entry__.hierarchy_generator():
                ancestor_path = ancestor.storage_key() if callable(getattr(ancestor, 'storage_key', None)) else None
                if ancestor_path and os.path.exists( os.path.join(ancestor_path, file_name) ):
                    found_path = os.path.join(ancestor_path, file_name)
                    break
        found_path = found_path or os.path.join(entry_path, file_name)

    if strict and not os.path.exists(found_path):
        raise FileNotFoundError(found_path)
    return found_path


def trim_path(input_path, __real_entry__):
    """Return input_path relative to the Entry's directory if it lies inside it, otherwise as it was given (a relative path
        is taken to be inside already).

        Usage examples:
            axs byname foo , trim_path "$(axs byname foo , get_path data_axs.json)"                       # => data_axs.json
            axs byname foo , trim_path /somewhere/else                                                  # => /somewhere/else
    """
    if not os.path.isabs(input_path):
        return input_path
    entry_path_with_separator = os.path.realpath( __real_entry__.storage_key() ) + os.path.sep
    real_input_path = os.path.realpath(input_path)
    return real_input_path[ len(entry_path_with_separator): ] if real_input_path.startswith(entry_path_with_separator) else input_path
