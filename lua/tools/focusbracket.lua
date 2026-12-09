-- Focus bracket: `count` shots with the focus motor stepped by `step` around
-- the current position, then the focus is put back where it was. Merge the
-- shots on the PC (all-in-focus) for more depth of field than one light field.
--
-- Units are the firmware's focus-motor positions (rfi.lens.focus()); their
-- scale is not measured yet, so keep `step` small on the first run and widen
-- it once the result is known. `max_span` caps how far the bracket can reach.

local C = xly.config({
  count = 5,          -- shots (odd centres the bracket; 2..15)
  step = 50,          -- motor positions between shots (non-zero)
  max_span = 600,     -- refuse brackets wider than this, end to end
  settle = 0.3,       -- seconds after each move before shooting
  log = "i:/lua/focusbracket.log",
})

assert(C.count >= 2 and C.count <= 15, "count must be 2..15")
assert(C.step ~= 0, "step must be non-zero")
assert(math.abs(C.step) * (C.count - 1) <= C.max_span, "bracket wider than max_span")
xly.LOG_PATH = C.log ~= "" and C.log or nil

local home = nil

xly.run("focusbracket", function()
  home = xly.focus()
  xly.log("home focus %d, %d shots, step %d", home, C.count, C.step)
  local first = home - C.step * (C.count - 1) / 2
  for i = 0, C.count - 1 do
    local want = first + C.step * i
    local got = xly.focus(want)
    xly.sleep(C.settle)
    local ok = xly.capture()
    xly.log("shot %d/%d focus want %d got %d %s", i + 1, C.count, want, got,
            ok and "" or "(timed out)")
  end
end, function()
  if home then
    local back = xly.focus(home)
    xly.log("focus restored to %d (home %d)", back, home)
  end
end)
