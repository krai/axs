#!/bin/bash
#
# axs04 command line tests: run from anywhere, they always use the axs script of this checkout.
# The assert functions follow the calling conventions of assert.sh (used by axs 0.2), so switching to it later is easy.

AXS_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export PATH="$AXS_DIR:$PATH"
TESTS_RUN=0
TESTS_FAILED=0

assert() {          # assert '<command>' '<expected output>'
    TESTS_RUN=$((TESTS_RUN+1))
    local actual
    actual="$(eval "$1" 2>>"$TEMP_DIR/stderr.log")"           # results only: what goes to stderr (such as the commands shell runs) is logged
    if [ "$actual" != "$2" ]; then
        TESTS_FAILED=$((TESTS_FAILED+1))
        printf 'FAIL: %s\n  expected: %s\n  actual:   %s\n' "$1" "$2" "$actual"
    fi
}

assert_raises() {   # assert_raises '<command>' <expected exit code>
    TESTS_RUN=$((TESTS_RUN+1))
    eval "$1" >/dev/null 2>&1
    local actual=$?
    if [ "$actual" != "$2" ]; then
        TESTS_FAILED=$((TESTS_FAILED+1))
        printf 'FAIL: %s\n  expected exit code: %s\n  actual exit code:   %s\n' "$1" "$2" "$actual"
    fi
}

assert_end() {      # assert_end <name of the group of tests>
    echo "$1: done"
}

TEMP_DIR="$(mktemp -d)"
trap 'rm -rf "$TEMP_DIR"' EXIT
export AXS_WORK_COLLECTION="$TEMP_DIR/work_collection"      # tests that save or attach must never touch the user's own work collection


assert 'axs version , count .' 2
assert 'axs noop 42' 42
assert 'axs noop 4.5' 4.5
assert 'axs noop hello' hello
assert 'axs noop "\"42\"" , zfill 4' 0042                 # stays a string: an int has no zfill()
assert_end kernel_and_scalars

assert 'axs noop --,=alpha,beta,3' '["alpha", "beta", 3]'
assert 'axs noop --:=alpha:beta' '["alpha", "beta"]'
assert 'axs noop --\;=alpha\;beta' '["alpha", "beta"]'
assert 'axs noop --/=alpha/beta' '["alpha", "beta"]'
assert "axs noop '-- =alpha beta'" '["alpha", "beta"]'
assert 'axs noop --,' '[]'
assert 'axs noop --,:=x:10,y:20' '[["x", 10], ["y", 20]]'
assert 'axs noop --,::=x:10,y:20' '{"x": 10, "y": 20}'
assert "axs noop ---='{\"a\": [1, null, true]}'" '{"a": [1, null, true]}'
assert_end positional_data_types

assert 'axs noop --arg=123' 123
assert 'axs noop --arg=' ''
assert 'axs noop --arg' 'true'
assert 'axs noop --arg+' 'true'
assert 'axs noop --arg-' 'false'
assert 'axs noop ---arg=null' 'null'
assert 'axs noop --arg,' '[]'
assert 'axs noop --arg,=a,b' '["a", "b"]'
assert 'axs noop --arg,:=x:10,y:20' '[["x", 10], ["y", 20]]'
assert 'axs noop --arg,::=x:10,y:20' '{"x": 10, "y": 20}'
assert_end named_data_types

assert 'axs noop --arg.x.y=1' '{"x": {"y": 1}}'
assert 'axs noop ---arg.x=null' '{"x": null}'
assert 'axs noop --arg.x' '{"x": true}'
assert 'axs noop --arg.x-' '{"x": false}'
assert 'axs dig greek --greek,=alpha --greek+,=beta,gamma' '["alpha", "beta", "gamma"]'
assert 'axs dig greek.1 --greek,=alpha,beta --greek.1=BETA' 'BETA'
assert 'axs byname foo , get greeting --greeting+=_and_more , , byname foo , get greeting' 'hello from foo'   # the Entry itself is untouched
assert_end editing_named_arguments

assert 'axs byname baz , get foo_only' 'inherited from foo'
assert 'axs byname baz , get greeting' 'hello from baz'
assert 'axs byname baz' '["@", "call_on", [null, "byname", ["baz"]]]'                     # an Entry is printed as the command line that loads it
assert 'axs byname no_such_entry' 'null'
assert 'axs byname baz , get greeting , , byname foo , get greeting' 'hello from foo'
assert 'axs noop alpha-beta , split - ,- upper' 'ALPHA-BETA'
assert 'axs byname foo , get greeting ,-' '["@", "call_on", [null, "byname", ["foo"]]]'
assert 'axs noop 3 ,0 noop , __add__ 1' 4
assert 'axs noop 3 ,arg noop , __add__ 1' 4
assert_end pipelines_and_markers

axs fresh_entry "$TEMP_DIR/hello" , plant message Hello , save >/dev/null
assert "axs bypath $TEMP_DIR/hello , get message" Hello
assert "axs fresh_entry ---own_data='{\"x\": 1}'" '["@", "call_on", [null, "fresh_entry", []], {"own_data": {"x": 1}}]'
assert 'axs fresh_entry ---own_data="{\"ref\": $(axs byname baz)}" , get ref , get greeting' 'hello from baz'   # a printed Entry pasted into data loads it
assert 'axs fresh_entry ---own_data="{\"e\": $(axs fresh_entry ---own_data={\"x\":1})}" , get e , get x' 1     # an Entry never stored, too
assert 'axs fresh_entry ---own_data="{\"ref\": $(axs byname baz)}"' '["@", "call_on", [null, "fresh_entry", []], {"own_data": {"ref": ["@", "call_on", [null, "byname", ["baz"]]]}}]'   # pickles nest, unloaded
assert 'AXS_WORK_COLLECTION=/elsewhere/wc axs get work_collection_key' /elsewhere/wc
assert "axs work_collection --work_collection_key=\"$TEMP_DIR/wc\" , entry_data" '{"_parent_names": ["core_collection"], "_contained_entries": []}'
assert "axs byname foo --work_collection_key=\"$TEMP_DIR/never\" , get_name ; test -e \"$TEMP_DIR/never\" || echo not created" "foo
not created"
assert "axs fresh_entry ---own_data='{\"greeting\": \"hi\"}' , attach --work_collection_key=\"$TEMP_DIR/wc2\" , save hello , , byname hello --work_collection_key=\"$TEMP_DIR/wc2\" , get greeting" hi
assert "axs byname hello --work_collection_key=\"$TEMP_DIR/wc2\" , detach , , byname hello --work_collection_key=\"$TEMP_DIR/wc2\" ; test -d \"$TEMP_DIR/wc2/hello\" && echo kept" "null
kept"
assert "AXS_WORK_COLLECTION=\"$TEMP_DIR/wc3\" axs work_collection , get_name ; AXS_WORK_COLLECTION=\"$TEMP_DIR/wc3\" axs byname foo , get greeting" "wc3
hello from foo"         # an existing work collection, walked first, must not need lookups that walk to it again
assert_end entry_creation

assert 'axs help help | grep -c "^Signature .*: help(action_name: str = None) -> str$"' 1
assert 'axs help byname | grep "^Ancestry path"' "Ancestry path                 : $(basename "$AXS_DIR") --> core_collection"
assert 'axs byname baz , help gte' "[baz] has no action 'gte'. Did you mean: get?"
assert 'axs help | head -1 | cut -d: -f1 | xargs' Entry          # piping into head must not raise a broken pipe error
assert 'axs help py:os.path.join | grep "^Kind"' "Kind                          : Python callable from module posixpath"
assert 'axs os.path.join alpha beta 2>&1 | grep "^ValueError:"' "ValueError: Cannot understand 'os.path.join' as an action name"     # dots only after py:
assert_end help

assert 'axs byname factorial , get factorial --n=6' 720                         # a recursion that changes n each round runs
assert 'axs byname factorial , get bottomless 2>&1 | grep "^ValueError:"' "ValueError: [factorial] 'bottomless' needs its own value to be computed (a cycle)"
assert_end recursion

assert 'axs byname shell , noop --,=a +capture +quiet' '["a"]'                                      # +name goes to _mix, never to the arguments
assert 'axs byname shell , get _mix +capture +quiet' '["capture", "quiet"]'
assert 'axs byname shell , get _mix --_mix=lines +quiet' '["lines", "quiet"]'
assert 'axs byname shell , get _mix --_mix+,=capture,quiet' '["capture", "quiet"]'
assert 'axs byname shell , get _mix +lines --_mix+=quiet 2>&1 | grep "^ValueError:"' "ValueError: --_mix+ is given twice in the same call, as 'quiet' and as ['lines'] (by +name)"
assert "axs noop '\"+abc\"'" '+abc'                                                  # a genuine plus: as a JSON string, or as an option value
assert 'axs noop --arg=+abc' '+abc'
assert 'axs noop +5' +5                                                          # not a preset name, and not a number either: JSON numbers have no plus
assert 'axs byname shell , run +capture +lines --split_to_lines- , __len__' 12          # call parameters beat presets
assert 'axs byname shell , run +nope 2>&1 | grep "^ValueError:"' "ValueError: [shell] has no preset 'nope', the known ones are: ['capture', 'lines', 'quiet', 'succeeded', 'silent']"
assert 'axs byname shell , run --who=Bob +capture 2>&1 >/dev/null' '# echo Hello, Bob'   # the command is shown on stderr before it runs, as substituted
assert "axs byname shell , run ---cmd='[\"printf\", \"a b\"]' +capture 2>&1 >/dev/null" "# printf 'a b'"   # a list of arguments, quoted as a shell would need
assert 'axs byname shell , run "echo hi" +quiet 2>&1 >/dev/null' ''                  # +quiet silences it too
assert 'axs noop --,=5,-3,2.5,1e3' '[5, -3, 2.5, 1000.0]'                          # numbers are what JSON calls numbers
assert 'axs noop --,=007,1_000,+5,.5,nan,infinity' '["007", "1_000", "+5", ".5", "nan", "infinity"]'
assert "axs noop --,=1.10,'\"1.10\"'" '[1.1, "1.10"]'                              # double quotes keep a string
assert "axs noop '\"5\"' , __add__ x" "5x"                                          # a string: adding concatenates
assert_end presets

REPO="$TEMP_DIR/my_repo"                                                         # a throwaway git repository that is also a git_repo Entry
mkdir -p "$REPO" && echo '{"_parent_names": ["git_repo"]}' > "$REPO/data_axs.json"
git -C "$REPO" init -q -b main && git -C "$REPO" add . && git -C "$REPO" -c user.name=axs -c user.email=axs@example.com commit -q -m first
assert "axs bypath $REPO , get current_branch" main
assert "axs bypath $REPO , get is_clean" true
assert "axs bypath $REPO , get changed_files" '[]'
assert "axs bypath $REPO , run --git_args='log --format=%s' +capture" first
touch "$REPO/new_file"
assert "axs bypath $REPO , get is_clean" false
assert "axs bypath $REPO , get changed_files" '["?? new_file"]'
assert "axs byname git_tool , get current_branch --in_dir=$REPO" main               # git_tool works anywhere it is told to
assert "axs byname git_tool , run --git_args=--version +capture , startswith 'git version'" 'true'
assert "axs byname git_tool , preset_names" '["capture", "lines", "quiet", "succeeded", "silent", "current_branch", "head_commit", "changed_files", "is_clean", "pull", "push", "log", "show"]'
BARE="$TEMP_DIR/bare_remote.git"                                                # +push into a throwaway bare repository
git init -q --bare "$BARE" && git -C "$REPO" remote add origin "$BARE" && git -C "$REPO" push -q -u origin main 2>/dev/null
git -C "$REPO" add . && git -C "$REPO" -c user.name=axs -c user.email=axs@example.com commit -q -m second
assert "axs bypath $REPO , run +push +quiet +succeeded" true
assert "git -C $BARE log -1 --format=%s main" second
git -C "$REPO" switch -q -c side && git -C "$REPO" -c user.name=axs -c user.email=axs@example.com commit -q --allow-empty -m on_the_side && git -C "$REPO" switch -q main
assert "axs bypath $REPO , run +log +capture | grep -c '^\* commit'" 3                    # all branches
assert "axs bypath $REPO , run +log --revision=main +capture | grep -c '^\* commit'" 2     # one branch
assert "axs bypath $REPO , run +log --revision=main..side +capture | grep -c '^\* commit'" 1   # a range
assert "axs bypath $REPO , run +log +capture | grep -c 'data_axs.json'" 1                   # --stat: the files each commit changed
assert "axs bypath $REPO , run +show +capture | grep -c '^    second'" 1                    # the current branch's last commit
assert "axs bypath $REPO , run +show --revision=side +capture | grep -c '^    on_the_side'" 1
assert "axs bypath $REPO , get cmd +log" 'git log --graph --stat --decorate --all'
assert "axs bypath $REPO , get cmd +show" 'git show HEAD'
git -C "$BARE" symbolic-ref HEAD refs/heads/main                                 # so that clones check out main
assert "axs byname git_tool , clone --url=$BARE --newborn_entry_name=my_clone +quiet" '["@", "call_on", [null, "byname", ["my_clone"]]]'   # a newborn of entry_creator
assert 'axs byname my_clone , get url' "$BARE"
assert 'axs byname my_clone , get file_name' '["cloned_bare_remote"]'
assert 'axs byname my_clone , dig _reproduce.@' "[\"@\", \"call_on\", [\"git_tool\", \"clone\", [], [\"quiet\"]], {\"url\": \"$BARE\", \"newborn_entry_name\": \"my_clone\"}]"   # every newborn records how it was made
assert 'axs byname my_clone , dig _run_facts.action_from' git_tool
assert 'axs byname my_clone , get current_branch' main
assert 'axs byname my_clone , get is_clean' 'true'                                  # the Entry's data_axs.json is outside the repository
assert "axs byname my_clone , run --git_args='log -1 --format=%s' +capture" second
assert "axs byname my_clone , get in_dir" "$AXS_WORK_COLLECTION/my_clone/cloned_bare_remote"
assert "axs byname git_tool , clone --url=$BARE +quiet" '["@", "call_on", [null, "byname", ["bare_remote"]]]'  # named after the repository by default
assert "axs byname git_tool , clone --url=$BARE --newborn_entry_name=my_clone 2>&1 | grep '^FileExistsError:' | grep -o 'already has.*'" "already has an Entry named 'my_clone'"
assert "axs byname git_tool , clone --url=$TEMP_DIR/no_such_repo.git +quiet 2>&1 | grep '^RuntimeError:' | grep -o 'could not.*'" "could not clone $TEMP_DIR/no_such_repo.git, so the Entry 'no_such_repo' was removed"
assert 'axs byname no_such_repo' 'null'
assert 'ls "$AXS_WORK_COLLECTION" | grep -c no_such_repo' 0
LAYOUTS="$TEMP_DIR/layouts_seed"                                                # a recipe: one Entry that clones a product, knows its file index, one preset per version
git init -q -b main "$LAYOUTS" && echo one > "$LAYOUTS/conf.txt" && git -C "$LAYOUTS" add . && git -C "$LAYOUTS" -c user.name=axs -c user.email=axs@example.com commit -q -m one && git -C "$LAYOUTS" tag v1
mkdir "$LAYOUTS/sub" && git -C "$LAYOUTS" mv conf.txt sub/conf.txt && echo two > "$LAYOUTS/sub/conf.txt" && git -C "$LAYOUTS" -c user.name=axs -c user.email=axs@example.com commit -q -am two
git clone -q --bare "$LAYOUTS" "$TEMP_DIR/layouts.git"
cat > "$TEMP_DIR/layout_recipe.json" <<RECIPE_END
{ "_parent_names": [ "git_tool", "file_owner" ], "url": "$TEMP_DIR/layouts.git", "version_name": "main",
  "newborn_entry_name": [ "@", "substitute", "layout_#{version_name}#" ], "newborn_parent_names": [ "git_repo", "layout_recipe" ],
  "newborn_data": { "_mix": [ "@", "get", "version_name" ], "presets+": {} }, "contained_files": { "conf": [ "sub", "conf.txt" ] },
  "presets+": { "main": {}, "v1": { "version_name": "v1", "clone_options": "--branch v1", "contained_files+": { "conf": [ "conf.txt" ] } } } }
RECIPE_END
assert 'axs fresh_entry ---own_data="$(cat $TEMP_DIR/layout_recipe.json)" , attach , save layout_recipe' '["@", "call_on", [null, "byname", ["layout_recipe"]]]'
assert 'axs byname layout_recipe , clone +v1 +quiet' '["@", "call_on", [null, "byname", ["layout_v1"]]]'
assert 'axs byname layout_v1 , entry_data , get _mix' v1                          # the clone remembers its version (and not +quiet)
assert 'cat "$(axs byname layout_v1 , abs_path_of conf)"' one
assert 'axs byname layout_recipe , clone +quiet' '["@", "call_on", [null, "byname", ["layout_main"]]]'
assert 'axs byname layout_main , rel_path_of conf' cloned_layouts/sub/conf.txt
assert 'cat "$(axs byname layout_main , abs_path_of conf)"' two
assert 'axs byname layout_v1 , missing_files' '[]'
assert 'axs byname layout_v1 , rel_path_of conf --_mix=main' cloned_layouts/sub/conf.txt   # the other version's layout, for comparison
if git -C "$AXS_DIR" rev-parse --git-dir >/dev/null 2>&1; then                  # the kernel Entry is a git_repo: its directory is the axs checkout
    assert 'axs get current_branch' "$(git -C "$AXS_DIR" branch --show-current)"
    assert 'axs get in_dir' "$AXS_DIR"
fi
assert_end git_tools

assert 'axs byname pyramid , get volume --height=9 ,= get base_area' 6.0                 # values computed on the way are kept
assert 'axs byname pyramid , get volume ,= , dig _run_facts.read' '[]'                # nothing read from an empty request
assert 'axs byname factorial , get factorial --n=6 ,= dig _run_facts.read' '["n"]'
assert 'axs byname shell , run --who=Alice +capture ,= get run' 'Hello, Alice'
assert 'axs byname shell , run --who=Alice +capture ,= dig _run_facts.presets' '["capture"]'
assert 'axs byname shell , run --who=Alice +capture ,= get _mix' 'null'                  # presets are not the frozen Entry's defaults
assert 'axs byname pyramid , py:operator.mul --b=10 ,= get result' 30
assert 'axs byname pyramid , get volume --height=9 --attempt=42 ,= attach , save pyr9' '["@", "call_on", [null, "byname", ["pyr9"]]]'
assert 'axs byname pyr9 , get volume' 18.0
assert 'axs byname pyr9 , get attempt' 42
assert 'axs byname pyr9 , dig _reproduce.@' '["@", "call_on", ["pyramid", "get", ["volume"]], {"height": 9, "attempt": 42}]'
assert 'axs byname pyr9 , get _reproduce --_reproduce.@.named_params.height=10' 20.0   # reproduced, steered
assert 'axs byname shell , run --who=Alice +capture ,= get _reproduce --_reproduce.@.named_params.who=Bob' 'Hello, Bob'   # presets come along
assert 'axs get current_branch ,= dig _reproduce.@.pos_params' '[null, "get", ["current_branch"]]'   # None: the kernel Entry, whatever its name
assert "axs fresh_entry ---own_data='{\"x\": 2}' , get x ,= dig _reproduce.@.action_name" execute   # no name to find it by: the whole pipeline
assert "axs byname pyramid , get volume ,= save $TEMP_DIR/pyr_default , get_path" "$TEMP_DIR/pyr_default"
assert "axs bypath $TEMP_DIR/pyr_default , get volume" 12.0
assert 'axs byname pyramid , get volume ,= dig _run_facts.environment , __contains__ pyramid' 'true'
assert 'axs noop 5 , __round__ ,= 2>&1 | grep "^ValueError:" | grep -o "only a step called on an Entry.*"' "only a step called on an Entry has a layer to freeze, not one called on 5"
assert "axs execute ---='[\"=\"]' 2>&1 | grep ^ValueError: | grep -o \"'=' (a frozen layer).*\"" "'=' (a frozen layer) can only follow a call: ['=']"
if git -C "$AXS_DIR" rev-parse --git-dir >/dev/null 2>&1; then
    assert 'axs get head_commit' "$(git -C "$AXS_DIR" rev-parse --short HEAD)"
    assert 'axs byname pyramid , get volume ,= dig _run_facts.axs.commit' "$(git -C "$AXS_DIR" rev-parse --short HEAD)"
fi
assert_end frozen_layers

assert 'axs byname greeting_writer , write --who=Alice' '["@", "call_on", [null, "byname", ["greeting_for_Alice"]]]'   # entry_creator: a producer makes a newborn
assert 'axs byname greeting_for_Alice , get who' Alice
assert 'axs byname greeting_for_Alice , dig _reproduce.@' '["@", "call_on", ["greeting_writer", "write", []], {"who": "Alice"}]'   # how it was made, for free
assert 'axs byname greeting_for_Alice , get _reproduce --_reproduce.@.named_params.who=Zoe' '["@", "call_on", [null, "byname", ["greeting_for_Zoe"]]]'   # replayed, steered
assert 'axs byname greeting_for_Alice , get _reproduce 2>&1 | grep "^FileExistsError:" | grep -o "already has.*"' "already has an Entry named 'greeting_for_Alice'"   # unsteered, it would only collide
assert 'axs byname greeting_for_Alice , dig _run_facts.axs.version' "$(axs version)"
assert 'axs byname greeting_writer , write --who=Ivy ,= get write , dig _reproduce.@' '["@", "call_on", ["greeting_writer", "write", []], {"who": "Ivy"}]'   # recorded as the step's call under ,= too
assert 'cat "$(axs byname greeting_for_Alice , get_path)"' 'Hello, Alice'            # the product, one level below the Entry's own files
assert 'ls "$AXS_WORK_COLLECTION" | grep -c greeting_for_Alice' 1                    # made once, though asked for twice
assert 'axs byname greeting_writer , write --who=Carol --newborn_parent_names,=foo , entry_data , get _parent_names' '["foo"]'
assert 'axs byname greeting_for_Carol , get greeting' Hello                         # copied, so its own value wins over foo's
assert 'axs byname greeting_writer , write --who=Alice 2>&1 | grep "^FileExistsError:" | grep -o "already has.*"' "already has an Entry named 'greeting_for_Alice'"
assert 'axs byname greeting_writer , write --who=Eve --cmd=false 2>&1 | grep "^RuntimeError:" | grep -o "did not.*"' "did not succeed, so the Entry 'greeting_for_Eve' was removed"
assert 'axs byname greeting_for_Eve' 'null'
assert 'ls "$AXS_WORK_COLLECTION" | grep -c greeting_for_Eve' 0
assert "axs byname greeting_writer , write --who=Fay --newborn_entry_name.@.pos_params.0='greeting_from_#{who}#'" '["@", "call_on", [null, "byname", ["greeting_from_Fay"]]]'   # the template changed in place
assert 'axs byname greeting_writer , write --who=Gus --newborn_entry_name=gus_greeting' '["@", "call_on", [null, "byname", ["gus_greeting"]]]'   # or the name given outright
assert 'axs byname greeting_writer , dig newborn_entry_name.@.pos_params' '["greeting_for_#{who}#"]'   # the producer's own stays as it was
assert "axs fresh_entry ---own_data='{\"x\": 1}' , attach , save little , remove , get_containing_collection" 'null'
assert 'axs work_collection , contains little' 'null'                              # removed from the list too, so no ghost is found
assert 'axs byname little' 'null'
assert 'axs byname entry_creator , claim_newborn 2>&1 | grep "^ValueError:" | grep -o "a newborn.*"' "a newborn needs a name: give newborn_entry_name"
assert_end entry_creator

assert 'axs byname palette_extra , get palette' '{"red": "#f00", "blue": "#00f"}'     # merged parameters: "palette+" tops up its parent's, null removes
assert 'axs byname palette_extra , entry_data , get palette+' '{"blue": "#00f", "green": null}'   # what is stored is only the top-up
assert 'axs byname palette_mixed , get palette' '{"orange": "#f80", "red": "#f00", "blue": "#00f"}'   # "palette+": {} binds two parents, the first winning
assert 'axs byname palette_mixed , dig palette.green --safe' null
assert "axs byname palette_mixed , substitute 'red is #{palette.red}#'" 'red is #f00'
assert 'axs byname palette_extra , get palette +dark' '{"red": "#800", "blue": "#008"}'   # a preset tops up too
assert 'axs byname palette_mixed , get palette +dark' '{"orange": "#f80", "red": "#800", "blue": "#008"}'
assert "axs byname palette_extra , get palette ---palette+='{\"pink\": \"#f8c\"}'" '{"red": "#f00", "blue": "#00f", "pink": "#f8c"}'   # and a call
assert 'axs byname palette_mixed , get favourites' '["red", "blue", "orange"]'          # lists are appended, the parents joined in order
assert 'axs byname palette_base , get palette' '{"red": "#f00", "green": "#0f0"}'       # nothing stored changes
assert_end merged_parameters

assert 'axs byname sample_tree , get contained_files' '{"readme": ["docs", "readme.txt"], "manual": ["docs", "manual.pdf"], "numbers": ["data", "numbers.csv"], "notes": ["notes.txt"]}'   # the index's names, and one of its own
assert 'axs byname sample_index , get contained_files +v2' '{"readme": ["docs", "readme.txt"], "numbers": ["data", "numbers_v2.csv"]}'   # a version of the layout, as a preset
assert 'axs byname sample_tree , abs_path_of notes , __eq__ "$(axs byname sample_tree , get_path)/notes.txt"' true                 # get_path() itself leads into the product
assert 'axs byname sample_tree , rel_path_of manual +v2 2>&1 | grep "^KeyError:"' "KeyError: \"[sample_tree] has no file named 'manual', only ['readme', 'numbers', 'notes']\""
assert 'axs byname sample_tree , rel_path_of readme --_mix=v2' product/docs/readme.txt
assert_end file_owner

assert 'axs all_byquery palette_base , __len__' 3                                # a bare word: has an ancestor of that name
assert 'axs byquery palette_base,!palette_warm , get_name' palette_extra         # !word: has none
assert 'axs byquery palette.blue=#00f , get_name' palette_extra                   # values are found as merged, inherited and topped up
assert 'axs byquery palette.green. , get_name' palette_base                       # palette_extra removed it
assert 'axs byquery palette.red=#f00,palette.green!. , get_name' palette_extra
assert 'axs byquery palette_base,favourites:orange , get_name' palette_mixed      # a list containing
assert "axs byquery 'palette.orange>=#f80,palette.orange<#f81,palette_extra' , get_name" palette_mixed
assert 'axs byquery palette.red=#800 , get_name' palette_dark                     # an Entry's own default presets apply
assert 'axs byquery palette.red=#800,!+dark' null
assert 'axs byquery ,+dark , get_name' palette_dark                               # +name: made with that preset (a leading comma keeps it from the call)
assert 'axs byquery palette_base,,+dark, , get_name' palette_dark                 # empty conditions match anything
assert 'axs byquery palette_extra,!+dark , get_name' palette_mixed
assert 'axs byquery +dark 2>&1 | grep -o "has no preset .dark."' "has no preset 'dark'"   # on its own, +dark is a preset for the call itself
assert 'axs byquery palette_base,palette_warm , get_name' palette_mixed          # two parents, one Entry
assert 'axs all_byquery git_repo , __getitem__ -1 , get_path' "$(axs get_path)"     # the kernel is a git_repo too, but comes last
assert 'axs all_byquery sample_tree' []                                           # an Entry is not its own ancestor
assert "axs byquery '_parent_names:palette_extra' , get_name" palette_mixed      # underscore names are its own
assert "axs byquery 'height>5,height<=6,a=3' , get_name" pyramid               # numbers compare as numbers
assert 'axs byquery height=6.0 , get_name' pyramid
assert "axs byquery 'a=3,height<6'" null                                           # strictly less
assert 'axs byquery a=3,height+,no_such-,no_such!=1 , get_name' pyramid          # nothing stored is false, and differs from anything
assert 'axs byquery a=3,height-' null
assert 'axs byquery height=\"6\"' null                                            # a string is not a number
assert 'axs byquery a=3,volume.' null                                             # a computed value is not fired, and matches nothing
assert "axs byquery 'no_such=\"a,b\"'" null                                       # a comma in quotes is part of the value
assert 'axs byquery a=b=c 2>&1 | grep -c "^SyntaxError"' 0                        # the value is "b=c"
assert "axs byquery 'not a condition' 2>&1 | grep '^SyntaxError:'" "SyntaxError: cannot understand the condition 'not a condition' in the query 'not a condition'"
assert_end byquery

assert 'axs noop --alpha=2 --beta=7 --alpha=5 2>&1 | grep "^ValueError:"' "ValueError: --alpha is given twice in the same call, as 2 and as 5"
assert 'axs noop --x+=1 --x+=2 2>&1 | grep "^ValueError:"' "ValueError: --x+ is given twice in the same call, as 1 and as 2 (to add several values at once, give a list: --x+,=first,second)"
assert "axs noop ---arg='{\"a\": 1, \"a\": 2}' 2>&1 | grep '^ValueError:'" "ValueError: JSON object has the key 'a' twice, as 1 and as 2"
assert 'axs noop --arg,::=x:1 --arg.y=2' '{"x": 1, "y": 2}'                                    # different keys: replace, then edit
assert 'axs noop --arg=1 , , noop --arg=2' 2                                     # different calls, different layers
assert_raises 'axs no_such_action' 1
assert_raises "axs 'not an action'" 1
assert_raises 'axs noop ---arg=not_json' 1
assert_raises 'axs noop --arg@=1' 1
assert_end malformed_input


# Every "Usage examples:" line in the docstrings is run from a temporary directory (so that examples saving something cannot touch
# the repository); where it states an expected result after " # => ", the output must match it, otherwise it must just succeed.
while IFS= read -r example; do
    if [[ "$example" == *" # => "* ]]; then
        command="${example%% # => *}"
        command="${command%"${command##*[![:space:]]}"}"    # without the padding before " # => "
        assert "( cd \"$TEMP_DIR\" && $command )" "${example#* # => }"
    else
        assert_raises "( cd \"$TEMP_DIR\" && $example )" 0
    fi
done < <(find "$AXS_DIR" -name '*.py' -not -path '*/__pycache__/*' -print0 | sort -z | xargs -0 grep -h -E '^[[:space:]]+axs ' | sed -E 's/^[[:space:]]+//')
assert_end docstring_examples


echo "$((TESTS_RUN-TESTS_FAILED))/$TESTS_RUN command line tests passed"
[ "$TESTS_FAILED" -eq 0 ]
