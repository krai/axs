#!/usr/bin/env python3

"""shell: runs a shell command, by default the one made from shell_cmd_template by substitute(), so a child Entry
    becomes a tool by defining its own template. Its presets choose what run() returns:
        +capture    the output (instead of printing it)         +lines      the output as a list of lines
        +quiet      without anything printed to stderr          +succeeded  whether the command succeeded
        +silent     the output, nothing printed (+capture +quiet)
"""

import os
import subprocess


def run(shell_cmd, in_dir=None, env=None, capture_output=False, split_to_lines=False, suppress_stderr=False, return_success=False):
    """Run shell_cmd (a string for the shell, or a list of arguments run directly) in directory in_dir,
        with the variables of env added to the current environment.
        Returns whether it succeeded if return_success is set, otherwise its output if capture_output is set
        (trailing whitespace removed; split into a list of lines, none for no output, if split_to_lines is also set), otherwise its return code.

        Usage examples:
            axs byname shell , run +capture                                          # => Hello, world
            axs byname shell , run --who=Alice +capture                              # => Hello, Alice
            axs byname shell , run --greeting=Bonjour --shell_cmd_template='echo #{greeting}#!' +capture # => Bonjour!
            axs byname shell , run 'printf "a\nb"' +lines                            # => ['a', 'b']
            axs byname shell , run true +lines                                       # => []
            axs byname shell , run 'echo $GREETING' --env,::=GREETING:hi +capture    # => hi
            axs byname shell , run 'pwd' --in_dir=/ +capture                         # => /
            axs byname shell , run 'ls /no/such/dir' +quiet +succeeded               # => False
            axs byname shell , run 'echo out; echo err >&2' +silent                  # => out
    """
    if type(shell_cmd)==list:
        shell_cmd = [ str(argument) for argument in shell_cmd ]
    if env:
        env = { **os.environ, **{ key: str(value) for key, value in env.items() } }

    completed_process = subprocess.run( shell_cmd, shell=(type(shell_cmd)!=list), cwd=in_dir, env=env,
                                        stdout=(subprocess.PIPE if capture_output else None),
                                        stderr=(subprocess.DEVNULL if suppress_stderr else None) )
    if return_success:
        return completed_process.returncode==0
    if capture_output:
        output = completed_process.stdout.decode('utf-8').rstrip()
        return ( output.split('\n') if output else [] ) if split_to_lines else output
    return completed_process.returncode
