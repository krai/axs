#!/usr/bin/env python3

"""shell: runs a shell command, cmd, which in data is usually a template inside an expression, [ "@", "substitute", "echo #{who}#" ],
    so a child Entry becomes a tool by defining its own. A call can give an exact command (positionally, or as --cmd=...),
    or a template of its own (--cmd.@.2='ls -l #{dir}#'); get cmd shows the command run() would run. Its presets choose what run() returns:
        +capture    the output (instead of printing it)         +lines      the output as a list of lines
        +quiet      without anything printed to stderr          +succeeded  whether the command succeeded
        +silent     the output, nothing printed (+capture +quiet)
"""

import os
import shlex
import subprocess
import sys


def run(cmd, in_dir=None, env=None, capture_output=False, split_to_lines=False, suppress_stderr=False, return_success=False):
    """Run cmd (a string for the shell, or a list of arguments run directly) in directory in_dir,
        with the variables of env added to the current environment. The command is first shown on stderr, after "# ",
        unless suppress_stderr is set.
        Returns whether it succeeded if return_success is set, otherwise its output if capture_output is set
        (trailing whitespace removed; split into a list of lines, none for no output, if split_to_lines is also set), otherwise its return code.

        Usage examples:
            axs byname shell , run +capture                                          # => Hello, world
            axs byname shell , run --who=Alice +capture                              # => Hello, Alice
            axs byname shell , run --greeting=Bonjour --cmd.@.2='echo #{greeting}#!' +capture   # => Bonjour!
            axs byname shell , run --cmd="echo '#{greeting}#'" +capture              # => #{greeting}#
            axs byname shell , run 'printf "a\nb"' +lines                            # => ["a", "b"]
            axs byname shell , run true +lines                                       # => []
            axs byname shell , run 'echo $GREETING' --env,::=GREETING:hi +capture    # => hi
            axs byname shell , run 'pwd' --in_dir=/ +capture                         # => /
            axs byname shell , run 'ls /no/such/dir' +quiet +succeeded               # => false
            axs byname shell , run 'echo out; echo err >&2' +silent                  # => out
    """
    if type(cmd)==list:
        cmd = [ str(argument) for argument in cmd ]
    if env:
        env = { **os.environ, **{ key: str(value) for key, value in env.items() } }
    if not suppress_stderr:
        print( '# ' + ( shlex.join(cmd) if type(cmd)==list else cmd ), file=sys.stderr, flush=True )

    completed_process = subprocess.run( cmd, shell=(type(cmd)!=list), cwd=in_dir, env=env,
                                        stdout=(subprocess.PIPE if capture_output else None),
                                        stderr=(subprocess.DEVNULL if suppress_stderr else None) )
    if return_success:
        return completed_process.returncode==0
    if capture_output:
        output = completed_process.stdout.decode('utf-8').rstrip()
        return ( output.split('\n') if output else [] ) if split_to_lines else output
    return completed_process.returncode
