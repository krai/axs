#!/usr/bin/env python3

"""greeting_writer: the smallest producer (see entry_creator), a shell whose command writes a greeting into a new Entry.
"""


def write(newborn_entry, __entry__):
    """Write a greeting into a new Entry, greeting_for_<who>, and return it: the Entry is made first, then the shell command
        writes the file greeting.txt inside it. If the command fails, the Entry is removed again and RuntimeError is raised.

        Usage examples:
            axs byname greeting_writer , write --who=Dora , get who                  # => Dora
            axs byname greeting_writer , write --who=Bob --greeting=Hi , get_path ,0 py:open , read , strip   # => Hi, Bob
    """
    if not __entry__.call('run', [], { 'return_success': True }):
        __entry__.call('discard_newborn', [ newborn_entry ])
        raise RuntimeError(f"[{__entry__.get_name()}] the command did not succeed, so the Entry '{newborn_entry.get_name()}' was removed")
    return newborn_entry
