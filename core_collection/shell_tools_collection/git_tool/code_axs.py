#!/usr/bin/env python3

"""git_tool: runs git (see shell), and, as a producer (see entry_creator), makes git_repo Entries by cloning.

    A clone is a newborn git_repo Entry named after the repository, which lives one level below the Entry's own files,
    in its subdirectory cloned_<repo_name> (the Entry's file_name): get_path(), and so git_repo's in_dir, leads there.
    The kernel Entry, whose directory is the repository itself, has no file_name.

    $ axs byname git_tool , clone --url=https://github.com/krai/axs.git --newborn_entry_name=axs_copy +quiet
    $ axs byname axs_copy , get current_branch

    Its presets for looking at a repository (the kernel Entry's, here) show it as git does on a terminal, in colour and through a pager,
    or, with +capture, return it as plain text:
    $ axs run +log                      the history of all branches: git log --graph --stat --decorate --all
    $ axs run +log +capture             the same, as a string
    $ axs run +log --revision=main      of one commit, branch or tag (or a range, main..side)
    $ axs run +show                     the current branch's last commit: git show HEAD
    $ axs run +show --revision=v1.0     a commit, branch or tag
"""

import os
import shlex


def repo_name_from_url(url):
    """Return the name of a repository: the last part of its URL or path, without ".git".

        Usage examples:
            axs byname git_tool , get repo_name --url=https://github.com/krai/axs.git     # => axs
            axs byname git_tool , get repo_name --url=/srv/git/project/                  # => project
    """
    repo_name = os.path.basename( url.rstrip('/') )
    return repo_name[:-len('.git')] if repo_name.endswith('.git') else repo_name


def clone(url, tool_path, newborn_entry, newborn_entry_path, clone_options='', __entry__=None):
    """Clone the repository at url (given by name, --url=..., so that the newborn's name and file_name can be made from it)
        into a newborn git_repo Entry, and return it. The Entry is stored first, which claims its name (see entry_creator),
        with url and repo_name in its data; git then clones into its file_name, and clone_options are added to git's command line.
        Raises RuntimeError if git fails, after removing the Entry.
    """
    cmd = [ tool_path, 'clone' ] + shlex.split(clone_options or '') + [ url, newborn_entry_path ]
    if not __entry__.call('run', [ cmd ], { 'return_success': True }):
        __entry__.call('discard_newborn', [ newborn_entry ])
        raise RuntimeError(f"[{__entry__.get_name()}] git could not clone {url}, so the Entry '{newborn_entry.get_name()}' was removed")
    return newborn_entry
