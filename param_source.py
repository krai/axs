#!/usr/bin/env python3

"""axs04: a minimal, non-persistent container of parameters.

Running this file as a script runs the tests of its Python API.
"""

import functools
import re
import sys
from copy import deepcopy


EXPRESSION_MARKER = '@'      # an expression is a list [ '@', action_name, pos_params, named_params ], the last two optional
EXPRESSION_PARTS  = { 'action_name': '1', 'pos_params': '2', 'named_params': '3' }

def is_expression(value):
    """Return whether a value is an expression: a list whose first element is the marker '@' (see ParamSource).
    """
    return type(value)==list and len(value)>0 and value[0]==EXPRESSION_MARKER


class Inert:
    """Annotate a parameter of an action with Inert to have it receive its value as stored, with no expression in it fired:
        for actions that interpret data later (execute's pipeline) or store it (plant's values).
    """


def split_key_path(key_path):
    """Turn a key path given as a dot-separated string or as a list into a new list of keys.
        After a key '@' (the expression itself, unfired), the next key may name a part of the expression
        instead of giving its index: action_name, pos_params or named_params stand for 1, 2 and 3.
    """
    key_path = key_path.split('.') if type(key_path)==str else list(key_path)
    for position in range(1, len(key_path)):
        if key_path[position-1]==EXPRESSION_MARKER and key_path[position] in EXPRESSION_PARTS:
            key_path[position] = EXPRESSION_PARTS[ key_path[position] ]
    return key_path


def looks_like_index(key_syllable):
    """Return whether a key addresses a position in a list: an int, or a string of digits (as keys from the command line are).
    """
    return type(key_syllable)==int or ( type(key_syllable)==str and key_syllable.isdigit() )


def new_container(next_key_syllable):
    """Return the empty structure to create for a missing level, judging by the key that will address into it:
        an expression with empty slots for '@', a list for a position, a dictionary otherwise (including when no key follows).
    """
    if next_key_syllable==EXPRESSION_MARKER:
        return [ EXPRESSION_MARKER, None, [], {} ]
    return [] if next_key_syllable is not None and looks_like_index(next_key_syllable) else {}


def fill_expression_slots(expression):
    """Give the parameter slots of an expression their known types where padding has left None:
        slot 2 (pos_params) becomes a list, slot 3 (named_params) a dictionary.
    """
    for slot, empty_structure in ( (2, []), (3, {}) ):
        if len(expression) > slot and expression[slot] is None:
            expression[slot] = empty_structure


def index_into(struct_ptr, key_syllable, vivify=False):
    """Return the index under which key_syllable addresses struct_ptr: an integer for lists, a string otherwise
        (dictionary keys are strings, in line with parameter names). With vivify set, a list that is too short
        for the index is padded with None.
    """
    if type(struct_ptr)!=list:
        return str(key_syllable)
    index = int(key_syllable)
    if vivify and index >= len(struct_ptr):
        struct_ptr.extend( [None] * (index - len(struct_ptr) + 1) )
    return index


def augment_value(orig_value, diff):
    """Return a new value combining orig_value with diff, leaving both unchanged:
        a dictionary is topped up with another dictionary, a list gets a non-list element appended
        or another list concatenated, strings are concatenated and numbers are added.
        A missing original (None) is simply replaced by diff.
    """
    if orig_value is None:
        return diff
    elif type(orig_value)==dict and type(diff)==dict:
        return { **orig_value, **diff }
    elif type(orig_value)==list:
        return orig_value + (diff if type(diff)==list else [ diff ])
    try:
        return orig_value + diff
    except TypeError:
        raise TypeError(f"Cannot augment a {type(orig_value).__name__} with a {type(diff).__name__}") from None


MISSING = object()          # nothing at all, as opposed to None
FIRING_STACK = []   # one frame per inert expression being computed: [ (id of its holder, name), cache owner, dependencies ]

JSON_NUMBER = re.compile(r'-?(0|[1-9][0-9]*)(\.[0-9]+)?([eE][+-]?[0-9]+)?$')     # what JSON calls a number, and nothing else


def to_num_or_not_to_num(text):
    """Convert text into an int or a float if it is written as JSON writes a number (an optional minus, digits without leading zeros,
        an optional fraction and exponent), so that what is typed, stored and printed agree: 5, -3, 2.5 and 1e3 are numbers,
        while 007, 1_000, +5, .5, nan and infinity stay strings. Text in double quotes stays a string, without the quotes
        (say, a version "1.10" that 1.1 would spoil).

        Usage examples:
            axs noop --,=5,-3,2.5,1e3                                                # => [5, -3, 2.5, 1000.0]
            axs noop --,=007,1_000,+5,.5,nan,infinity                                # => ["007", "1_000", "+5", ".5", "nan", "infinity"]
            axs noop --,=1.10,'"1.10"'                                               # => [1.1, "1.10"]
    """
    if len(text)>1 and text.startswith('"') and text.endswith('"'):
        return text[1:-1]
    match = JSON_NUMBER.match(text)
    if not match:
        return text
    return int(text) if not (match.group(2) or match.group(3)) else float(text)


def laid_over(top, bottom, none_removes=False):
    """Return top laid over bottom, both left unchanged: where top is a dictionary, its keys are added to bottom's (if bottom is one),
        dictionaries under the same key being laid over each other the same way, one level down; anything else in top wins.
        A missing top (MISSING) leaves bottom as it is. With none_removes (for a top-up, "name+"), a key whose value in top is None
        is removed instead; without it (for the union of parents' contributions), None is a value like any other. A value in top
        with no counterpart in bottom is taken as written, so the Nones inside it stay (they may be meant for a later top-up,
        as in a preset's "contained_files+").
    """
    if top is MISSING:
        return bottom
    if type(top)!=dict or ( type(bottom)!=dict and not none_removes ):
        return top
    result = dict(bottom) if type(bottom)==dict else {}
    for key, value in top.items():
        if value is None and none_removes:
            result.pop(key, None)
        elif key in result:
            result[key] = laid_over(value, result[key], none_removes)
        else:
            result[key] = value             # nothing to lay it over: kept as written, any None deeper in it too
    return result


def versioned(provider_object):
    """Return the pair (provider_object, its data version), or (None, None) when nothing provides a parameter.
    """
    return ( provider_object, provider_object.data_version if provider_object is not None else None )


def record_dependency(asking_object, param_name, signature):
    """Note, for the inert expression currently being computed (if any), that asking_object looked up param_name
        and found what signature says (see ParamSource._lookup()): its provider (None if nowhere) at its current data version,
        or, for a merged parameter, its first provider with the data versions of every layer that took part.
    """
    if FIRING_STACK:
        FIRING_STACK[-1][2].append( (asking_object, param_name, signature) )


def dependencies_still_hold(dependencies):
    """Return whether every recorded lookup (see record_dependency()), repeated by the object that made it,
        would still find the same provider at the same data version.
    """
    return all( asking_object._lookup(param_name)[2]==recorded for asking_object, param_name, recorded in dependencies )


def on_real_entry(method):
    """Decorate a method so that, called on an override, it acts on real_entry() instead: edits and questions of identity
        always concern the real object. The method's result is that of the real object, so a method returning self returns it.
        The decorated method keeps the original's signature (functools.wraps), so argument filling still sees its parameters.
    """
    @functools.wraps(method)
    def on_real_entry_wrapper(self, *args, **kwargs):
        return method(self.real_entry(), *args, **kwargs)
    return on_real_entry_wrapper


class ParamSource:
    """An object of ParamSource class is a non-persistent container of parameters with an ordered list of parent objects.

        A parameter missing from an object's own data is looked up in its ancestors (see hierarchy_generator()),
        except for parameters whose names start with '_', which are never inherited.
        Writing (__setitem__(), plant(), pluck()) always targets the object's own data at the top level,
        so a value set on a child shadows the inherited one without changing the parent.

        A parameter stored as "name+" adds to what its object inherits instead of replacing it (see _contribution()), as '+' does
        in a call: a dictionary is laid over the union of what the parents contribute, the earlier parent winning where two contribute
        the same key, with None removing a key; a list is appended to the parents' lists, joined in parent order (so a list read as
        a search path, earliest first, gets the most general entries first); a string or a number is added to the first contributing
        parent's value. "name+": {} (or []) joins the parents without adding anything. An ancestor reached in several ways contributes
        once. The first object in the hierarchy that has "name" or "name+" decides, so where neither is said, nothing is merged at that
        level; a plain "name" replaces whatever its own line would contribute (but not a sibling's). Presets and calls can add the same way.
        get() and dig() give the merged value as a new structure.

        Explicit edits of an inherited parameter (plant() or pluck() below its top level, augmenting it with '+',
        or dig() with vivify) first store a deep copy of the whole parameter in own data (see own_value()),
        so they never change the parent.

        An override (created with is_override=True) is a transient layer on top of exactly one parent, used to hold
        the parameters of a call. Its data is fixed when it is created. Lookups through it see its data first.
        Edits made through it (__setitem__(), plant(), pluck(), own_value(), dig() with vivify) and questions of identity
        (get_name(), entry_data()) concern the nearest non-override object underneath (see real_entry() and on_real_entry()),
        although within the override an edited parameter stays shadowed by the override's own value.
        own_data() is the exception: it is the data of the very object it is called on, so on an override, that override's data.
        Parameters whose names start with '_' are looked up through overrides, down to and including that object.

        Any value in stored data can be an expression: a list [ '@', action_name, pos_params, named_params ], the last two optional.
        It stays inert until its value is reached (by name, by path, or as an argument), and is then fired on the asking object,
        every expression inside a reached value included. Values computed by firing are taken as they are. A key '@' in a path
        reaches the expression itself, unfired: dig('volume.@.named_params'). Parameters annotated Inert receive values unfired.

        BEWARE: values are returned by reference, and edits made directly on them are not tracked. Appending to
        or otherwise changing a value obtained from __getitem__(), get() or dig() changes it wherever it lives:
        if it was inherited, the change is seen by the parent and all its other descendants. To edit such a value
        for this object only, take a private copy first:
            obj.own_value('greek').append('beta')

        Values computed by firing inert expressions are cached in the object that asked for them (see computed_values),
        together with every lookup made while computing them. A cached value is reused only while all those lookups would still find
        the same providers unchanged: each object keeps a data version, increased by every edit made through its methods.
        BEWARE: edits made directly on returned values or on own_data() dictionaries bypass the data versions, so cached values
        that depend on them may become stale.
    """

    def __init__(self, name=None, own_data=None, parent_objects=None, is_override=False):
        """Create a container with an optional name, an optional dictionary of own data and an optional list of parent objects.
            An object without a name is anonymous; an object without data starts empty; an object without parents has none.
            With is_override set, the object becomes an override, which must have exactly one parent.
        """
        self.name = name
        self.is_override_flag = False
        self.data_version = 0
        self.computed_values = {}       # param_name -> (value, dependencies), see fire_inert_expression()
        self.set_own_data( own_data )
        parent_objects = list(parent_objects or [])
        for parent_object in parent_objects:
            if not isinstance(parent_object, ParamSource):
                raise TypeError(f"[{name}] parent objects should be ParamSource objects, got {type(parent_object).__name__}")
        if is_override and len(parent_objects)!=1:
            raise ValueError(f"[{name}] an override must have exactly one parent, got {len(parent_objects)}")
        self.parent_objects_cache = parent_objects
        self.is_override_flag = bool(is_override)


    @on_real_entry
    def get_name(self):
        """Read-only access to the name. Anonymous objects return None.

            Usage examples:
                axs byname baz , get_name                                                # => baz
        """
        return self.name


    def set_own_data(self, own_data: Inert = None):
        """Replace this object's own data with the given dictionary, or with an empty one if None is given.
            The dictionary is held by reference, not copied. The data of an override cannot be replaced after its creation.
            Returns the object itself, so that calls can be chained.
        """
        if self.is_override():
            raise TypeError(f"[{self.get_name()}] the data of an override cannot be replaced after its creation")
        if own_data is None:
            own_data = {}
        elif type(own_data)!=dict:
            raise TypeError(f"[{self.get_name()}] own_data should be a dictionary, got {type(own_data).__name__}")

        self.own_data_cache = own_data
        self.bump_data_version()
        return self


    def bump_data_version(self):
        """Note that this object's data or parents have changed, so that cached values depending on them are recomputed.
        """
        self.data_version += 1


    def own_data(self):
        """Return the dictionary of this object's own data, by reference.

            Usage examples:
                axs own_data --alpha=1 --beta=2                                          # => {"alpha": 1, "beta": 2}
                axs byname baz , own_data --xyz=1                                        # => {"xyz": 1}
        """
        return self.own_data_cache


    @on_real_entry
    def entry_data(self):
        """Return the own data of the real object (see real_entry()), even when called on an override, by reference.

            Usage examples:
                axs byname baz , entry_data                                              # => {"_parent_names": ["foo"], "greeting": "hello from baz"}
        """
        return self.own_data()


    @on_real_entry
    def entry_parents(self):
        """Return the parent objects of the real object (see real_entry()), even when called on an override,
            whose own parent_objects() is just the object it covers. The command line prints each parent Entry
            as the expression that would load it (see pickle_struct()), but within a pipeline it is the Entry itself.

            Usage examples:
                axs byname baz , entry_parents                                           # => [["@", "call_on", [null, "byname", ["foo"]]]]
                axs byname baz , entry_parents , __getitem__ 0 , get greeting            # => hello from foo
        """
        return self.parent_objects()


    def promote(self):
        """Return a new object of the real object's kind, neither an override nor stored, holding everything that the override
            layers it is called on contributed: their data merged (deep copies, inner layers winning), with real_entry() as its parent.
            It can then be edited and saved like any other object. Called on an object that is not an override, it has no data of its own.

            Usage examples:
                axs byname baz , promote --x=1 , entry_data                              # => {"x": 1, "_parent_names": ["baz"]}
                axs byname baz , promote --x=1 , get foo_only                            # => inherited from foo
        """
        real_entry     = self.real_entry()
        merged_data     = {}
        for layer in reversed([ layer for layer in self.override_chain_generator() if layer.is_override() ]):
            merged_data.update( deepcopy(layer.own_data()) )
        return type(real_entry)(own_data=merged_data, parent_objects=[real_entry])


    def noop(self, arg):
        """Return its own single argument (handy at the start of a pipeline, or for echoing a value).

            Usage examples:
                axs noop 42                                                              # => 42
                axs noop --arg,=alpha,beta                                               # => ["alpha", "beta"]
        """
        return arg


    def parent_objects(self):
        """Return the list of this object's parent objects, in order of priority.
        """
        return self.parent_objects_cache


    @on_real_entry
    def set_parent_objects(self, parent_objects):
        """Replace this object's parents (on an override, those of real_entry() instead), refusing any change that would create a cycle.
            Keeps the data truthful: _parent_names in own data becomes the list of the new parents' names if they all have one,
            and is removed otherwise. Whatever was set last, names or objects, decides.
            Returns the object itself, so that calls can be chained.
        """
        parent_objects = list(parent_objects)
        for parent_object in parent_objects:
            if not isinstance(parent_object, ParamSource):
                raise TypeError(f"[{self.get_name()}] parent objects should be ParamSource objects, got {type(parent_object).__name__}")
            if any( ancestor is self for ancestor in parent_object.hierarchy_generator() ):
                raise ValueError(f"[{self.get_name()}] cannot have [{parent_object.get_name()}] as a parent: that would create a cycle")

        self.parent_objects_cache = parent_objects
        parent_names = [ parent_object.get_name() for parent_object in parent_objects ]
        if None in parent_names:
            self.own_data().pop('_parent_names', None)
        else:
            self.own_data()['_parent_names'] = parent_names
        self.bump_data_version()
        return self


    def is_override(self):
        """Return whether this object is an override (a transient layer holding a call's parameters).
        """
        return self.is_override_flag


    def override_chain_generator(self):
        """Yield this object and, while the yielded object is an override, the one parent underneath it,
            ending with the first object that is not an override (see real_entry()).
        """
        source_object = self
        yield source_object
        while source_object.is_override():
            source_object = source_object.parent_objects()[0]
            yield source_object


    def real_entry(self):
        """Return the nearest object that is not an override: this object itself, unless it is an override.

            Usage examples:
                axs byname baz , real_entry                                              # => ["@", "call_on", [null, "byname", ["baz"]]]
        """
        for source_object in self.override_chain_generator():
            pass
        return source_object


    def hierarchy_generator(self):
        """Yield this object followed by its ancestors: first every declared ancestor, in depth-first, left-to-right order
            (see parent_objects()), then this object's own godparents (see godparent_objects()), each with its declared ancestors.
            Ancestors' godparents are never visited: a godparent serves the Entry it belongs to (say, the one stored by its backend).
            So any declared ancestor can redefine what a godparent provides, and godparents are only found once a lookup
            gets past every declared ancestor. A declared ancestor reachable through several parents is visited more than once,
            which is harmless for lookups, as they stop at the first object that has the parameter.
        """
        # DESIGN DECISION: depth-first order, as in axs 0.2. It differs from C3 (Python's own method resolution order)
        #   only for diamonds: with D(B, C), B(A) and C(A), depth-first visits A before C, so a parameter defined
        #   in both A and C is taken from A. C3 would give D, B, C, A; it is short to implement, but refuses some
        #   hierarchies and needs a cached order (which brings invalidation problems once parents can change).
        #   This order will also apply to methods once Entries have code. test_depth_first_order_in_diamond pins it.
        visited = []
        for ancestor in self._declared_hierarchy_generator():
            visited.append(ancestor)
            yield ancestor
        for godparent in self.godparent_objects():
            if not any(godparent is known for known in visited):
                visited.append(godparent)
                yield from godparent._declared_hierarchy_generator()


    def _declared_hierarchy_generator(self):
        """Yield this object followed by its declared ancestors, depth first (see hierarchy_generator()).
        """
        yield self
        for parent_object in self.parent_objects():
            yield from parent_object._declared_hierarchy_generator()


    def godparent_objects(self):
        """Return the godparents of this object: here none; an Entry gets them from its storage backend (see Entry.godparent_objects()).
        """
        return []


    @on_real_entry
    def own_value(self, param_name):
        """Make sure a parameter lives in own data before it is edited in place: if it is only inherited,
            store a deep copy of the inherited value in own data.
            Returns the parameter's value from own data, by reference and safe to edit in place,
            or None if the parameter is missing everywhere. On an override, this is done in real_entry() instead.

            Usage examples:
                axs byname baz , own_value foo_only                                      # => inherited from foo
        """
        param_name = str(param_name)
        own_data = self.own_data()
        if param_name not in own_data:
            try:
                own_data[param_name] = deepcopy( self._stored_value(param_name) )      # expressions are copied, not fired
                self.bump_data_version()
            except KeyError:
                return None
        return own_data[param_name]


    def __getitem__(self, param_name):
        """Return the value of a parameter from the first object in the hierarchy that has it (see provider_of()),
            with any expressions in it fired on this object (see _resolved()); a value without expressions is returned by reference.
            If that object has it as "name+", the value is merged (see _contribution()), and returned as a new structure.
            Parameters whose names start with '_' are only looked up in this object's own data, and through overrides
            (see override_chain_generator()). Parameter names are converted to strings. Raises KeyError if the parameter is missing.
        """
        param_name          = str(param_name)
        value, provider     = self._stored_value(param_name, with_provider=True)
        merged              = param_name not in provider.own_data()
        return self._resolved( value, None if merged else param_name, None if merged else provider )


    def _stored_value(self, param_name, with_provider=False):
        """Return the value of a parameter as stored, with no expression in it fired: by reference, unless it is merged
            (stored as "name+" in the first object that has it), in which case it is put together (see _contribution()).
            With with_provider set, returns the pair (value, provider). Raises KeyError if the parameter is missing.
        """
        param_name                  = str(param_name)
        provider, value, signature  = self._lookup(param_name)
        record_dependency(self, param_name, signature)
        if value is MISSING:
            raise KeyError(param_name)
        return (value, provider) if with_provider else value


    def _lookup(self, param_name):
        """Return what a lookup of param_name finds, as the triple (provider, value as stored or MISSING, signature): the signature,
            which says whether a cached value still holds (see dependencies_still_hold()), is the provider with its data version,
            or, for a merged parameter, the provider with the data versions of every layer that took part.
        """
        provider = self.provider_of(param_name)
        if provider is None:
            return None, MISSING, versioned(None)
        if param_name in provider.own_data():
            return provider, provider.own_data()[param_name], versioned(provider)
        contributors = []
        value = provider._contribution(param_name, contributors)
        return provider, value, ( provider, tuple( versioned(contributor) for contributor in contributors ) )


    def _contribution(self, param_name, contributors):
        """Return what this object contributes to a merged parameter, as stored, or MISSING: its own "name" (which hides whatever
            lies beneath it), or its "name+" added to what its parents contribute, or, saying neither, the contribution of its first
            parent that has one. What "name+" does depends on its own type, as '+' does in a call (see augment_value()):
                a dictionary is laid over the union of the parents' dictionaries, the earlier parent winning (see laid_over()),
                a list is appended to the parents' lists, joined in parent order,
                a string or a number is added to the first contributing parent's value only (as a plain lookup would find it).
            Parents are searched depth first, as lookups do, but only through overrides for names starting with '_'.
            Every object that has a say is added to contributors, and contributes only once, however many ways it is reached
            (so a common ancestor in a diamond is not counted twice). Raises TypeError if "name+" cannot be added to what is inherited,
            which includes an inherited expression (its value is only known once it is computed) and a "name+" that is one.
        """
        if any( self is contributor for contributor in contributors ):
            return MISSING
        own_data = self.own_data()
        if param_name in own_data:
            contributors.append(self)
            return own_data[param_name]
        parents = self.parent_objects() if self.is_override() or not param_name.startswith('_') else []
        contributions = ( parent_object._contribution(param_name, contributors) for parent_object in parents )
        if param_name + '+' not in own_data:
            return next( (contribution for contribution in contributions if contribution is not MISSING), MISSING )

        contributors.append(self)
        top_up = own_data[param_name + '+']
        if is_expression(top_up):
            raise TypeError(f"[{self.get_name()}] {param_name}+ is an expression: only stored values can be added to what is inherited")
        if type(top_up) not in (dict, list):
            inherited = next( (contribution for contribution in contributions if contribution is not MISSING), None )
            return augment_value(inherited, top_up)
        inherited = [ contribution for contribution in contributions if contribution is not MISSING ]
        if any( is_expression(contribution) for contribution in inherited ):
            raise TypeError(f"[{self.get_name()}] the {param_name} it inherits is an expression, whose value is only known once it is computed: it cannot be added to")
        if any( type(contribution)!=type(top_up) for contribution in inherited ):
            raise TypeError(f"[{self.get_name()}] cannot add a {type(top_up).__name__} to an inherited {param_name} of another type")
        if type(top_up)==list:
            return sum(inherited, []) + top_up
        union = MISSING
        for contribution in inherited:
            union = laid_over(union, contribution)
        return laid_over(top_up, union, none_removes=True)


    def _resolved(self, value, path=None, holding_object=None):
        """Return value with every expression in it fired on this object, the value an expression returns being taken as it is.
            path and holding_object say where value is stored (so that results can be cached); without them nothing is cached.
            A list or dictionary without expressions is returned as it is, by reference.
        """
        if is_expression(value):
            return self.fire_inert_expression(path, value, holding_object)
        if type(value) in (list, dict):
            keys        = range(len(value)) if type(value)==list else list(value)
            resolved    = { key: self._resolved(value[key], None if path is None else f"{path}.{key}", holding_object) for key in keys }
            if any( resolved[key] is not value[key] for key in keys ):
                return [ resolved[key] for key in keys ] if type(value)==list else resolved
        return value


    def provider_of(self, param_name):
        """Return the first object in the hierarchy (as __getitem__() searches it) whose own data has the parameter,
            either as "name" or as "name+" (merged, see _contribution()), or None.
        """
        param_name = str(param_name)
        for source_object in ( self.override_chain_generator() if param_name.startswith('_') else self.hierarchy_generator() ):
            own_data = source_object.own_data()
            if param_name in own_data or param_name + '+' in own_data:
                return source_object
        return None


    def fire_inert_expression(self, path, expression, holding_object):
        """Compute the value of an expression. Only an ActionSource can fire expressions, so here this is an error.
        """
        raise TypeError(f"[{self.get_name()}] cannot compute '{path}' from an expression: only an ActionSource can fire them")


    def substitute(self, input_structure, times=1):
        """Replace the parameter anchors #{key.path}# in the given structure by the values found at those key paths (see dig()),
            looked up through this object, so on a call's override the call's parameters take part. A string that is exactly one anchor
            becomes the value itself, keeping its type; in any other string, each anchor is replaced by the value as a string.
            Lists and dictionaries are substituted element by element, keys included, except that ["AS#IS", x] stands for x itself.
            A missing value gives None. times repeats the whole substitution, for anchors that substitution itself produces.

            Usage examples:
                axs substitute "Hello, #{mate}#!" --mate=world                           # => Hello, world!
                axs substitute '#{greek.1}#' --greek,=alpha,beta                         # => beta
                axs byname pyramid , substitute '#{height}#' , __add__ 1                 # => 7
                axs byname pyramid , substitute 'area #{base_area}#, volume #{volume}#'  # => area 6.0, volume 12.0
        """
        whole_anchor    = re.compile( r'^#\{([\w.@]+)\}#$' )
        some_anchor     = re.compile( r'#\{([\w.@]+)\}#' )

        def substitute_scalar(template):
            whole_match = whole_anchor.match(template)
            if whole_match:
                return self.dig( whole_match.group(1), safe=True )
            return some_anchor.sub( lambda anchor_match: str( self.dig(anchor_match.group(1), safe=True) ), template )

        def substitute_once(structure):
            if type(structure)==list:
                if len(structure)==2 and structure[0]=='AS#IS':
                    return structure[1]
                return [ substitute_once(element) for element in structure ]
            elif type(structure)==dict:
                return { substitute_once(key): substitute_once(value) for key, value in structure.items() }
            elif type(structure)==str:
                return substitute_scalar(structure)
            return structure

        for _ in range(times):
            input_structure = substitute_once(input_structure)
        return input_structure


    def get(self, param_name, default_value=None):
        """A safe wrapper around __getitem__(): returns default_value if the parameter is missing.

            Usage examples:
                axs byname baz , get greeting                                            # => hello from baz
                axs byname baz , get foo_only                                            # => inherited from foo
                axs byname baz , get greeting --greeting=hi                              # => hi
                axs get xyz --xyz=123                                                    # => 123
                axs byname baz , get missing 42                                          # => 42
        """
        try:
            return self.__getitem__(param_name)
        except KeyError:
            return default_value


    @on_real_entry
    def __setitem__(self, param_name, param_value):
        """Set a parameter's value in this object's own data, shadowing any inherited value (on an override, in real_entry() instead).
            Parameter names are converted to strings.
        """
        self.own_data()[ str(param_name) ] = param_value
        self.bump_data_version()


    def dig(self, key_path, safe=False, safe_value=None, vivify=False, next_key=None):
        """Traverse a path of keys into a parameter's internal structure and return what is found there.
            The path is a dot-separated string or a list of keys; its first key names the parameter, which may be inherited.
            Numeric keys index into lists. An expression on the path is fired when the path goes through it, and so is any
            expression in the value reached (see _resolved()); a key '@' instead reaches the expression itself, as stored, and
            the rest of the path stays within stored data (see split_key_path() for naming its parts).
            If the path cannot be traversed, raises the underlying error, or returns safe_value when safe is set.
            With vivify set, nothing is fired and the path is created as it is traversed (going through an expression without '@'
            is an error, as its value cannot be edited): a missing level or a None placeholder becomes an expression with empty slots
            if the key that follows it is '@', an empty list if it is a position, and an empty dictionary otherwise (next_key is
            the key that will follow the path, if the caller knows it); lists that are too short are padded with None, an expression's
            parameter slots getting their known types. An inherited parameter is first copied into own data (see own_value()).
            On an override, a vivifying dig() is done in real_entry() instead.

            Usage examples:
                axs dig greek.2 --greek,=alpha,beta,gamma                                # => gamma
                axs dig greek.5 --greek,=alpha,beta --safe                               # => null
                axs byname pyramid , dig volume.@.action_name                            # => pyramid_volume
                axs byname pyramid , dig base_area.@.named_params --base_area.@.named_params.a=5   # => {"a": 5}
                axs byname palette_extra , get palette                                  # => {"red": "#f00", "blue": "#00f"}
                axs byname palette_mixed , dig palette.orange                            # => #f80
        """
        if vivify and self.is_override():
            return self.real_entry().dig(key_path, safe=safe, safe_value=safe_value, vivify=True, next_key=next_key)
        try:
            return self._walk_path(key_path, 'editing' if vivify else 'reading', vivify, next_key)
        except (KeyError, IndexError, ValueError, TypeError):
            if safe:
                return safe_value
            raise


    def _walk_path(self, key_path, mode, vivify=False, next_key=None):
        """The traversal behind dig(). In 'reading' mode, expressions on the path and in the value reached are fired;
            in 'editing' mode (used by plant() and pluck()) everything stays as stored, and going through an expression needs '@'.
        """
        key_path    = split_key_path(key_path)
        following   = key_path[1:] + [ next_key ]       # the key that will address into each level
        path        = str(key_path[0])
        if vivify and self.own_value(path) is None:     # a vivifying walk is an edit, so it must only ever reach own data
            self.__setitem__( path, new_container(following[0]) )
        holding_object  = self.provider_of(path)
        if holding_object is not None and path not in holding_object.own_data():
            holding_object = None                       # merged: put together anew, so nothing computed in it is cached there
        struct_ptr      = self._stored_value(path)
        for depth, key_syllable in enumerate(key_path[1:], start=1):
            if key_syllable==EXPRESSION_MARKER:
                if not is_expression(struct_ptr):
                    raise ValueError(f"[{self.get_name()}] '{path}' is not an expression")
                mode, path = 'inspecting', f"{path}.@"
                continue
            if is_expression(struct_ptr) and mode!='inspecting':
                if mode=='editing':
                    raise ValueError(f"[{self.get_name()}] '{path}' is an expression: edit it through '{path}.@'")
                if mode=='reading':
                    struct_ptr, mode = self.fire_inert_expression(path, struct_ptr, holding_object), 'computed'
            index = index_into(struct_ptr, key_syllable, vivify)
            if vivify:
                if is_expression(struct_ptr):
                    fill_expression_slots(struct_ptr)
                if (type(struct_ptr)==dict and index not in struct_ptr) or struct_ptr[index] is None:
                    struct_ptr[index] = new_container(following[depth])
            struct_ptr, path = struct_ptr[index], f"{path}.{key_syllable}"
        return self._resolved(struct_ptr, path, holding_object) if mode=='reading' else struct_ptr


    @on_real_entry
    def plant(self, *keypath_value_pairs: Inert):
        """Assign values at the ends of key paths in this object's own data, creating missing structure on the way (see dig() with vivify).
            Takes alternating key paths and values. A path whose last key ends in '+' augments the existing value
            instead of replacing it (see augment_value()); a missing or None value is simply assigned.
            Editing below the top level of an inherited parameter, or augmenting it, first copies it into own data
            (see own_value()), so the parent is never changed. On an override, the planting is done in real_entry() instead.
            Returns the object itself, so that calls can be chained.

            Usage examples:
                axs fresh_entry , plant greeting Hello , get greeting                    # => Hello
                axs fresh_entry , plant greek --,=alpha , plant greek+ beta , get greek  # => ["alpha", "beta"]
        """
        if len(keypath_value_pairs) % 2:
            raise ValueError(f"[{self.get_name()}] plant() expects alternating key paths and values, got an odd number of arguments")

        for key_path, value in zip(keypath_value_pairs[0::2], keypath_value_pairs[1::2]):
            key_path = split_key_path(key_path)
            augment_mode = type(key_path[-1])==str and key_path[-1].endswith('+')
            if augment_mode:
                key_path[-1] = key_path[-1][:-1]

            if augment_mode and len(key_path)==1:
                self.own_value( key_path[0] )       # for longer paths dig(vivify=True) does this
            struct_parent_ptr = self.dig(key_path[:-1], vivify=True, next_key=key_path[-1]) if len(key_path)>1 else self.own_data()
            index = index_into(struct_parent_ptr, key_path[-1], vivify=True)
            if is_expression(struct_parent_ptr):
                fill_expression_slots(struct_parent_ptr)
            if augment_mode:
                value = augment_value( struct_parent_ptr.get(index) if type(struct_parent_ptr)==dict else struct_parent_ptr[index], value )
            struct_parent_ptr[index] = value

        self.bump_data_version()
        return self


    @on_real_entry
    def pluck(self, *key_paths):
        """Remove the values at the ends of the given key paths from this object's own data.
            Plucking a top-level parameter lets an inherited value of the same name show through again;
            plucking an inherited top-level parameter raises KeyError. Below the top level, an inherited
            parameter is first copied into own data (see own_value()), so the parent is never changed.
            Raises the underlying error if a path does not exist; nothing is created on the way.
            On an override, the plucking is done in real_entry() instead. Returns the real object, so that calls can be chained.

            Usage examples:
                axs fresh_entry ---own_data='{"a": 1, "b": 2}' , pluck a , entry_data    # => {"b": 2}
        """
        for key_path in key_paths:
            key_path = split_key_path(key_path)
            if len(key_path)>1:
                self.dig(key_path)                      # raises if the path does not exist, before anything is copied
                self.own_value( key_path[0] )
            struct_parent_ptr = self._walk_path(key_path[:-1], 'editing') if len(key_path)>1 else self.own_data()
            del struct_parent_ptr[ index_into(struct_parent_ptr, key_path[-1]) ]

        self.bump_data_version()
        return self


if __name__ == '__main__' or 'unittest' in sys.modules:    # run as a script, or collected by unittest/pytest (which have already loaded unittest)

    import unittest

    class TestParamSource(unittest.TestCase):

        def setUp(self):
            """One object with deliberately awkward data (falsy values, a stored None, a numeric-string key, a mutable list, a nested dict), edited in several ways.
            """
            self.data = { 'zero': 0, 'none': None, '7': 'seven', 'greek': ['alpha'], 'colour': {'red': 128} }
            self.ps, self.blank = ParamSource(name='alpha', own_data=self.data), ParamSource()
            self.data['late'] = 2                   # the dictionary is held by reference...
            self.ps['greek'].append('beta')         # ...and values are returned by reference
            self.ps[8] = 'eight'                    # numeric names are stringified on the way in
            self.ps['added'] = 1
            self.ps['added'] = 2                    # overwriting
            ParamSource()['leak'] = 1               # must not leak into other default-constructed objects
            self.ps.plant('colour.green', 255, 'deep.er.est', 1, 'greek.3', 'delta', 'greek.5.x', 'vivified', 'greek.2.y', 'filled')
            # A diamond: child(left, right), left(base), right(base)
            self.base   = ParamSource('base',  { 'x': 'base', 'w': 'base', 'greek': ['alpha'], 'colour': {'red': 0}, 'nested': {'inner': {'a': 1}}, '_private': 'base' })
            self.left   = ParamSource('left',  { 'x': 'left' }, [self.base])
            self.right  = ParamSource('right', { 'x': 'right', 'y': 'right', 'w': 'right' }, [self.base])
            self.child  = ParamSource('child', { 'z': 'child' }, [self.left, self.right])
            # Two overrides stacked on top of child
            self.over       = ParamSource(own_data={ 'x': 'over', '_flag': 'over' }, parent_objects=[self.child], is_override=True)
            self.over_over  = ParamSource(own_data={ 'y': 'over2' }, parent_objects=[self.over], is_override=True)

        def test_name(self):                        self.assertEqual( self.ps.get_name(), 'alpha' )
        def test_anonymous(self):                   self.assertIsNone( self.blank.get_name() )
        def test_empty_and_unshared_default(self):  self.assertEqual( self.blank.own_data(), {} )
        def test_numeric_name_read(self):           self.assertEqual( self.ps[7], 'seven' )
        def test_falsy_value_is_not_default(self):  self.assertEqual( self.ps.get('zero', 42), 0 )
        def test_stored_none_is_not_default(self):  self.assertIsNone( self.ps.get('none', 42) )
        def test_missing_gives_default(self):       self.assertEqual( (self.ps.get('missing'), self.ps.get('missing', 42)), (None, 42) )
        def test_missing_raises(self):              self.assertRaises( KeyError, self.ps.__getitem__, 'missing' )
        def test_non_dict_rejected_at_init(self):   self.assertRaises( TypeError, ParamSource, own_data=[1] )
        def test_set_own_data_resets(self):         self.assertEqual( self.ps.set_own_data().own_data(), {} )
        def test_all_edits_landed(self):
            self.assertEqual( self.ps.own_data(), { 'zero': 0, 'none': None, '7': 'seven', 'late': 2, '8': 'eight', 'added': 2, 'greek': ['alpha', 'beta', {'y': 'filled'}, 'delta', None, {'x': 'vivified'}], 'colour': {'red': 128, 'green': 255}, 'deep': {'er': {'est': 1}} } )
        def test_rejection_keeps_data(self):
            self.assertRaises( TypeError, self.ps.set_own_data, 'x' ); self.assertEqual( self.ps['7'], 'seven' )
        def test_set_own_data_replaces_and_chains(self):
            self.assertIs( self.blank.set_own_data({'only': 1}), self.blank ); self.assertEqual( self.blank.own_data(), {'only': 1} )

        def test_dig(self):                         self.assertEqual( (self.ps.dig('colour.green'), self.ps.dig('greek.5.x'), self.ps.dig(['greek', 2, 'y'])), (255, 'vivified', 'filled') )
        def test_dig_safe(self):                    self.assertEqual( (self.ps.dig('greek.9', safe=True), self.ps.dig('colour.blue', safe=True, safe_value=0)), (None, 0) )
        def test_dig_vivify(self):                  self.assertEqual( (self.ps.dig('fresh.path', vivify=True), self.ps['fresh']), ({}, {'path': {}}) )
        def test_dig_by_reference(self):            self.assertIs( self.ps.dig('colour'), self.ps['colour'] )
        def test_plant_list_paths(self):
            self.ps.plant(['greek', 3], 'DELTA', ['colour', 7], 'seven'); self.assertEqual( (self.ps.dig('greek.3'), self.ps.dig('colour.7')), ('DELTA', 'seven') )
        def test_plant_chains(self):                self.assertIs( self.ps.plant('flat', 0), self.ps )
        def test_plant_into_scalar_fails(self):     self.assertRaises( TypeError, self.ps.plant, 'colour.red.deeper', 1 )
        def test_plant_odd_arguments(self):         self.assertRaises( ValueError, self.ps.plant, 'colour.blue' )
        def test_pluck_missing_raises(self):        self.assertRaises( KeyError, self.ps.pluck, 'colour.blue' )
        def test_dig_failures(self):
            for bad_path in ('missing', 'colour.blue', 'greek.9', 'greek.one', 'colour.red.deeper'): self.assertRaises( (KeyError, IndexError, ValueError, TypeError), self.ps.dig, bad_path )
        def test_pluck(self):
            self.assertIs( self.ps.pluck('colour.red', 'greek.0', 'zero'), self.ps ); self.assertEqual( (self.ps['colour'], self.ps.dig('greek.0'), self.ps.get('zero')), ({'green': 255}, 'beta', None) )
        def test_failed_pluck_creates_nothing(self):
            self.assertRaises( KeyError, self.ps.pluck, 'nowhere.deep' ); self.assertNotIn( 'nowhere', self.ps.own_data() )
        def test_plus_is_literal_elsewhere(self):
            self.ps.plant('odd+.key', 1); self.assertEqual( (self.ps.dig('odd+.key'), self.ps.pluck('odd+').get('odd+')), (1, None) )
        def test_augment_scalars_and_dicts(self):
            self.ps.plant('deep.er+', {'more': 2}, 'zero+', 5, '7+', 'teen', 'greek.1+', '!'); self.assertEqual( [self.ps.dig(p) for p in ('deep.er', 'zero', '7', 'greek.1')], [{'est': 1, 'more': 2}, 5, 'seventeen', 'beta!'] )
        def test_augment_lists(self):
            self.ps.plant('greek+', 'omega', 'greek+', ['psi', 'chi']); self.assertEqual( self.ps['greek'][-3:], ['omega', 'psi', 'chi'] )
        def test_augment_missing_or_none_assigns(self):
            self.ps.plant('fresh.list+', [1], 'none+', 'x', 'greek.4+', 'four'); self.assertEqual( (self.ps.dig('fresh.list'), self.ps['none'], self.ps.dig('greek.4')), ([1], 'x', 'four') )
        def test_augment_type_mismatch(self):
            for path, value in (('colour+', 'not a dict'), ('7+', 1), ('zero+', 'one')): self.assertRaises( TypeError, self.ps.plant, path, value )
        def test_augment_makes_a_new_value(self):
            colour_before = self.ps['colour']; self.ps.plant('colour+', {'blue': 0}); self.assertEqual( colour_before, {'red': 128, 'green': 255} )

        def test_inherited_lookup(self):            self.assertEqual( [self.child[p] for p in ('z', 'x', 'y', 'greek')], ['child', 'left', 'right', ['alpha']] )
        def test_depth_first_order_in_diamond(self): self.assertEqual( self.child['w'], 'base' )      # C3 would give 'right': see hierarchy_generator()
        def test_hierarchy_order(self):             self.assertEqual( [o.get_name() for o in self.child.hierarchy_generator()], ['child', 'left', 'base', 'right', 'base'] )
        def test_underscore_not_inherited(self):    self.assertEqual( (self.base['_private'], self.child.get('_private')), ('base', None) )
        def test_missing_in_hierarchy_raises(self): self.assertRaises( KeyError, self.child.__getitem__, 'missing' )
        def test_parents_must_be_param_sources(self): self.assertRaises( TypeError, ParamSource, 'bad', {}, [{'x': 1}] )
        def test_dig_through_inheritance(self):     self.assertEqual( self.child.dig('colour.red'), 0 )
        def test_setitem_shadows(self):
            self.child['x'] = 'own'; self.assertEqual( (self.child['x'], self.left['x']), ('own', 'left') )
        def test_pluck_reveals_inherited(self):
            self.child['x'] = 'own'; self.child.pluck('x'); self.assertEqual( self.child['x'], 'left' )
        def test_pluck_inherited_raises(self):      self.assertRaises( KeyError, self.child.pluck, 'x' )
        def test_augment_inherited_top_level(self):
            self.child.plant('greek+', 'beta'); self.assertEqual( (self.child['greek'], self.base['greek']), (['alpha', 'beta'], ['alpha']) )
        def test_nested_plant_copies_on_write(self):
            self.child.plant('colour.green', 255, 'colour.red+', 1); self.assertEqual( (self.child['colour'], self.base['colour']), ({'red': 1, 'green': 255}, {'red': 0}) )
        def test_own_value_is_deep(self):
            self.child.plant('nested+', {'b': 2}, 'nested.inner.c', 3); self.assertEqual( self.base['nested'], {'inner': {'a': 1}} )
        def test_nested_pluck_copies_on_write(self):
            self.child.pluck('colour.red'); self.assertEqual( (self.child['colour'], self.base['colour']), ({}, {'red': 0}) )
        def test_failed_nested_pluck_copies_nothing(self):
            self.assertRaises( KeyError, self.child.pluck, 'colour.blue' ); self.assertNotIn( 'colour', self.child.own_data() )
        def test_own_value_missing(self):           self.assertEqual( (self.child.own_value('missing'), 'missing' in self.child.own_data()), (None, False) )
        def test_dig_vivify_copies_on_write(self):
            self.child.dig('colour.shade', vivify=True); self.assertEqual( (self.child['colour'], self.base['colour']), ({'red': 0, 'shade': {}}, {'red': 0}) )
        def test_explicit_own_value(self):      # the snippet from the class DocString
            self.child.own_value('greek').append('beta'); self.assertEqual( (self.child['greek'], self.base['greek']), (['alpha', 'beta'], ['alpha']) )
        def test_returned_reference_edits_parent(self):   # documented hazard, see the class DocString
            self.child['greek'].append('beta'); self.assertEqual( self.base['greek'], ['alpha', 'beta'] )

        def test_override_needs_one_parent(self):
            for parents in ([], [self.left, self.right]): self.assertRaises( ValueError, ParamSource, None, {}, parents, True )
        def test_real_entry(self):                 self.assertEqual( [o.real_entry().get_name() for o in (self.over_over, self.over, self.child)], ['child', 'child', 'child'] )
        def test_override_lookup(self):             self.assertEqual( [self.over_over[p] for p in ('y', 'x', 'z', 'greek', '_flag')], ['over2', 'over', 'child', ['alpha'], 'over'] )
        def test_underscore_through_overrides(self):
            self.assertEqual( (ParamSource(None, {}, [ParamSource(None, {}, [self.base], True)], True).get('_private'), self.over.get('_private')), ('base', None) )
        def test_override_data_is_fixed(self):      self.assertRaises( TypeError, self.over.set_own_data, {} )
        def test_plant_through_override(self):
            self.assertIs( self.over_over.plant('new', 1, 'colour.green', 2), self.child )   # edits return the real object; self.assertEqual( (self.child['new'], self.child['colour'], self.base['colour']), (1, {'red': 0, 'green': 2}, {'red': 0}) )
        def test_other_edits_through_override(self):
            self.over['k'] = 1; self.over.pluck('z'); self.over.own_value('greek').append('beta'); self.assertEqual( self.child.own_data(), {'k': 1, 'greek': ['alpha', 'beta']} )
        def test_dig_vivify_through_override(self):
            ov = ParamSource(own_data={'colour': {'blue': 9}}, parent_objects=[self.child], is_override=True); ov.dig('colour.shade', vivify=True); self.assertEqual( (ov.own_data(), self.child['colour'], self.base['colour']), ({'colour': {'blue': 9}}, {'red': 0, 'shade': {}}, {'red': 0}) )
        def test_overrides_unchanged_by_edits(self):
            self.over_over.plant('x', 'stored', 'y+', '!'); self.assertEqual( (self.over.own_data(), self.over_over.own_data()), ({'x': 'over', '_flag': 'over'}, {'y': 'over2'}) )
        def test_override_still_shadows_edit(self):
            self.over.plant('x', 'stored'); self.assertEqual( (self.child['x'], self.over['x']), ('stored', 'over') )

        def test_set_parent_objects(self):
            self.assertIs( self.left.set_parent_objects([self.right]), self.left ); self.assertEqual( (self.left['y'], self.left['_parent_names']), ('right', ['right']) )
        def test_set_unnamed_parents_drops_names(self):
            self.left.set_parent_objects([ParamSource(own_data={'q': 1})]); self.assertEqual( (self.left['q'], '_parent_names' in self.left.own_data()), (1, False) )
        def test_set_parents_last_setter_wins(self):
            self.left.plant('_parent_names', ['someone_else']).set_parent_objects([self.base]); self.assertEqual( self.left['_parent_names'], ['base'] )
        def test_set_parents_refuses_cycle(self):
            self.assertRaises( ValueError, self.base.set_parent_objects, [self.child] ); self.assertEqual( self.base.parent_objects(), [] )
        def test_set_parents_type_check(self):      self.assertRaises( TypeError, self.left.set_parent_objects, [{'x': 1}] )
        def test_set_parents_through_override(self):
            self.over.set_parent_objects([self.right]); self.assertEqual( ([p.get_name() for p in self.child.parent_objects()], self.over.parent_objects()[0] is self.child), (['right'], True) )

        def test_entry_parents_from_override(self): self.assertEqual( ([p.get_name() for p in self.over_over.entry_parents()], self.over_over.parent_objects()[0] is self.over), (['left', 'right'], True) )
        def test_identity_from_override(self):      self.assertEqual( (self.over_over.get_name(), self.over_over.entry_data() is self.child.own_data(), self.over_over.own_data()), ('child', True, {'y': 'over2'}) )
        def test_promote(self):
            promoted = self.over_over.promote(); self.assertEqual( (promoted.is_override(), promoted.parent_objects()[0] is self.child, promoted.own_data()), (False, True, {'x': 'over', '_flag': 'over', 'y': 'over2'}) )
        def test_promote_inner_layer_wins(self):
            outer = ParamSource(None, {'k': 'outer', 'm': 1}, [self.child], True); self.assertEqual( ParamSource(None, {'k': 'inner'}, [outer], True).promote().own_data(), {'k': 'inner', 'm': 1} )
        def test_promote_copies_deeply(self):
            layer = ParamSource(None, {'L': [1]}, [self.child], True); layer.promote().own_data()['L'].append(2); self.assertEqual( layer.own_data(), {'L': [1]} )
        def test_promote_non_override(self):        self.assertEqual( (self.child.promote().own_data(), self.child.promote().parent_objects()[0] is self.child), ({}, True) )
        def test_noop(self):                        self.assertEqual( self.ps.noop([1, 'two']), [1, 'two'] )

        def test_vivify_list_for_positions(self):
            self.ps.plant('fresh.0.x', 1, 'other.k.1', 'v'); self.assertEqual( (self.ps['fresh'], self.ps['other']), ([{'x': 1}], {'k': [None, 'v']}) )
        def test_vivify_expression_slots(self):
            self.ps.plant('e', ['@', 'act'], 'e.@.named_params.a', 5); self.ps.plant('f', ['@', 'act'], 'f.@.pos_params.0', 4); self.assertEqual( (self.ps.dig('e.@'), self.ps.dig('f.@')), (['@', 'act', [], {'a': 5}], ['@', 'act', [4]]) )
        def test_vivify_expression_slot_directly(self):
            self.ps.plant('g', ['@', 'act'], 'g.@.named_params', {'b': 1}); self.assertEqual( self.ps.dig('g.@'), ['@', 'act', [], {'b': 1}] )
        def test_vivify_expression_from_nothing(self): self.ps.plant('h.@.action_name', 'act'); self.assertEqual( self.ps.dig('h.@'), ['@', 'act', [], {}] )
        def test_dig_inside_expression_without_firing(self):
            self.ps['broken'] = ['@', 'no_such_action', [1], {'k': 2}]; self.assertEqual( [self.ps.dig('broken.@.' + part) for part in ('action_name', 'pos_params.0', 'named_params.k')], ['no_such_action', 1, 2] )
        def test_expression_needs_action_source(self): self.assertRaises( TypeError, self.ps.__setitem__('y', ['@', 'noop', 1]) or self.ps.__getitem__, 'y' )
        def test_editing_through_expression_needs_marker(self): self.ps['e'] = ['@', 'act', [1]]; self.assertRaises( ValueError, self.ps.plant, 'e.2.0', 9 )
        def test_marker_parts_in_paths(self):       self.assertEqual( [split_key_path('e.@.' + part + '.k') for part in ('action_name', 'pos_params', 'named_params')], [['e', '@', '1', 'k'], ['e', '@', '2', 'k'], ['e', '@', '3', 'k']] )

        def test_data_version_bumps(self):
            versions = [self.child.data_version]; self.child['k'] = 1; versions.append(self.child.data_version); self.child.plant('k', 2); versions.append(self.child.data_version); self.child.pluck('k'); versions.append(self.child.data_version); self.assertEqual( len(set(versions)), 4 )
        def test_copy_on_write_bumps(self):
            before = self.child.data_version; self.child.own_value('greek'); self.assertGreater( self.child.data_version, before )
        def test_provider_of(self):                 self.assertEqual( [ (self.child.provider_of(p) or ParamSource('none')).get_name() for p in ('z', 'x', 'w', 'missing') ], ['child', 'left', 'base', 'none'] )

        def test_substitute_in_string(self):        self.assertEqual( self.child.substitute('#{x}# and #{y}#, not #{missing}#'), 'left and right, not None' )
        def test_substitute_whole_anchor_keeps_type(self): self.assertEqual( self.child.substitute('#{greek}#'), ['alpha'] )
        def test_substitute_dotted_path(self):      self.assertEqual( self.child.substitute('#{colour.red}#'), 0 )
        def test_substitute_structures(self):       self.assertEqual( self.child.substitute({'#{z}#': ['#{x}#', ['AS#IS', '#{x}#']]}), {'child': ['left', '#{x}#']} )
        def test_substitute_times(self):
            self.child['indirect'] = '#{x}#'; self.assertEqual( (self.child.substitute('#{indirect}#'), self.child.substitute('#{indirect}#', times=2)), ('#{x}#', 'left') )

    class TestMergedParams(unittest.TestCase):
        """Parameters stored as "name+" top up what their layer inherits (see ParamSource._contribution())."""

        def setUp(self):    # a diamond: child(left, right), left(base), right(base); left merges, right replaces
            self.base   = ParamSource('base',   { 'foo': { 'a': 1, 'shared': 'base' }, 'deep': { 'x': { 'p': 1 } }, '_own': { 'u': 1 } })
            self.left   = ParamSource('left',   { 'foo+': { 'b': 2 } }, [self.base])
            self.right  = ParamSource('right',  { 'foo': { 'c': 3, 'shared': 'right' } }, [self.base])
            self.child  = ParamSource('child',  { 'foo+': { 'd': 4 } }, [self.left, self.right])

        def test_union_of_parents(self):            self.assertEqual( self.child['foo'], { 'a': 1, 'b': 2, 'c': 3, 'd': 4, 'shared': 'base' } )   # the earlier parent wins
        def test_merge_on_own_line(self):           self.assertEqual( self.left['foo'], { 'a': 1, 'b': 2, 'shared': 'base' } )
        def test_replace_hides_own_line_only(self): self.assertEqual( self.right['foo'], { 'c': 3, 'shared': 'right' } )
        def test_nothing_said_no_merge_here(self):  self.assertEqual( ParamSource('quiet', {}, [self.left, self.right])['foo'], { 'a': 1, 'b': 2, 'shared': 'base' } )   # left's, whole
        def test_empty_top_up_binds_parents(self):  self.assertEqual( ParamSource('binder', { 'foo+': {} }, [self.right, self.left])['foo'], { 'a': 1, 'b': 2, 'c': 3, 'shared': 'right' } )
        def test_plain_value_replaces_all(self):    self.assertEqual( ParamSource('own', { 'foo': { 'z': 0 } }, [self.left, self.right])['foo'], { 'z': 0 } )
        def test_none_removes(self):                self.assertEqual( ParamSource('less', { 'foo+': { 'a': None, 'shared': None } }, [self.left])['foo'], { 'b': 2 } )
        def test_none_kept_where_nothing_to_remove(self):   # a preset that tops up later keeps its nulls when presets are merged
            kid = ParamSource('kid', { 'presets+': { 'v2': { 'files+': { 'manual': None } } } }, [ ParamSource('base', { 'presets': { 'v1': {} } }) ])
            self.assertEqual( kid['presets'], { 'v1': {}, 'v2': { 'files+': { 'manual': None } } } )
        def test_nested_merge(self):                self.assertEqual( ParamSource('kid', { 'deep+': { 'x': { 'q': 2 } } }, [self.base])['deep'], { 'x': { 'p': 1, 'q': 2 } } )
        def test_nothing_stored_is_changed(self):
            self.child['foo']; ParamSource('less', { 'foo+': { 'a': None } }, [self.left])['foo']
            self.assertEqual( (self.base.own_data()['foo'], self.left.own_data()['foo+']), ({ 'a': 1, 'shared': 'base' }, { 'b': 2 }) )
        def test_dig_into_merged(self):             self.assertEqual( [ self.child.dig('foo.' + k) for k in ('a', 'b', 'c', 'd', 'shared') ], [1, 2, 3, 4, 'base'] )
        def test_dig_into_removed_key(self):        self.assertRaises( KeyError, ParamSource('less', { 'foo+': { 'a': None } }, [self.left]).dig, 'foo.a' )
        def test_dig_missing_safe(self):            self.assertIsNone( self.child.dig('foo.nowhere', safe=True) )
        def test_dig_nested(self):                  self.assertEqual( ParamSource('kid', { 'deep+': { 'x': { 'q': 2 } } }, [self.base]).dig('deep.x.p'), 1 )
        def test_substitute_sees_merged(self):      self.assertEqual( self.child.substitute('#{foo.c}#-#{foo.d}#'), '3-4' )
        def test_get_default_when_missing(self):    self.assertEqual( ParamSource('bare', { 'other+': { 'k': None } })['other'], {} )
        def test_override_tops_up(self):            self.assertEqual( ParamSource(own_data={ 'foo+': { 'e': 5 } }, parent_objects=[self.left], is_override=True)['foo'], { 'a': 1, 'b': 2, 'e': 5, 'shared': 'base' } )
        def test_provider_is_first_layer(self):     self.assertIs( self.child.provider_of('foo'), self.child )
        def test_underscore_not_inherited(self):    self.assertEqual( ParamSource('kid', { '_own+': { 'v': 2 } }, [self.base])['_own'], { 'v': 2 } )
        def test_underscore_through_override(self):
            entry = ParamSource('entry', { '_own': { 'u': 1 } })
            self.assertEqual( ParamSource(own_data={ '_own+': { 'v': 2 } }, parent_objects=[entry], is_override=True)['_own'], { 'u': 1, 'v': 2 } )
        def test_list_appends_through_diamond(self):    # the common ancestor contributes once
            base = ParamSource('base', { 'steps': ['fetch'] })
            builder, tester = ParamSource('builder', { 'steps+': ['build'] }, [base]), ParamSource('tester', { 'steps+': ['test'] }, [base])
            self.assertEqual( ParamSource('release', { 'steps+': ['package'] }, [builder, tester])['steps'], ['fetch', 'build', 'test', 'package'] )
        def test_list_keeps_deliberate_repeats(self): self.assertEqual( ParamSource('kid', { 'steps+': ['x'] }, [ ParamSource('base', { 'steps': ['test', 'clean', 'test'] }) ])['steps'], ['test', 'clean', 'test', 'x'] )
        def test_number_builds_on_first_parent(self):
            base = ParamSource('base', { 'timeout': 10 })
            slow, patient = ParamSource('slow', { 'timeout+': 20 }, [base]), ParamSource('patient', { 'timeout+': 5 }, [base])
            self.assertEqual( (slow['timeout'], patient['timeout'], ParamSource('both', { 'timeout+': 1 }, [slow, patient])['timeout']), (30, 15, 31) )
        def test_string_builds_on_first_parent(self):
            base = ParamSource('base', { 'flags': '-v' })
            fast, debug = ParamSource('fast', { 'flags': '-O3' }, [base]), ParamSource('debug', { 'flags+': ' -g' }, [base])
            self.assertEqual( (debug['flags'], ParamSource('combo', { 'flags+': ' --colour' }, [fast, debug])['flags']), ('-v -g', '-O3 --colour') )
        def test_scalar_with_nothing_inherited(self): self.assertEqual( ParamSource('alone', { 'n+': 3 })['n'], 3 )
        def test_mismatched_types(self):            self.assertRaises( TypeError, ParamSource('kid', { 'steps+': { 'k': 1 } }, [ ParamSource('base', { 'steps': ['a'] }) ]).__getitem__, 'steps' )
        def test_dict_ancestor_counted_once(self):  # a contributor reached twice adds nothing the second time
            contributors = []; self.child._lookup('foo') and self.child.provider_of('foo')._contribution('foo', contributors)
            self.assertEqual( [ c.get_name() for c in contributors ].count('base'), 1 )
        def test_edit_copies_merged_value(self):    # own_value() (used by edits) stores the merged value as a plain one
            kid = ParamSource('kid', { 'foo+': { 'k': 9 } }, [self.base]); kid.own_value('foo')
            self.assertEqual( (kid.own_data()['foo'], kid['foo']), ({ 'a': 1, 'k': 9, 'shared': 'base' }, { 'a': 1, 'k': 9, 'shared': 'base' }) )

    if __name__ == '__main__':
        unittest.main(verbosity=2)
