"""axs04: the code of core_collection, inherited by every collection.

A collection is an Entry with _contained_entries in its own data: a list of the keys of the Entries it contains, in search order,
each relative to its own key or absolute (for the filesystem storage backend, paths, where ~ means the home directory).
An Entry's name comes from its key (its directory's name). Collections name core_collection as a parent to get this code.
The leading underscore keeps contents from being inherited: a collection's descendants do not appear to contain its Entries.
The kernel Entry is the root collection: its contents are the places where everything else is found.
"""

import re

import stored_entry
from param_source import is_expression, to_num_or_not_to_num, MISSING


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
            axs byname no_such_entry                                                 # => null
    """
    for candidate_entry in __entry__.call('walk'):
        if candidate_entry.get_name()==entry_name:
            return candidate_entry
    return None


CONDITION_SEPARATOR = re.compile(r',(?=(?:[^"]*"[^"]*")*[^"]*$)')     # a comma outside double quotes
VALUE_CONDITION     = re.compile(r'^([\w.\-]*\w)(!=|<=|>=|=|<|>|:)(.*)$')
PRESENCE_CONDITION  = re.compile(r'^([\w.\-]*\w)(!\.|\.|\+|-)$')
KIND_CONDITION      = re.compile(r'^(!)?(\+)?(\w+)$')
COMPUTED            = object()      # what a query finds where a value is an expression: it is not fired, so it matches nothing


def parsed_query(query):
    """Return the conditions of a query (a string of them separated by commas, or a list of them) as (key_path, operator, value) triples:
            key=value  key!=value  key<value  key>value  key<=value  key>=value     compared with the value stored there
            key:value       the list stored there contains the value
            key.  key!.     something is stored there, or nothing is
            key+  key-      what is stored there is true, or false (or nothing is stored)
            name  !name     the Entry is, or is not, a name: it has an Entry of that name among its ancestors
            +name  !+name   the Entry is, or is not, made with the preset of that name: it is among the Entry's own default presets (_mix),
                            or among the presets they combine (on the command line, a query that starts with +name starts with a comma: ,+name,
                            as a lone +name is a preset for the call itself; empty conditions match anything)
        A key may be a dotted path into a structure. Values are numbers if written as JSON writes them, and strings otherwise,
        or if in double quotes (see to_num_or_not_to_num()). Raises SyntaxError for anything else.
    """
    conditions = []
    for condition in ( query if type(query)==list else CONDITION_SEPARATOR.split(query) ):
        condition = str(condition)
        if not condition:
            continue
        value_match, presence_match, kind_match = VALUE_CONDITION.match(condition), PRESENCE_CONDITION.match(condition), KIND_CONDITION.match(condition)
        if value_match:
            conditions.append( (value_match.group(1), value_match.group(2), to_num_or_not_to_num(value_match.group(3))) )
        elif presence_match:
            conditions.append( (presence_match.group(1), presence_match.group(2), None) )
        elif kind_match:
            kind = 'made with' if kind_match.group(2) else 'is'
            conditions.append( (kind_match.group(3), 'not '+kind if kind_match.group(1) else kind, None) )
        else:
            raise SyntaxError(f"cannot understand the condition '{condition}' in the query {query!r}")
    return conditions


def stored_at_path(candidate_view, key_path):
    """Return what candidate_view (see seen_with_own_presets()) stores at a dotted key_path, inherited or merged as any lookup
        would find it, but never firing an expression: MISSING if nothing is stored there, COMPUTED if an expression stands on the way.
    """
    syllables = key_path.split('.')
    try:
        value = candidate_view._stored_value(syllables[0])
    except KeyError:
        return MISSING
    for syllable in syllables[1:]:
        if is_expression(value):
            return COMPUTED
        if type(value)==dict and syllable in value:
            value = value[syllable]
        elif type(value)==list and syllable.isdigit() and int(syllable) < len(value):
            value = value[ int(syllable) ]
        else:
            return MISSING
    return COMPUTED if is_expression(value) else value


def own_presets(candidate_entry):
    """Return the names of the presets candidate_entry is made with: its own default presets (_mix), and those they combine.
        An unknown preset or a combination that includes itself gives ValueError (see ActionSource.preset_layers()).
    """
    definitions = None
    def expanded(names, expanding):
        nonlocal definitions
        found = []
        for name in ( [names] if type(names)==str else names or [] ):
            definitions = candidate_entry.preset_definitions() if definitions is None else definitions
            if name not in definitions or name in expanding:
                raise ValueError(f"[{candidate_entry.get_name()}] cannot expand its preset '{name}'")
            found += [name] + ( expanded(definitions[name], expanding + [name]) if type(definitions[name])==list else [] )
        return found
    return expanded(candidate_entry.own_data().get('_mix'), [])


def seen_with_own_presets(candidate_entry):
    """Return candidate_entry as its own calls see it: with its own default presets (_mix) laid over it, if it has any.
    """
    view = candidate_entry
    for preset_data in candidate_entry.preset_layers( candidate_entry.own_data().get('_mix') ):
        view = type(candidate_entry)(own_data=preset_data, parent_objects=[view], is_override=True)
    return view


def condition_holds(value, operator, expected):
    """Return whether a value found by stored_at_path() satisfies a condition (see parsed_query()).
    """
    if value is COMPUTED:
        return False
    if operator=='=':   return value==expected
    if operator=='!=':  return value!=expected
    if operator==':':   return type(value)==list and expected in value
    if operator=='.':   return value is not MISSING and value is not None
    if operator=='!.':  return value is MISSING or value is None
    if operator=='+':   return value is not MISSING and bool(value)
    if operator=='-':   return value is MISSING or not bool(value)
    if value is MISSING or value is None:
        return False
    try:
        return { '<': value < expected, '>': value > expected, '<=': value <= expected, '>=': value >= expected }[operator]
    except TypeError:
        return False


def all_byquery(query, __entry__):
    """Return the list of Entries found by walk() that satisfy every condition of the query (see parsed_query()), in walk order,
        except that the kernel Entry (which is a shell and a git_repo too) comes last, so that the first match is something made with it.
        Values are looked up as stored, inherited and merged, and as the Entry's own default presets (_mix) make them,
        but no expression is fired (so a computed value matches nothing); an Entry is a name if that name is among its declared ancestors
        (not counting the Entry itself). An Entry whose presets cannot be applied matches nothing.
        The collection is walked once: ancestors are followed by the names it saw, and, walking from the kernel Entry,
        parents are found among them too, rather than by a walk of their own each (see stored_entry.NAMES_SEEN).

        Usage examples:
            axs all_byquery palette_base , __len__                                   # => 3
            axs all_byquery 'palette.,!palette_base' , __len__                       # => 2
            axs byquery palette.blue=#00f , get_name                                 # => palette_extra
            axs byquery palette_base,favourites:orange , get_name                    # => palette_mixed
            axs byquery ,+dark , get_name                                            # => palette_dark
            axs byquery palette.red=#800 , get_name                                  # => palette_dark
    """
    conditions  = parsed_query(query)
    candidates  = list( __entry__.call('walk') )
    names_seen  = {}
    for candidate_entry in candidates:
        names_seen.setdefault(candidate_entry.get_name(), candidate_entry)

    ancestor_names_memo = {}
    def ancestor_names(entry):
        if id(entry) not in ancestor_names_memo:
            ancestor_names_memo[id(entry)] = set()          # a cycle of names ends here
            names = set()
            for parent_name in ( entry.own_data().get('_parent_names') or [] ):
                names.add(parent_name)
                if parent_name in names_seen:
                    names |= ancestor_names( names_seen[parent_name] )
            ancestor_names_memo[id(entry)] = names
        return ancestor_names_memo[id(entry)]

    def satisfies(candidate_entry):
        view = None
        for key_path, operator, expected in conditions:
            if operator in ('is', 'not is'):
                if (key_path in ancestor_names(candidate_entry)) != (operator=='is'):
                    return False
            elif operator in ('made with', 'not made with'):
                if (key_path in own_presets(candidate_entry)) != (operator=='made with'):
                    return False
            else:
                view = view or seen_with_own_presets(candidate_entry)
                if not condition_holds( stored_at_path(view, key_path), operator, expected ):
                    return False
        return True

    def satisfies_or_not(candidate_entry):
        try:
            return satisfies(candidate_entry)
        except ValueError:          # presets that cannot be applied
            return False

    kernel_entry    = __entry__.call('kernel')
    candidates.sort( key=lambda candidate_entry: candidate_entry is kernel_entry )     # a stable sort: the rest keep their order
    from_kernel     = __entry__.real_entry() is kernel_entry
    if from_kernel:
        stored_entry.NAMES_SEEN.append(names_seen)
    try:
        return [ candidate_entry for candidate_entry in candidates if satisfies_or_not(candidate_entry) ]
    finally:
        if from_kernel:
            stored_entry.NAMES_SEEN.remove(names_seen)


def byquery(query, __entry__):
    """Return the first Entry found by walk() that satisfies every condition of the query (see all_byquery()), or None.

        Usage examples:
            axs byquery sample_index,contained_files.notes. , get_name               # => sample_tree
            axs byquery palette_base,no_such_key.                                    # => null
    """
    found = __entry__.call('all_byquery', [query])
    return found[0] if found else None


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
