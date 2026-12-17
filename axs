#!/usr/bin/env python3

"""axs04: the command line interface.

Parses the command line into a pipeline of calls, executes it starting from the kernel Entry (see execute()),
and prints the result: a string as it is, anything else as JSON, with every Entry as the expression that would load it again (see printable()).

    axs <action> [<argument>]* [, <action> [<argument>]*]*

Arguments:
    free_word                       a positional argument: a number if it looks like one, otherwise a string ("42" stays a string)
    ---=JSON                        a positional argument given as JSON
    --,=a,b,c                       a positional list (the delimiter can be any of: , : ; / or a space)
    --,                             a positional empty list
    --name=value  --name=           a named argument: a number or a string (here, empty)
    --name  --name+  /  --name-     a named boolean: True / False
    ---name=JSON                    a named argument given as JSON (---name=null gives None)
    --name,=a,b,c                   a named list (any of the delimiters above)
    --name,                         a named empty list
    --name,:=x:10,y:20              a named 2D list (the first delimiter separates the rows, the second their elements)
    --name,::=x:10,y:20             a named dictionary (the first delimiter separates the pairs, the second each key from its value)

Named arguments can also edit, instead of replacing, the value the call sees (see ActionSource.call()):
    --colour.green=255              plant a value at a path inside it (with any of the value forms above)
    --greek+=gamma  --greek+,=a,b   augment it (append to a list, top up a dictionary, add to a number or a string)

Expressions (see ParamSource) can be given and edited the same way, before they are fired:
    ---area='["@", "heron_area"]'   give the call an expression for area
    --area.@.named_params.a=5       edit one of its parts (a key '@' reaches the expression itself; action_name, pos_params
                                    and named_params stand for its elements 1, 2 and 3)

Between the calls of a pipeline:
    ,                               the next call is made on the result of the previous one
    , ,                             the next call is made on the kernel Entry again
    ,-                              the next call is made on the object of the previous call, discarding its result
    ,N                              the result is inserted at position N of the next call's positional arguments (N is a number),
                                    and the next call is made on the kernel Entry
    ,name                           the result becomes the next call's named argument "name", and the next call is made on the kernel Entry
"""

import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))     # the kernel's Python files live next to this script

from stored_entry import kernel, pickle_struct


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


def parse_delimited(delimiters, text):
    """Parse the text of an argument according to the delimiters that preceded its '=':
        none: a scalar; one: a list; two: a 2D list; three with the last two equal: a dictionary.
    """
    if len(delimiters)==0:
        return to_num_or_not_to_num(text)
    elif len(delimiters)==1:
        return [ to_num_or_not_to_num(element) for element in text.split(delimiters[0]) ]
    elif len(delimiters)==2:
        return [ [ to_num_or_not_to_num(element) for element in row.split(delimiters[1]) ] for row in text.split(delimiters[0]) ]
    elif len(delimiters)==3 and delimiters[1]==delimiters[2]:
        return dict( [ to_num_or_not_to_num(element) for element in pair.split(delimiters[1], 1) ] for pair in text.split(delimiters[0]) )
    raise ValueError(f"Cannot understand the delimiters '{delimiters}'")


def dict_of_unique_keys(pairs):
    """Make a dictionary of the (key, value) pairs of a JSON object, raising ValueError if a key appears twice (see json.loads()).
    """
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"JSON object has the key '{key}' twice, as {result[key]!r} and as {value!r}")
        result[key] = value
    return result


def parse_call(tokens):
    """Parse the tokens of one call into [action_name, pos_params, named_params].
    """
    action_name = tokens[0]
    if not re.match(r'^(\w+|py:\w+(\.\w+)*)$', action_name):      # dots only in Python names, after py:
        raise ValueError(f"Cannot understand '{action_name}' as an action name")
    pos_params, named_params, preset_names = [], {}, []

    for token in tokens[1:]:
        if re.match(r'^\+[A-Za-z_]\w*$', token):     # +name is short for --_mix+=name (a genuine '+word' string needs '"+word"')
            preset_names.append( token[1:] )
            continue
        if not token.startswith('--'):
            name, value = None, to_num_or_not_to_num(token)
        elif re.match(r'^---((?:(?:\w+|@)(?:\.(?:\w+|@))*)?\+?)=(.*)$', token, re.DOTALL):         # a name is dot-separated words, '@' only as a whole segment
            matched = re.match(r'^---((?:(?:\w+|@)(?:\.(?:\w+|@))*)?\+?)=(.*)$', token, re.DOTALL)
            name, value = matched.group(1), json.loads(matched.group(2), object_pairs_hook=dict_of_unique_keys)
        elif re.match(r'^--((?:(?:\w+|@)(?:\.(?:\w+|@))*)?\+?)([ ,;:/]{0,3})=(.*)$', token, re.DOTALL):
            matched = re.match(r'^--((?:(?:\w+|@)(?:\.(?:\w+|@))*)?\+?)([ ,;:/]{0,3})=(.*)$', token, re.DOTALL)
            name, value = matched.group(1), parse_delimited(matched.group(2), matched.group(3))
        elif re.match(r'^--((?:(?:\w+|@)(?:\.(?:\w+|@))*)?)([,+-]?)$', token):
            matched = re.match(r'^--((?:(?:\w+|@)(?:\.(?:\w+|@))*)?)([,+-]?)$', token)
            name, value = matched.group(1), ([] if matched.group(2)==',' else matched.group(2)!='-')
        else:
            raise ValueError(f"Cannot understand the option '{token}'")

        if name in named_params:            # within one call that is more likely a typo than a wish for the last value to win
            hint = f" (to add several values at once, give a list: --{name},=first,second)" if name.endswith('+') else ''
            raise ValueError(f"--{name} is given twice in the same call, as {named_params[name]!r} and as {value!r}{hint}")
        if name:
            named_params[name] = value
        else:
            pos_params.append(value)

    if preset_names:                    # all the +names of a call together: one more mention of _mix+, so not alongside --_mix+=...
        if '_mix+' in named_params:
            raise ValueError(f"--_mix+ is given twice in the same call, as {named_params['_mix+']!r} and as {preset_names!r} (by +name)")
        named_params['_mix+'] = preset_names
    return [ action_name, pos_params, named_params ]


def cli_parse(arglist):
    """Parse a command line (as a list of arguments) into a pipeline for execute().
    """
    pipeline, call_tokens = [], []

    for token in arglist:
        if token in (',', ',-', ',=') or re.match(r'^,\w+$', token):
            if call_tokens:
                pipeline.append( parse_call(call_tokens) )
                call_tokens = []
            elif token==',' and pipeline and pipeline[-1] not in ('-', '='):
                pipeline.append( [] )       # " , , ": an empty call between two separators means "back to the kernel Entry"
            if token in (',-', ',='):
                pipeline.append( token[1:] )
            elif token!=',':
                pipeline.append( int(token[1:]) if token[1:].isdigit() else token[1:] )     # ",N" or ",name": pass the result on
        else:
            call_tokens.append(token)

    if call_tokens:
        pipeline.append( parse_call(call_tokens) )
    return pipeline


def printable(result):
    """Return the text the command line prints for a result (already pickled, see pickle_struct()): a string as it is, so that
        the shell can use it (say, a path in "$(axs ... , get_path)"), and anything else as JSON, so that it can be pasted into data:
        true, false and null, double quotes, and Entries as the expressions that load them. What JSON cannot hold is shown as its repr().
    """
    return result if type(result)==str else json.dumps(result, default=repr, ensure_ascii=False)


def main():
    result = pickle_struct( kernel().execute( cli_parse(sys.argv[1:]) ) )
    try:
        print( printable(result) )
        sys.stdout.flush()
    except BrokenPipeError:     # the reader (say, head) stopped early: not an error worth a traceback
        os.dup2( os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno() )


if __name__ == '__main__':
    main()
