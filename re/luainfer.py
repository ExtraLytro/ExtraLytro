"""Name the Lua 5.1.4 C API (and the libm functions it calls) from call order.

The Lua standard-library functions are already named (re/nametables.py, from
their luaL_Reg tables). Lua 5.1.4 is MIT-licensed and its library functions are
short, fixed sequences of C API calls, e.g. lmathlib.c:

    static int math_sin (lua_State *L) {
      lua_pushnumber(L, sin(luaL_checknumber(L, 1)));
      return 1;
    }

so the ordered callees of math_sin are [luaL_checknumber, sin, lua_pushnumber].
Each TEMPLATE below is one library function's expected callee sequence. A
template only votes when the function has exactly that many call sites. A name
is accepted for an address when every vote for that address agrees, and either
>= 2 templates vote for it, or its single template is anchored (another position
in the same template maps to an address accepted with >= 2 votes).

Input:  re/build/callgraph_main.tsv  (re/ghidra/callgraph.sh)
Output: re/lua_api_labels.tsv        (applied by re/labels.py -> LabelCommands)
"""
import collections
import csv
import os
import sys

here = os.path.dirname(os.path.abspath(__file__))

CHK, PUSH = "luaL_checknumber", "lua_pushnumber"
TEMPLATES = {
    # lmathlib.c
    "math_abs": [CHK, PUSH],
    "math_deg": [CHK, PUSH],
    "math_rad": [CHK, PUSH],
    **{f"math_{f}": [CHK, f, PUSH] for f in
       ("sin", "cos", "tan", "sinh", "cosh", "tanh", "asin", "acos", "atan",
        "exp", "log", "log10", "sqrt", "floor", "ceil")},
    "math_atan2": [CHK, CHK, "atan2", PUSH],
    "math_pow": [CHK, CHK, "pow", PUSH],
    "math_fmod": [CHK, CHK, "fmod", PUSH],
    "math_ldexp": [CHK, "luaL_checkinteger", "ldexp", PUSH],
    "math_frexp": [CHK, "frexp", PUSH, "lua_pushinteger"],
    "math_modf": [CHK, "modf", PUSH, PUSH],
    # lstrlib.c
    "str_len": ["luaL_checklstring", "lua_pushinteger"],
    "str_rep": ["luaL_checklstring", "luaL_checkinteger", "luaL_buffinit", "luaL_addlstring", "luaL_pushresult"],
    "str_lower": ["luaL_checklstring", "luaL_buffinit", "luaL_prepbuffer", "luaL_pushresult"],
    "str_upper": ["luaL_checklstring", "luaL_buffinit", "luaL_prepbuffer", "luaL_pushresult"],
    # lbaselib.c
    "luaB_type": ["luaL_checkany", "lua_type", "lua_typename", "lua_pushstring"],
    "luaB_rawequal": ["luaL_checkany", "luaL_checkany", "lua_rawequal", "lua_pushboolean"],
    "luaB_rawget": ["luaL_checktype", "luaL_checkany", "lua_settop", "lua_rawget"],
    "luaB_rawset": ["luaL_checktype", "luaL_checkany", "luaL_checkany", "lua_settop", "lua_rawset"],
    "luaB_gcinfo": ["lua_gc", "lua_pushinteger"],
    "luaB_next": ["luaL_checktype", "lua_settop", "lua_next", "lua_pushnil"],
    "luaB_pairs": ["luaL_checktype", "lua_pushvalue", "lua_pushvalue", "lua_pushnil"],
    # the compiler places the early-return lua_pushnil branch after luaL_getmetafield
    "luaB_getmetatable": ["luaL_checkany", "lua_getmetatable", "luaL_getmetafield", "lua_pushnil"],
    "luaB_collectgarbage": ["luaL_checkoption", "luaL_optinteger", "lua_gc", "lua_gc", PUSH, PUSH],
    "luaB_co_create": ["lua_newthread", "lua_type", "lua_iscfunction", "luaL_argerror", "lua_pushvalue", "lua_xmove"],
    "luaB_co_yield": ["lua_gettop", "lua_yield"],
    # ltablib.c (aux_getn = luaL_checktype + luaL_getn, which is lua_objlen)
    "tab_getn": ["luaL_checktype", "lua_objlen", "lua_pushinteger"],
    # ldblib.c
    "db_getregistry": ["lua_pushvalue"],
    "db_getmetatable": ["luaL_checkany", "lua_getmetatable", "lua_pushnil"],
    "db_getfenv": ["lua_getfenv"],
}


# Function order in Lua 5.1.4 lapi.c and lauxlib.c (public functions only).
LAPI_ORDER = """lua_checkstack lua_xmove lua_setlevel lua_atpanic lua_newthread lua_gettop
lua_settop lua_remove lua_insert lua_replace lua_pushvalue lua_type lua_typename
lua_iscfunction lua_isnumber lua_isstring lua_isuserdata lua_rawequal lua_equal
lua_lessthan lua_tonumber lua_tointeger lua_toboolean lua_tolstring lua_objlen
lua_tocfunction lua_touserdata lua_tothread lua_topointer lua_pushnil lua_pushnumber
lua_pushinteger lua_pushlstring lua_pushstring lua_pushvfstring lua_pushfstring
lua_pushcclosure lua_pushboolean lua_pushlightuserdata lua_pushthread lua_gettable
lua_getfield lua_rawget lua_rawgeti lua_createtable lua_getmetatable lua_getfenv
lua_settable lua_setfield lua_rawset lua_rawseti lua_setmetatable lua_setfenv
lua_call lua_pcall lua_cpcall lua_load lua_dump lua_status lua_gc lua_error lua_next
lua_concat lua_getallocf lua_setallocf lua_newuserdata lua_getupvalue
lua_setupvalue""".split()
LAUXLIB_ORDER = """luaL_argerror luaL_typerror luaL_where luaL_error luaL_checkoption
luaL_newmetatable luaL_checkudata luaL_checkstack luaL_checktype luaL_checkany
luaL_checklstring luaL_optlstring luaL_checknumber luaL_optnumber luaL_checkinteger
luaL_optinteger luaL_getmetafield luaL_callmeta luaL_register luaI_openlib luaL_gsub
luaL_findtable luaL_prepbuffer luaL_addlstring luaL_addstring luaL_pushresult
luaL_addvalue luaL_buffinit luaL_ref luaL_unref luaL_loadfile luaL_loadbuffer
luaL_loadstring luaL_newstate""".split()


# Full function order (statics included) for gap filling.
LAPI_FULL = ("index2adr getcurrenv luaA_pushobject " + " ".join(LAPI_ORDER)).split()
LAPI_FULL.insert(LAPI_FULL.index("lua_pcall"), "f_call")
LAPI_FULL.insert(LAPI_FULL.index("lua_cpcall"), "f_Ccall")
LAPI_FULL.insert(LAPI_FULL.index("lua_getupvalue"), "aux_upvalue")
LAUXLIB_FULL = """luaL_argerror luaL_typerror tag_error luaL_where luaL_error luaL_checkoption
luaL_newmetatable luaL_checkudata luaL_checkstack luaL_checktype luaL_checkany
luaL_checklstring luaL_optlstring luaL_checknumber luaL_optnumber luaL_checkinteger
luaL_optinteger luaL_getmetafield luaL_callmeta luaL_register libsize luaI_openlib
luaL_gsub luaL_findtable emptybuffer adjuststack luaL_prepbuffer luaL_addlstring
luaL_addstring luaL_pushresult luaL_addvalue luaL_buffinit luaL_ref luaL_unref getF
errfile luaL_loadfile getS luaL_loadbuffer luaL_loadstring l_alloc panic
luaL_newstate""".split()


def gap_fill(accepted, entries, full):
    """Name the functions between two accepted names of one source file when the
    number of functions found there equals the number the source has there."""
    pos = {n: i for i, n in enumerate(full)}
    known = sorted((pos[n], int(a, 16)) for a, n in accepted.items() if n in pos)
    added = {}
    for (i0, a0), (i1, a1) in zip(known, known[1:]):
        want = full[i0 + 1:i1]
        have = [e for e in entries if a0 < e < a1]
        if want and len(have) == len(want):
            for e, n in zip(have, want):
                added[f"{e:08x}"] = n
        elif want:
            print(f"  gap {full[i0]}..{full[i1]}: source has {len(want)}, found {len(have)} -> skipped",
                  file=sys.stderr)
    return added


def _longest_increasing(xs):
    """Indices of one longest strictly increasing subsequence of xs."""
    best, prev = [], [-1] * len(xs)
    tails = []                          # tails[k] = index ending an increasing run of length k+1
    for i, x in enumerate(xs):
        lo, hi = 0, len(tails)
        while lo < hi:
            mid = (lo + hi) // 2
            if xs[tails[mid]] < x:
                lo = mid + 1
            else:
                hi = mid
        prev[i] = tails[lo - 1] if lo else -1
        if lo == len(tails):
            tails.append(i)
        else:
            tails[lo] = i
    k = tails[-1] if tails else -1
    while k != -1:
        best.append(k)
        k = prev[k]
    return set(best)


def main():
    rows = list(csv.DictReader(open(os.path.join(here, "build", "callgraph_main.tsv"), encoding="utf-8"),
                               delimiter="\t", quoting=csv.QUOTE_NONE))
    calls = collections.defaultdict(list)
    for r in rows:
        calls[r["caller_name"]].append((int(r["site"], 16), r["callee"]))
    votes = collections.defaultdict(collections.Counter)      # addr -> name -> n
    used = collections.defaultdict(list)                       # addr -> templates
    matched = []
    for fn, tmpl in TEMPLATES.items():
        seq = [c for _, c in sorted(calls.get(fn, []))]
        if len(seq) != len(tmpl):
            print(f"  skip {fn}: {len(seq)} calls, template has {len(tmpl)}", file=sys.stderr)
            continue
        matched.append((fn, tmpl, seq))
        for name, addr in zip(tmpl, seq):
            votes[addr][name] += 1
            used[addr].append(fn)
    strong = {a: c.most_common(1)[0][0] for a, c in votes.items()
              if len(c) == 1 and sum(c.values()) >= 2}
    accepted = dict(strong)
    for fn, tmpl, seq in matched:
        anchored = any(strong.get(a) == n for n, a in zip(tmpl, seq))
        for n, a in zip(tmpl, seq):
            if a not in accepted and len(votes[a]) == 1 and anchored:
                accepted[a] = n
    # Layout check: the compiler emits a file's functions in source order, so the
    # lapi.c / lauxlib.c names must have addresses that increase in the order
    # they appear in the Lua 5.1.4 sources. Keep the longest increasing run and
    # drop the rest.
    for order in (LAPI_ORDER, LAUXLIB_ORDER):
        rank = {n: i for i, n in enumerate(order)}
        items = sorted(((rank[n], int(a, 16), a, n) for a, n in accepted.items() if n in rank))
        keep = _longest_increasing([x[1] for x in items])
        for i, (_, _, a, n) in enumerate(items):
            if i not in keep:
                print(f"  layout: dropping {n} @{a} (out of source order)", file=sys.stderr)
                del accepted[a]
    conflicts = {a: dict(c) for a, c in votes.items() if len(c) > 1}
    # gap filling inside lapi.c / lauxlib.c, using every function entry Ghidra found
    frows = csv.DictReader(open(os.path.join(here, "build", "functions_main.tsv"), encoding="utf-8"),
                           delimiter="\t", quoting=csv.QUOTE_NONE)
    entries = sorted(int(r["address"], 16) for r in frows)
    filled = {}
    for full in (LAPI_FULL, LAUXLIB_FULL):
        for a, n in gap_fill(accepted, entries, full).items():
            if a not in accepted:
                filled[a] = n
    for a, n in filled.items():
        accepted[a] = n
        used[a] = ["source-order gap fill"]
    print(f"gap fill added {len(filled)} names", file=sys.stderr)
    # one address per name: if two addresses claim a name, keep neither
    byname = collections.defaultdict(list)
    for a, n in accepted.items():
        byname[n].append(a)
    out = os.path.join(here, "lua_api_labels.tsv")
    with open(out, "w", encoding="utf-8") as f:
        for n, addrs in sorted(byname.items()):
            if len(addrs) != 1:
                print(f"  ambiguous {n}: {addrs}", file=sys.stderr)
                continue
            a = addrs[0]
            ev = ", ".join(sorted(set(used[a])))
            f.write(f"{a}\t{n}\tfunc\tnamed by luainfer: Lua 5.1.4 call order in {ev}\n")
    print(f"{len(matched)}/{len(TEMPLATES)} templates matched, {len(accepted)} names accepted, "
          f"{len(conflicts)} conflicting addresses -> {out}")
    for a, c in conflicts.items():
        print(f"  conflict {a}: {c}", file=sys.stderr)


if __name__ == "__main__":
    main()
