#!/usr/bin/env python3

"""entry_creator: the parent of producers, Entries whose actions make new Entries (newborns) in the work collection.

    A producer tunes what it makes through these parameters, which a call can also give:
        newborn_entry_name      the newborn's name: a producer usually makes it from its parameters, as an expression
                                [ "@", "substitute", [ "greeting_for_#{who}#" ] ], which a call can replace by a plain name,
                                or change in place: --newborn_entry_name.@.pos_params.0='greeting_from_#{who}#'
        newborn_parent_names    the newborn's parents (not the producer: the producer is not what the newborn is)
        newborn_param_names     the parameters of the producing call copied into the newborn's data, with their values
        newborn_data            more data for the newborn, its values computed in the producing call: { "_mix": [ "@", "get", "version_name" ] }
        newborn_file_name       where the product lives inside the newborn (a relative path, or a list of its parts):
                                stored as the newborn's file_name, so that its get_path() leads to the product,
                                while the newborn's own files stay out of the product's way
    and its action asks for
        newborn_entry           the newborn itself, stored as soon as it is asked for, which claims its name (see claim_newborn()),
        newborn_entry_path      the path to the product inside it, ready for whatever will create the product,
    and calls discard_newborn() if making the product fails.
    Asked for again in the same process (say, by newborn_entry_path, or by a command the action runs), newborn_entry is the same Entry:
    making it changes the work collection, so the value cache alone could not keep it (see claim_newborn()).
"""


CLAIMED = {}    # (work collection's key, name) -> the newborn claimed under that name by this process


def claim_newborn(newborn_entry_name, newborn_parent_names, newborn_param_names, newborn_data=None, newborn_file_name=None, __entry__=None):
    """Make, store and list in the work collection a new Entry named newborn_entry_name, with newborn_parent_names as its parents,
        the values of newborn_param_names (as this call sees them; those without a value are left out), newborn_data, and newborn_file_name
        as its file_name, and return it. Storing it claims the name.
        Raises ValueError without a name, and FileExistsError if the work collection already has an Entry of that name,
        unless it is the newborn this process claimed under that name (and has not discarded): then that one is returned.

        Usage examples:
            axs byname entry_creator , claim_newborn --newborn_entry_name=little_one , get_name    # => little_one
    """
    if not newborn_entry_name:
        raise ValueError(f"[{__entry__.get_name()}] a newborn needs a name: give newborn_entry_name")
    kernel = __entry__.call('kernel')
    collection = kernel.call('work_collection')
    claim_key = ( collection.storage_key(), newborn_entry_name )
    if claim_key in CLAIMED:
        return CLAIMED[claim_key]
    if collection.call('contains', [newborn_entry_name]) is not None:
        raise FileExistsError(f"[{__entry__.get_name()}] the work collection already has an Entry named '{newborn_entry_name}'")

    own_data = { '_parent_names': list(newborn_parent_names) } if newborn_parent_names else {}
    for param_name in newborn_param_names:
        value = __entry__.get(param_name)
        if value is not None:
            own_data[param_name] = value
    own_data.update(newborn_data or {})
    if newborn_file_name:
        own_data['file_name'] = newborn_file_name
    CLAIMED[claim_key] = kernel.call('fresh_entry', [], { 'own_data': own_data }).attach().save(newborn_entry_name)
    return CLAIMED[claim_key]


def discard_newborn(newborn_entry):
    """Remove a newborn whose product could not be made, from the work collection and from storage (see remove()). Returns None.
    """
    CLAIMED.pop( ( newborn_entry.get_containing_collection().storage_key(), newborn_entry.get_name() ), None )
    newborn_entry.remove()
